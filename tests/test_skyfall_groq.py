import asyncio
from unittest.mock import patch
import httpx
import pytest
from freefall.providers import groq, openai_compatible
from companion import Session
from threading import Event
import hybrid_provider as hp
import understand


def test_text_backup_echo_and_schema():
    def post(url, **kw):
        assert url == "https://" + hp.TEXT_HOST + "/generate"
        assert "Authorization" not in kw["headers"]
        return httpx.Response(200, request=httpx.Request("POST", url),
            json={"response": kw["json"]["prompt"] + ' {kind:"reply", request:"", say:"12"}'})
    with patch.object(httpx, "post", post):
        answer = hp.generate_text([dict(role="user", content="8+4")], understand.SCHEMA)
    assert understand.parse_intent(answer) == ("reply", "", "12")


@pytest.mark.parametrize("failure", [True, False])
def test_backup_wins_without_waiting_for_cloud(failure):
    provider = hp.HybridProvider("dummy", "", lambda _: None, text_backup=True)
    provider.hedge_delay = 60 if failure else 0.01
    release = Event()
    def slow(*args, **kwargs):
        if failure and args[3] == groq.INKLING:
            raise groq.ProviderError("offline")
        release.wait(1)
        return "late"
    try:
        with patch.object(groq, "vision", slow), patch.object(hp, "generate_text", return_value="fast"):
            assert provider.chat([dict(role="user", content="hello")], None, Event(), None) == "fast"
    finally:
        release.set()


def test_fast_cloud_images_and_cancel_skip_backup():
    provider = hp.HybridProvider("dummy", "", lambda _: None, text_backup=True)
    provider.hedge_delay = 60
    with patch.object(groq, "vision", return_value="ok"), patch.object(hp, "generate_text") as backup:
        assert provider.chat([dict(content="hello")], None, Event(), None) == "ok"
        provider.hedge_delay = 0
        assert provider.chat([dict(content="screen", images=["abc"])], None, Event(), None) == "ok"
        cancel = Event()
        cancel.set()
        with pytest.raises(InterruptedError):
            provider.chat([dict(content="hello")], None, cancel, None)
        backup.assert_not_called()


def test_invalid_backup_keeps_cloud_alive():
    provider = hp.HybridProvider("dummy", "", lambda _: None, text_backup=True)
    provider.hedge_delay = 0
    invalid = Event()
    def broken(*args):
        invalid.set()
        raise ValueError("bad JSON")
    def cloud(*args, **kwargs):
        assert invalid.wait(1)
        return '{"kind":"reply","request":"","say":"ok"}'
    with patch.object(groq, "vision", cloud), patch.object(hp, "generate_text", broken):
        assert understand.parse_intent(provider.chat([dict(content="hello")], understand.SCHEMA,
                                                     Event(), None)) == ("reply", "", "ok")


def test_hybrid_model_selection():
    from skyfall import Desktop, HYBRID
    from unittest.mock import MagicMock
    app = MagicMock()
    app.model.get.return_value = HYBRID
    app.router_key = "dummy"
    app.nvidia_key = "dummy-nvidia"
    assert Desktop.selected_model(app) == groq.NVIDIA
    app.nvidia_key = ""
    assert Desktop.selected_model(app) == groq.ROUTER
    assert groq.ROUTER.endswith(":free")


def test_multimodel_visual_fallback(monkeypatch):
    from hybrid_provider import HybridProvider
    from freefall.types import Frame
    provider = HybridProvider("nv-test", "router-test", lambda text: None)
    seen = []

    async def stream(url, **kwargs):
        assert url == groq.NVIDIA_URL + "/chat/completions"
        body = kwargs["payload"]
        assert "reasoning_effort" not in body and "chat_template_kwargs" not in body
        seen.append(body["model"])
        if len(seen) == 1:
            raise groq.ProviderError("missing", status=404)
        yield {"choices": [{"delta": {"content": "ok"}}]}

    monkeypatch.setattr(openai_compatible, "sse_json", stream)

    async def run():
        from freefall.providers.base import Message
        return [part async for part in provider.stream([Message("user", "test")], images=[Frame(b"abc", 1, 1, 0)])]

    assert asyncio.run(run()) == ["ok"]
    assert seen == ["minimaxai/minimax-m3.1-flash", "z-ai/glm-5.3-flash"]


def test_hybrid_chat_routes_images_and_text():
    from hybrid_provider import HybridProvider
    from threading import Event
    provider = HybridProvider("nv-test", "", lambda text: None)
    with patch.object(groq, "vision", return_value="ok") as vision:
        provider.chat([{"content": "test"}], None, Event(), None)
        assert vision.call_args.args[-1] == groq.INKLING
        provider.chat([{"content": "test", "images": ["abc"]}], None, Event(), None)
        assert vision.call_args.args[-1] == groq.INKLING


@pytest.mark.parametrize("partial", [False, True])
def test_stalled_stream_switches_only_before_output(partial):
    from hybrid_provider import HybridProvider
    provider = HybridProvider("dummy", "", lambda _: None)
    provider.first_token_timeout = provider.idle_timeout = .03
    attempts = []

    async def stalled(*args, **kwargs):
        attempts.append("first")
        if partial:
            yield "click 20 30"
        await asyncio.Event().wait()

    async def backup(*args, **kwargs):
        attempts.append("backup")
        yield "ok"

    for spec, _, model in provider.routes:
        model.stream = stalled if spec == groq.GLM_FLASH else backup

    async def run():
        async with asyncio.timeout(2):
            return [part async for part in provider.stream([])]

    if partial:
        with pytest.raises(groq.ProviderError, match="interrupted"):
            asyncio.run(run())
        assert attempts == ["first"]
    else:
        assert asyncio.run(run()) == ["ok"]
        assert attempts == ["first", "backup"]


def test_hybrid_recovers_after_rate_limit(monkeypatch):
    from freefall.providers.openrouter import hybrid
    provider = hybrid(groq.ROUTER.split(":", 1)[1], "dummy")
    calls = []
    now = [10]
    monkeypatch.setattr(groq, "time", type("Clock", (), {"monotonic": lambda: now[0]}))

    async def stream(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise groq.ProviderError("busy", status=429, retry_after=10)
        if "127.0.0.1" in url:
            assert "authorization" not in kwargs["headers"]
            answer = "local"
        else:
            answer = "cloud"
        yield {"choices": [{"delta": {"content": answer}}]}

    monkeypatch.setattr(openai_compatible, "sse_json", stream)

    async def run():
        for t, expected in [(10, "local"), (19, "local"), (20, "cloud")]:
            now[0] = t
            assert [v async for v in provider.stream([])] == [expected]

    asyncio.run(run())
    assert len(calls) == 4


@pytest.mark.parametrize("partial", [False, True])
def test_nvidia_hybrid_shared_limits_and_no_replay(monkeypatch, partial):
    from hybrid_provider import HybridProvider
    from threading import Event
    provider = HybridProvider("nv-test", "router-test", lambda text: None)
    calls = []

    async def stream(url, **kwargs):
        calls.append(url)
        auth = kwargs["headers"].get("authorization")
        if url.startswith(groq.NVIDIA_URL):
            assert auth == "Bearer nv-test"
            if partial:
                yield {"choices": [{"delta": {"content": "click 10 20"}}]}
            raise groq.ProviderError("busy", status=429)
        if url.startswith(groq.ROUTER_URL):
            assert auth == "Bearer router-test"
            raise groq.ProviderError("busy", status=429)
        assert not auth
        yield {"choices": [{"delta": {"content": "local"}}]}

    monkeypatch.setattr(openai_compatible, "sse_json", stream)

    async def run():
        return [delta async for delta in provider.stream([])]

    if partial:
        with pytest.raises(groq.ProviderError):
            asyncio.run(run())
        assert len(calls) == 1
    else:
        assert asyncio.run(run()) == ["local"]
        assert len(calls) == 3
        with patch.object(groq, "vision") as remote:
            assert provider.chat([], None, Event(), lambda *_: "offline") == "offline"
            remote.assert_not_called()


def test_voice_payload_and_reply():
    messages = [dict(role="system",content="system"),dict(role="user",content="task",images=["abc"])]
    with patch.object(httpx.Client, "post") as post:
        post.return_value = httpx.Response(200,request=httpx.Request("POST",groq.URL),
            json={"choices":[{"finish_reason":"stop","message":{"content":'{"action":"click"}'}}]})
        assert groq.vision("dummy",messages,{"required":["action"]}) == '{"action":"click"}'
        body = post.call_args.kwargs["json"]
        assert body["messages"][1]["content"][1]["image_url"]["url"]=="data:image/jpeg;base64,abc"
        assert messages[1]["images"] == ["abc"]
        assert body["model"] == groq.MODEL
        assert post.call_args.args[0] == "https://api.groq.com/openai/v1/chat/completions"


@pytest.mark.parametrize("status",[401,429,503,200])
def test_voice_failure_is_sticky(status):
    s=Session()
    s.cloud_key="dummy"
    with patch.object(httpx.Client, "post") as post, patch("companion.chat",return_value="ok") as local:
        post.return_value=httpx.Response(status,request=httpx.Request("POST",groq.URL),json={})
        for i in range(2):
            assert s.route(groq.SPEC,[{"role":"user","content":"hello"}])=="ok"
        # A refused key or a rate limit stops at once; a hiccup gets one retry, then a pause.
        assert post.call_count==(1 if status in (401,429) else 2)
        assert local.call_args.args[0]==groq.LOCAL


@pytest.mark.parametrize("partial,key",[(True,"dummy"),(False,"dummy"),(False,None)])
def test_stream_no_replay(monkeypatch,partial,key):
    calls=[]
    async def stream(url,**kwargs):
        calls.append(url)
        if "groq.com" in url:
            if partial:
                yield {"choices":[{"delta":{"content":"click 1 2"}}]}
            raise groq.ProviderError("unavailable")
        assert "authorization" not in kwargs["headers"]
        yield {"choices":[{"delta":{"content":"local"}}]}
    monkeypatch.setattr(openai_compatible,"sse_json",stream)
    async def run():
        return [v async for v in groq.GroqProvider(key).stream([])]
    if partial:
        with pytest.raises(groq.ProviderError):
            asyncio.run(run())
        assert len(calls)==1
    else:
        assert asyncio.run(run())==["local"]
        assert calls[-1].startswith("http://127.0.0.1:11434/")
        assert len(calls)==1+bool(key)
