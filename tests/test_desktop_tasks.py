import asyncio
import os
from unittest.mock import patch
import httpx
import pytest
import desktop_tasks as dt
from companion import Session
from freefall.providers import groq, get_provider, openai_compatible
from freefall.config import Config


def test_voice_router():
    session=Session()
    session.cloud_key="dummy"
    with patch.object(httpx.Client,"post") as post:
        post.return_value=httpx.Response(200,request=httpx.Request("POST",groq.ROUTER_URL),
            json={"choices":[{"finish_reason":"stop","message":{"content":"house"}}]})
        assert session.route(groq.ROUTER,[dict(role="user",content="What?",images=["abc"])])=="house"
        assert post.call_args.args[0]=="https://openrouter.ai/api/v1/chat/completions"
        assert post.call_args.kwargs["json"]["model"].endswith(":free")


def test_live_router(monkeypatch):
    monkeypatch.setenv("SKYFALL_ROUTER_KEY","dummy")
    c=Config()
    c.set_key_env("openrouter","SKYFALL_ROUTER_KEY")
    provider=get_provider(groq.ROUTER,c)
    calls=[]
    async def stream(url,**kw):
        calls.append(url)
        if len(calls)==1:
            assert kw["headers"]["authorization"]=="Bearer dummy"
            raise groq.ProviderError("quota")
        assert "authorization" not in kw["headers"]
        yield {"choices":[{"delta":{"content":"fallback"}}]}
    monkeypatch.setattr(openai_compatible,"sse_json",stream)
    async def run():
        return [s async for s in provider.stream([])]
    assert asyncio.run(run())==["fallback"]
    assert calls==[groq.ROUTER_URL+"/chat/completions","http://127.0.0.1:11434/v1/chat/completions"]


def test_task_scope():
    assert dt.parse("Open Paint, start making a house painting.")==("house",None)
    assert dt.parse("open my downloads folder")==("folder","downloads")
    assert dt.parse("do not open Paint") is None
    assert dt.parse("what is a house?") is None
    assert dt.parse("trim video from 1 to 3 seconds")==("video",(1,3))
    with pytest.raises(ValueError):
        dt.parse("trim video from 3 to 1 seconds")
    with patch.object(os,"startfile") as launch:
        dt.launch(dt.parse("open home"))
        launch.assert_called_once()

@pytest.mark.parametrize("phrase", [
    "Can you open a paint and start creating a house?",
    "Hello, can you hear me? Can you open my paint and start drawing a house?",
    "Hey Skyfall, please open my Paint app and then draw a house.",
])
def test_spoken_paint_request_stays_local(phrase):
    from unittest.mock import MagicMock
    assert dt.parse("Hello, can you hear me? Don't open my paint and draw a house.") is None
    assert dt.parse(phrase) == ("house", None)
    assert dt.parse("Do not open a paint and start creating a house") is None
    session = Session()
    session.exchange = MagicMock(return_value="")
    with (
        patch("voice_control.recognize"),
        patch("voice_control.listen", side_effect=[phrase, "stop listening"]),
        patch("companion.subprocess.Popen"),
        patch.object(dt,"launch",return_value="done") as launch,
        patch("voice_control.respond") as remote,
    ):
        session.run(groq.ROUTER)
        launch.assert_called_once_with(("house",None), cancel=session.cancel)
        remote.assert_not_called()


@pytest.mark.parametrize("header,delay", [({}, 60), ({"Retry-After":"90"}, 90)])
def test_talk_recovers_after_limit(header,delay):
    s = Session()
    s.cloud_key = "dummy"
    request = httpx.Request("POST",groq.ROUTER_URL)
    with patch("companion.monotonic") as clock, patch.object(httpx.Client,"post") as post, patch("companion.chat",return_value="local"):
        post.side_effect = [
            httpx.Response(429,request=request,headers=header),
            httpx.Response(200,request=request,json={"choices":[{"finish_reason":"stop","message":{"content":"cloud"}}]})
        ]
        for t, expected in [(0,"local"), (delay-1,"local"), (delay,"cloud")]:
            clock.return_value = t
            assert s.route(groq.ROUTER,[dict(role="user",content=str(t))]) == expected
        assert post.call_count == 2
        assert post.call_args.kwargs["json"]["messages"][0]["content"] == str(delay)

TRANSCRIPT = "Hello, can you hear me? I want you to open, paint and start drawing a house. Hello, I want you open."
FOLLOWUP = "Okay, now go start doing it."


def test_repeated_speech_no_duplicate_launch():
    s = Session()
    with patch.object(dt, "launch", return_value="done") as launch:
        assert s.command(TRANSCRIPT) == ("Speaking", "done")
        assert "No task" in s.command(FOLLOWUP)[1]
        launch.assert_called_once_with(("house", None), cancel=s.cancel)
    assert s.command("Hello, I don't want you to open Paint.") is None


def test_general_task_confirmation_is_scoped():
    s = Session()
    task = "open my editor and draw a tree"
    with patch("companion.monotonic",return_value=5) as clock:
        assert "go ahead" in s.command("I want you to "+task)[1]
        assert s.command(FOLLOWUP)==("Task",task)
        assert "No task" in s.command(FOLLOWUP)[1]
        s.command(task)
        s.command("Cancel")
        assert "No task" in s.command(FOLLOWUP)[1]
        s.command(task)
        clock.return_value=55
        assert "No task" in s.command(FOLLOWUP)[1]
