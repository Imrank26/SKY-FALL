import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image, ImageDraw

from companion import Session
from freefall.decide.fake import FakeDecider
from live_runner import WarmLiveRunner
from paint_strokes import _changed_shape
from task_plan import TaskPlan
from test_brain import make
import intents


def test_search_does_not_swallow_the_next_action():
    assert intents.plan("search for recipes then click the first result", {}) is None


def test_browser_tab_switch_requires_browser():
    with patch("intents._front_browser", return_value="chrome.exe"):
        assert intents.plan("switch to tab 3", {}) == [("browser_keys", ("control", "3"))]
    with patch("intents._front_browser", return_value=None):
        assert intents.plan("switch to tab 3", {}) is None


def test_focus_loss_releases_modifier():
    with patch("intents.current_window", return_value=9), \
         patch("intents.win32gui.GetForegroundWindow", side_effect=[9, 9, 10]), \
         patch("intents.win32api.keybd_event") as event:
        with pytest.raises(OSError):
            intents._press(("control", "c"))
    assert [call.args[0] for call in event.call_args_list] == [17, 17]
    assert event.call_args.args[2] == intents.win32con.KEYEVENTF_KEYUP


@pytest.mark.parametrize("task", [
    'type "open Paint then draw a circle"',
    "open Chrome then send a message",
    "open Paint then close it",
    "search for open Paint then draw a circle",
    "do not open Paint then draw a circle",
])
def test_keep_context_sensitive_requests_together(task):
    assert TaskPlan.parse(task).steps == (task,)


def test_incomplete_plan_keeps_remaining_steps():
    runner = WarmLiveRunner("fake:demo")
    runner._attempt = AsyncMock(side_effect=[
        ("done", True, "Ready", []), ("unverified", False, "Unclear", [])
    ])
    try:
        ok, reply = runner.run_task("open Chrome then click Settings then select Privacy")
        assert not ok and "step 2 of 3" in reply
        assert runner.remaining == ("click Settings", "select Privacy")
        assert runner._attempt.await_count == 2
    finally:
        runner.close()


def test_local_paint_sequence_works_without_model():
    runner = WarmLiveRunner("ollama:gemma4:e2b")
    runner._open_paint = AsyncMock(return_value=(True, "Ready"))
    runner._ensure_warm = AsyncMock(side_effect=AssertionError("unexpected model call"))
    try:
        with patch("paint_strokes.draw_shape", return_value=(True, "Circle drawn")) as draw:
            ok, reply = runner.run_task("Open Paint and draw a circle")
        assert ok and "2 steps" in reply
        assert draw.call_args.args[0] == "draw a circle"
        runner._ensure_warm.assert_not_awaited()
    finally:
        runner.close()


def test_uncertain_verdict_stops_without_replaying():
    brain, provider, _, _ = make(['done "complete"\n'] * 3, FakeDecider({"step_done": .5}),
                                 dry_run=False, uncertain_from=.4, done_threshold=.8)
    result = asyncio.run(brain.run("Open settings"))
    assert result.status == "unverified" and len(provider.calls) == 1


def test_rectangle_cannot_verify_circle():
    blank = Image.new("RGB", (207, 207), "white")
    changed = blank.copy()
    ImageDraw.Draw(changed).rectangle((3, 3, 203, 203), outline="black", width=3)
    assert _changed_shape(blank, changed, 200, 200, "square")
    assert not _changed_shape(blank, changed, 200, 200, "circle")


def test_typed_worker_uses_runner_and_closes_resources():
    session = Session()
    session.warm_runner = MagicMock()
    session.task_runner = MagicMock(return_value=(True, "Ready"))
    session.run_typed("open settings")
    session.task_runner.assert_called_once_with("open settings")
    session.warm_runner.close.assert_called_once()
    assert list(session.events.queue) == [("Result", "Ready"), ("End", "")]
