"""Tests for hands-free voice mouse control and natural command parsing."""
from unittest.mock import patch

from companion import Session
import voice_control as vc


def _fake_capture():
    return {"left": 0, "top": 0, "width": 1000, "height": 1000}, "img"


def test_take_control_acknowledgment():
    s = Session()
    reply = vc.respond(s, "ollama:gemma4:e2b", [], "take control of my mouse", lambda *a: "unused", _fake_capture)
    assert "Mouse control is active" in reply


def test_mouse_commands_stay_in_talk():
    s = Session()
    assert s.command("double click the folder") is None
    assert s.command("right click the file") is None
    assert s.command("drag right a bit") is None


def test_full_multistep_command_runs_auto_live_when_hands_free():
    import skyfall
    s = Session()
    s.auto_mouse = True
    kind, task = s.command("close this window, open chrome and then open youtube")
    assert kind == "Task"
    assert "open chrome" in task.lower() and "youtube" in task.lower()
    args = skyfall.command("ollama:gemma4:e2b", task, 2, True, auto_live=True)
    assert "--live" in args and "--yes-live" in args and "--no-confirm" in args and "--fps" in args and "6" in args


def test_nvidia_nim_provider_and_talk_routing(monkeypatch):
    import httpx
    from freefall.config import Config
    from freefall.providers import get_provider, groq

    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    provider = get_provider(groq.NVIDIA, Config())
    assert provider.base_url == "https://integrate.api.nvidia.com/v1"
    assert provider.model == "nvidia/nemotron-3.5-super-vl-120b-a12b"

    s = Session()
    s.cloud_key = "nvapi-test"
    with patch.object(httpx.Client, "post") as post:
        post.return_value = httpx.Response(
            200,
            request=httpx.Request("POST", groq.NVIDIA_URL),
            json={"choices": [{"finish_reason": "stop", "message": {"content": "ok"}}]},
        )
        assert s.route(groq.NVIDIA, [{"role": "user", "content": "hi"}]) == "ok"
        assert post.call_args.args[0] == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert post.call_args.kwargs["json"]["model"] == "nvidia/nemotron-3.5-super-vl-120b-a12b"


def test_conversational_what_i_want_intro_routes_to_task():
    s = Session()
    s.auto_mouse = True
    kind, task = s.command("What I want from you is close this window.")
    assert kind == "Task"
    assert task == "close this window"
    kind2, task2 = s.command("what I want is you to minimize the window")
    assert kind2 == "Task"
    assert task2 == "minimize the window"
    kind3, task3 = s.command("control my mouse and check minimize this anti-gravity")
    assert kind3 == "Task"
    assert "minimize" in task3.lower()


def test_fluent_command_routing_and_nemotron_space():
    from freefall.commands import NORM1000, model_space

    assert model_space("nvidia/nemotron-3.5-super-vl-120b-a12b") == NORM1000
    s = Session()
    s.auto_mouse = True
    with patch.object(s.navigator, "search", side_effect=AssertionError("should not scan disk")):
        assert s.command("open chrome") == ("Task", "open chrome")
        assert s.command("go to youtube") == ("Task", "go to youtube")
    assert s.command("scroll down and click sign in") == ("Task", "scroll down and click sign in")
    assert s.command("move to Submit and click") is None

    rows = [{"name": "Submit", "role": "ControlType.Button", "x": 250, "y": 350}]
    with (
        patch("voice_control.win32gui.GetForegroundWindow", return_value=123),
        patch("voice_control.win32gui.WindowFromPoint", return_value=123),
        patch("voice_control.win32gui.GetAncestor", return_value=123),
        patch("voice_control.external", return_value=True),
        patch("voice_control.win32api.GetCursorPos", return_value=(500, 500)),
        patch("voice_control.controls", return_value=rows),
        patch("voice_control.glide", return_value=True),
        patch("voice_control.win32api.mouse_event"),
    ):
        assert vc.respond(s, "ollama:gemma4:e2b", [], "control my mouse and click submit", lambda *a: "", _fake_capture) == "Clicked."


def test_open_uses_mouse_task_not_direct_launch_when_hands_free(monkeypatch):
    import ctypes
    from types import SimpleNamespace
    from freefall.act.events import OSEvent
    from freefall.act.windows import WindowsBackend
    from freefall.brain.prompt import build_context
    from freefall.types import Frame

    s = Session()
    s.auto_mouse = True
    with (
        patch("desktop_tasks.launch", side_effect=AssertionError("should not launch directly")),
        patch.object(s.navigator, "handle", side_effect=AssertionError("should not use explorer direct open")),
    ):
        assert s.command("open notepad") == ("Task", "open notepad")
        assert s.command("open downloads") == ("Task", "open downloads")

    monkeypatch.setenv("SKYFALL_GLIDE", "1")
    monkeypatch.setenv("SKYFALL_MOUSE_FIRST", "1")

    def fake_get_cursor(pt_ptr):
        pt = ctypes.cast(pt_ptr, ctypes.POINTER(ctypes.wintypes.POINT)).contents
        pt.x, pt.y = 0, 0
        return 1

    b = WindowsBackend.__new__(WindowsBackend)
    b._user32 = SimpleNamespace(GetCursorPos=fake_get_cursor)
    b._virtual_screen = lambda: (0, 0, 1920, 1080)
    sent = []
    b._dispatch = sent.append
    with patch("freefall.act.windows.time.sleep"):
        b.post(OSEvent("mouse_move", 500, 500))
    assert len(sent) >= 12  # visible travel before the action

    ctx = build_context(task="open chrome", frame=Frame(b"", 1280, 720, 0), turn=1, max_turns=10, held="none", confirmed=[], feedback=[])
    assert "Mouse-first rule:" in ctx


def test_browser_and_type_commands_hands_free():
    s = Session()
    s.auto_mouse = True
    assert s.command("open chrome open youtube") == ("Task", "open chrome open youtube")
    assert s.command("open youtube") == ("Task", "open youtube")
    assert s.command("go to any browser") == ("Task", "go to any browser")
    assert s.command("type youtube and press enter") == ("Task", "type youtube and press enter")
    assert s.command("zoom in on the page") == ("Task", "zoom in on the page")
    assert s.command("sign in to my account") == ("Task", "sign in to my account")
    assert s.command("what is on my screen") is None
    assert s.command("hello") is None

    posted = []
    with (
        patch("voice_control.win32gui.GetForegroundWindow", return_value=123),
        patch("voice_control.external", return_value=True),
        patch("voice_control.controls", return_value=[]),
        patch("voice_control.win32api.GetCursorPos", return_value=(500, 500)),
        patch("freefall.act.windows.WindowsBackend.post", side_effect=posted.append),
    ):
        assert vc.respond(s, "ollama:gemma4:e2b", [], "type YouTube", lambda *a: "", _fake_capture) == "Typed the text."
        assert "".join(e.text for e in posted) == "YouTube"
        assert not any(ev[0] == "Review" for ev in s.events.queue)


def test_one_click_per_turn_and_no_spam_repeat(monkeypatch):
    import asyncio
    from freefall.act.backend import make_input_backend
    from freefall.act.executor import Executor
    from freefall.brain.loop import Brain, BrainConfig
    from freefall.capture.ring import FrameRing
    from freefall.clock import SessionClock
    from freefall.decide.local import LocalDecider
    from freefall.providers.fake import FakeProvider
    from freefall.safety.gate import SafetyGate
    from freefall.types import DisplayGeometry, Frame

    s = Session()
    s.auto_mouse = True
    assert s.command("So Skyfold, what I want is to open Chrome") == ("Task", "open Chrome")

    monkeypatch.setenv("SKYFALL_MOUSE_FIRST", "1")
    clock = SessionClock()
    ring = FrameRing(4)
    disp = DisplayGeometry(1, 0, 0, 1280, 720, 1.0)
    ring.push(Frame(b"f1", 1280, 720, 0.0, seq=1, changed=True, display=disp))

    provider = FakeProvider(
        script=[
            'move 950 18\nclick 950 18\nmove 950 18\nclick 950 18\ntype "youtube"\n',
            "click 950 18\n",
            'type "youtube"\npress return\n',
            'done "opened youtube"\n',
        ]
    )
    executor = Executor(make_input_backend(False), clock)
    gate = SafetyGate(LocalDecider(), live=False, confirmations=False)

    async def fake_settle(_self):
        seq = (ring.newest().seq if ring.newest() else 0) + 1
        ring.push(Frame(f"f{seq}".encode(), 1280, 720, clock.now(), seq=seq, changed=True, display=disp))
        return False

    monkeypatch.setattr(Brain, "_settle", fake_settle)
    brain = Brain(
        provider=provider,
        executor=executor,
        gate=gate,
        ring=ring,
        clock=clock,
        decider=LocalDecider(),
        config=BrainConfig(max_turns=6, dry_run=True, verify_done=False),
    )
    res = asyncio.run(brain.run("open a new tab and type youtube"))
    assert res.status == "done"
    clicks = [t for t in res.timings if t.command.startswith("click ")]
    types = [t for t in res.timings if t.command.startswith("type ")]
    assert len(clicks) == 1
    assert len(types) == 1


def test_in_process_task_runner_stays_in_talk_and_reports_outcome():
    from unittest.mock import MagicMock

    s = Session()
    s.auto_mouse = True
    ran = []

    def fake_runner(task):
        ran.append(task)
        return True, "Done: opened YouTube"

    s.task_runner = fake_runner
    s.exchange = MagicMock(return_value="")
    with (
        patch("voice_control.recognize"),
        patch("voice_control.listen", side_effect=["open chrome and type youtube", "stop listening"]),
        patch("companion.subprocess.Popen"),
    ):
        s.run("nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b")
    assert ran == ["open chrome and type youtube"]
    s.exchange.assert_not_called()
    assert ("Speaking", "Skyfall  ·  Done: opened YouTube") in list(s.events.queue)


def test_warm_live_runner_verifies_completion(monkeypatch, tmp_path):
    from freefall.act.backend import make_input_backend
    from freefall.capture.ring import FrameRing
    from freefall.decide.fake import FakeDecider
    from freefall.providers.fake import FakeProvider
    from freefall.telemetry import Telemetry
    from freefall.types import DisplayGeometry, Frame
    from live_runner import WarmLiveRunner

    runner = WarmLiveRunner("fake:demo")
    ring = FrameRing(4)
    disp = DisplayGeometry(1, 0, 0, 1280, 720, 1.0)
    ring.push(Frame(b"f1", 1280, 720, 0.0, seq=1, changed=True, display=disp))

    runner._ring = ring
    runner._exec_backend = make_input_backend(False)
    runner._provider = FakeProvider(script=['done "opened youtube"\n'])
    runner._verifier = FakeDecider({"step_done": 0.95})
    runner._warmed = True
    from freefall.clock import SessionClock
    from unittest.mock import MagicMock
    runner._capturer = MagicMock(clock=SessionClock())
    task_clocks = []

    def telemetry(_runs_dir, clock):
        task_clocks.append(clock)
        return Telemetry(tmp_path, clock)

    class DummyMonitor:
        error = None
        last_user_input = None
        def start(self): return self
        def stop(self): pass
        def idle_for(self): return 99.0

    monkeypatch.setattr("freefall.act.interrupt.UserInputMonitor", lambda *a, **kw: DummyMonitor())
    monkeypatch.setattr("freefall.telemetry.Telemetry", telemetry)
    monkeypatch.setattr("freefall.capture.displays.cursor_position", lambda: (500, 500))
    monkeypatch.setattr("windows_context.front_title", lambda: "YouTube")
    ok, msg = runner.run_task("open youtube")
    assert ok is True and "opened youtube" in msg

    # Multi-step loop: step 1 is not done yet (p=0.1 -> keeps looping), step 2 achieves goal (p=0.95 -> done!)
    class TwoStepDecider:
        name = "two-step"
        def __init__(self):
            self.n = 0
        async def decide(self, questions, *, text="", images=(), state=None):
            from freefall.decide.base import Answer
            self.n += 1
            p = 0.1 if self.n == 1 else 0.95
            return [Answer(q.name, q.kind, probability=p, backend="two-step") for q in questions]

    runner._provider = FakeProvider(script=['click 500 500\n', 'type "youtube"\n', 'done "opened"\n'])
    runner._verifier = TwoStepDecider()
    ok_loop, msg_loop = runner.run_task("open chrome and type youtube")
    assert ok_loop is True and runner._verifier.n >= 2

    runner._provider = FakeProvider(script=['done "opened youtube"\n'] * 12)
    runner._verifier = FakeDecider({"step_done": 0.1})
    ok2, msg2 = runner.run_task("open youtube")
    assert ok2 is False and "can't confirm" in msg2
    assert task_clocks == [runner._capturer.clock] * 3
    # Stop while a provider is silent. The next run must acquire the same lock.
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor
    waiting = threading.Event()

    async def stalled(*args, **kwargs):
        waiting.set()
        await asyncio.Event().wait()
        yield "unreachable"

    runner._provider.stream = stalled
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(runner.run_task, "open youtube")
        try:
            assert waiting.wait(3)
        finally:
            runner.cancel()
        assert pending.result(timeout=3) == (False, "Stopped.")
    runner._provider = FakeProvider(script=['done "opened youtube"\n'])
    runner._verifier = FakeDecider({"step_done": 0.95})
    assert runner.run_task("open youtube")[0]
    runner.close()


def test_windows_context_hints_and_brain_hints_fn():
    import asyncio
    from freefall.act.backend import make_input_backend
    from freefall.brain.loop import Brain, BrainConfig
    from freefall.capture.ring import FrameRing
    from freefall.clock import SessionClock
    from freefall.decide.local import LocalDecider
    from freefall.providers.fake import FakeProvider
    from freefall.safety.gate import SafetyGate
    from freefall.types import DisplayGeometry, Frame
    from windows_context import WindowsContext

    wc = WindowsContext()
    frame = Frame(b"f1", 1280, 720, 0.0, seq=1, changed=True, display=DisplayGeometry(1, 0, 0, 1920, 1152, 1.0))
    with (
        patch("windows_context.win32gui.GetForegroundWindow", return_value=111),
        patch("windows_context.win32process.GetWindowThreadProcessId", return_value=(1, 99999)),
        patch("windows_context.win32gui.GetWindowText", return_value="New Tab - Google Chrome"),
        patch("windows_context._proc_name", return_value="chrome.exe"),
        patch("windows_context.win32gui.EnumWindows", side_effect=lambda cb, _: None),
        patch("windows_context._taskbar_hwnd", return_value=222),
        patch.object(
            wc,
            "_query",
            side_effect=[
                [{"name": "Clock 8:33 PM", "x": 1843, "y": 1114}, {"name": "Google Chrome", "x": 960, "y": 576}],
                [{"name": "New Tab", "role": "ControlType.Button", "x": 960, "y": 23}],
            ],
        ),
    ):
        hints = wc.hints(frame, "norm1000")
    assert any("Google Chrome at 500 500" in h and "Clock" not in h for h in hints)
    assert any("New Tab[Button] at 500 20" in h for h in hints)

    from freefall.act.executor import Executor
    clock = SessionClock()
    ring = FrameRing(4)
    ring.push(frame)
    provider = FakeProvider(script=['done "ok"\n'])
    brain = Brain(
        provider=provider,
        decider=LocalDecider(),
        ring=ring,
        executor=Executor(make_input_backend(False), clock),
        gate=SafetyGate(LocalDecider(), live=False, confirmations=False),
        clock=clock,
        hints_fn=lambda f, s: ["Taskbar buttons (space-separated X Y): Google Chrome at 500 500"],
        config=BrainConfig(max_turns=2, dry_run=True, verify_done=False),
    )
    res = asyncio.run(brain.run("open chrome"))
    assert res.status == "done"
    assert "Google Chrome at 500 500" in provider.calls[0]["messages"][1].content


def test_single_window_goal_stops_immediately_and_app_finder_tip():
    import asyncio
    from freefall.act.backend import make_input_backend
    from freefall.act.executor import Executor
    from freefall.brain.loop import Brain, BrainConfig
    from freefall.capture.ring import FrameRing
    from freefall.clock import SessionClock
    from freefall.decide.local import LocalDecider
    from freefall.providers.fake import FakeProvider
    from freefall.safety.gate import SafetyGate
    from freefall.types import DisplayGeometry, Frame
    from windows_context import WindowsContext, resolve_window_goal

    s = Session()
    s.auto_mouse = True
    assert s.command("Yeah, we can close this window") == ("Task", "close this window")

    iconic = [False]
    with (
        patch("windows_context.win32gui.GetForegroundWindow", return_value=777),
        patch("windows_context.win32gui.IsWindowVisible", return_value=True),
        patch("windows_context.win32gui.IsWindow", return_value=True),
        patch("windows_context.win32gui.IsIconic", side_effect=lambda _h: iconic[0]),
        patch("windows_context.win32process.GetWindowThreadProcessId", return_value=(1, 88888)),
        patch("windows_context.win32gui.GetWindowText", return_value="Notepad"),
    ):
        goal = resolve_window_goal("minimize this window")
        assert goal is not None and goal[0] == "minimize" and goal[1] == 777
        check_done = goal[3]
        assert check_done() is None

        clock = SessionClock()
        ring = FrameRing(4)
        frame = Frame(b"f1", 1280, 720, 0.0, seq=1, changed=True, display=DisplayGeometry(1, 0, 0, 1920, 1152, 1.0))
        ring.push(frame)
        # Model tries to keep clicking on turn 2, but goal_done_fn stops immediately after turn 1 minimizes Notepad!
        provider = FakeProvider(script=["click 900 15\n", "click 900 15\n"])
        brain = Brain(
            provider=provider,
            decider=LocalDecider(),
            ring=ring,
            executor=Executor(make_input_backend(False), clock),
            gate=SafetyGate(LocalDecider(), live=False, confirmations=False),
            clock=clock,
            goal_done_fn=lambda: "Minimized Notepad" if iconic[0] else None,
            config=BrainConfig(max_turns=5, dry_run=True, verify_done=False),
        )

        async def _mark_minimized(_self):
            iconic[0] = True
            return False

        with patch.object(Brain, "_settle", _mark_minimized):
            res = asyncio.run(brain.run("minimize this window"))
        assert res.status == "done" and res.turns == 1 and "Minimized Notepad" in res.summary

    wc = WindowsContext()
    wc.set_task("open Spotify")
    with (
        patch("windows_context.win32gui.GetForegroundWindow", return_value=111),
        patch("windows_context.win32process.GetWindowThreadProcessId", return_value=(1, 99999)),
        patch("windows_context.win32gui.GetWindowText", return_value="Paint"),
        patch("windows_context._proc_name", return_value="mspaint.exe"),
        patch("windows_context.win32gui.EnumWindows", side_effect=lambda cb, _: None),
        patch("windows_context._taskbar_hwnd", return_value=222),
        patch.object(
            wc,
            "_query",
            side_effect=[
                [{"name": "Search", "x": 440, "y": 1114}],
                [{"name": "Brush", "role": "ControlType.Button", "x": 100, "y": 100},
                 {"name": "Don't save", "role": "ControlType.Button", "x": 600, "y": 600}],
            ],
        ),
    ):
        hints = wc.hints(frame, "norm1000")
    assert any("App finder tip: 'Spotify'" in h and "Click Search at" in h for h in hints)
    ctrl_line = next(h for h in hints if h.startswith("Active window UI controls"))
    assert ctrl_line.index("Don't save") < ctrl_line.index("Brush")

    # Auto-hidden taskbar (items at y=1114 below 1080 display height) + Search open guidance
    frame_1080 = Frame(b"f1", 1280, 720, 0.0, seq=1, changed=True, display=DisplayGeometry(1, 0, 0, 1920, 1080, 1.0))
    wc2 = WindowsContext()
    wc2.set_task("open chrome")
    with (
        patch("windows_context._taskbar_autohide", return_value=True),
        patch("windows_context.win32gui.GetForegroundWindow", return_value=111),
        patch("windows_context.win32process.GetWindowThreadProcessId", return_value=(1, 99999)),
        patch("windows_context.win32gui.GetWindowText", return_value="upstream - File Explorer"),
        patch("windows_context._proc_name", return_value="explorer.exe"),
        patch("windows_context.win32gui.EnumWindows", side_effect=lambda cb, _: None),
        patch("windows_context._taskbar_hwnd", return_value=222),
        patch.object(wc2, "_query", side_effect=[[{"name": "Google Chrome", "x": 835, "y": 1114}], []]),
    ):
        hints_auto = wc2.hints(frame_1080, "norm1000")
    assert any("auto-hidden taskbar" in h and "Move 500 999" in h for h in hints_auto)


def test_auto_mouse_executes_without_review_popup():
    s = Session()
    s.auto_mouse = True
    with (
        patch("voice_control.win32gui.GetForegroundWindow", return_value=123),
        patch("voice_control.win32gui.WindowFromPoint", return_value=123),
        patch("voice_control.win32gui.GetAncestor", return_value=123),
        patch("voice_control.external", return_value=True),
        patch("voice_control.win32api.GetCursorPos", return_value=(300, 400)),
        patch("voice_control.controls", return_value=[]),
        patch("voice_control.win32api.mouse_event") as mouse_event,
    ):
        assert vc.respond(s, "ollama:gemma4:e2b", [], "click here", lambda *a: "", _fake_capture) == "Clicked."
        assert vc.respond(s, "ollama:gemma4:e2b", [], "right click", lambda *a: "", _fake_capture) == "Right clicked."
        assert vc.respond(s, "ollama:gemma4:e2b", [], "double click here", lambda *a: "", _fake_capture) == "Double clicked."
        assert vc.respond(s, "ollama:gemma4:e2b", [], "middle click here", lambda *a: "", _fake_capture) == "Middle clicked."
        assert vc.respond(s, "ollama:gemma4:e2b", [], "hold mouse", lambda *a: "", _fake_capture) == "Holding mouse button."
        assert vc.respond(s, "ollama:gemma4:e2b", [], "release mouse", lambda *a: "", _fake_capture) == "Released mouse button."
        assert vc.respond(s, "ollama:gemma4:e2b", [], "scroll down a lot", lambda *a: "", _fake_capture) == "Scrolled."
        assert vc.respond(s, "ollama:gemma4:e2b", [], "scroll right", lambda *a: "", _fake_capture) == "Scrolled."
        assert not any(ev[0] == "Review" for ev in s.events.queue)
        assert mouse_event.call_count >= 13


def test_drag_and_move_and_click():
    s = Session()
    s.auto_mouse = True
    rows = [{"name": "Submit", "role": "ControlType.Button", "x": 250, "y": 350}]
    with (
        patch("voice_control.win32gui.GetForegroundWindow", return_value=123),
        patch("voice_control.win32gui.WindowFromPoint", return_value=123),
        patch("voice_control.win32gui.GetAncestor", return_value=123),
        patch("voice_control.external", return_value=True),
        patch("voice_control.win32api.GetCursorPos", return_value=(500, 500)),
        patch("voice_control.controls", return_value=rows),
        patch("voice_control.glide", return_value=True) as glide,
        patch("voice_control.win32api.mouse_event") as mouse_event,
    ):
        assert vc.respond(s, "ollama:gemma4:e2b", [], "drag right a bit", lambda *a: "", _fake_capture) == "Dragged."
        glide.assert_called_with(s, (590, 500))
        assert vc.respond(s, "ollama:gemma4:e2b", [], "move to submit and click", lambda *a: "", _fake_capture) == "Clicked."
        glide.assert_called_with(s, (250, 350))
        assert mouse_event.call_count >= 4


def test_relative_mouse_move():
    s = Session()
    with (
        patch("voice_control.win32gui.GetForegroundWindow", return_value=123),
        patch("voice_control.win32api.GetCursorPos", return_value=(500, 500)),
        patch("voice_control.controls", return_value=[]),
        patch("voice_control.glide", return_value=True) as glide,
    ):
        res = vc.respond(s, "ollama:gemma4:e2b", [], "move my mouse left a bit", lambda *a: "", _fake_capture)
        assert res == "Pointer moved."
        glide.assert_called_once_with(s, (410, 500))


def test_named_point_partial_match():
    region = {"left": 0, "top": 0, "width": 1000, "height": 1000}
    rows = [{"name": "Save Changes", "role": "ControlType.Button", "x": 200, "y": 300}]
    with (
        patch("voice_control.win32gui.GetForegroundWindow", return_value=123),
        patch("voice_control.win32gui.WindowFromPoint", return_value=123),
        patch("voice_control.win32gui.GetAncestor", return_value=123),
    ):
        hit = vc.named_point("right click save", region, rows)
        assert hit == ({"action": "right_click", "text": "Save Changes", "x": 0, "y": 0}, (200, 300))
