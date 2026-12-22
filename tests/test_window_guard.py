"""The model may not close or minimize windows the user did not ask about."""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from companion import Session
from freefall.commands import parse_line
import intents
from windows_context import WindowsContext


def context(task):
    ctx = WindowsContext()
    ctx.set_task(task)
    return ctx


def line(raw):
    return parse_line(raw, width=1280, height=720)


@pytest.mark.parametrize("raw", ["click 1192 15", "press alt+f4", "press win+down", "press ctrl+w", "press win+d"])
def test_window_controls_are_refused_when_not_asked(raw):
    with patch.object(WindowsContext, "_on_caption", return_value=True):
        assert "does not ask" in context("search youtube").refuse(line(raw), None)


def test_only_one_window_is_touched():
    ctx = context("minimize this tab")
    with patch.object(WindowsContext, "_on_caption", return_value=True):
        assert ctx.refuse(line("click 1192 15"), None) is None
        assert "already handled" in ctx.refuse(line("click 1192 15"), None)
        ctx.set_task("minimize all windows")
        assert [ctx.refuse(line("click 1192 15"), None) for _ in range(3)] == [None] * 3


def test_ordinary_actions_are_allowed():
    ctx = context("search youtube")
    with patch.object(WindowsContext, "_on_caption", return_value=False):
        assert ctx.refuse(line("click 500 60"), None) is None
        assert ctx.refuse(line("press return"), None) is None
        assert ctx.refuse(line('type "hi"'), None) is None


def test_points_use_screenshot_pixels_and_control_size():
    ctx = WindowsContext()
    ctx._points = [("Address and search bar", "Edit", 600, 61, 250, 14), ("Reload", "Button", 100, 61, 12, 12)]
    assert ctx.name_at(420, 63) == "Address and search bar" and ctx.is_field(420, 63)
    assert not ctx.is_field(100, 61) and ctx.name_at(900, 400) == ""


@pytest.mark.parametrize("field,commands", [(True, 3), (False, 1)])
def test_typing_may_follow_a_click_only_in_a_text_box(monkeypatch, field, commands):
    from freefall.act.backend import make_input_backend
    from freefall.act.executor import Executor
    from freefall.brain.loop import Brain, BrainConfig
    from freefall.capture.ring import FrameRing
    from freefall.clock import SessionClock
    from freefall.decide.local import LocalDecider
    from freefall.providers.fake import FakeProvider
    from freefall.safety.gate import SafetyGate
    from freefall.types import DisplayGeometry, Frame

    monkeypatch.setenv("SKYFALL_MOUSE_FIRST", "1")
    clock, ring = SessionClock(), FrameRing(4)
    ring.push(Frame(b"f", 1280, 720, 0.0, seq=1, changed=True, display=DisplayGeometry(1, 0, 0, 1280, 720, 1.0)))
    brain = Brain(provider=FakeProvider(script=['click 600 61\ntype "youtube.com"\npress return\n']),
                  executor=Executor(make_input_backend(False), clock),
                  gate=SafetyGate(LocalDecider(), live=False, confirmations=False), ring=ring, clock=clock,
                  decider=LocalDecider(), is_field_fn=lambda x, y: field,
                  config=BrainConfig(max_turns=1, dry_run=True, verify_done=False))
    assert asyncio.run(brain.run("search youtube")).commands == commands


@pytest.mark.parametrize("phrase", ["minimize this tab", "What I want from you is minimized this tab.",
                                    "minimize this test"])
def test_minimize_never_reaches_the_model(phrase):
    with patch("intents.find_window", return_value=None), patch("intents._find_titled", return_value=None):
        assert intents.plan(phrase, {}) == [("window", "minimize", None)]


def test_unknown_window_is_reported_not_guessed():
    with patch("intents.find_window", return_value=None), patch("intents._find_titled", return_value=None), \
         patch("intents._open_names", return_value="Google Chrome"), \
         patch("intents.win32gui.ShowWindow", side_effect=AssertionError("touched a window")):
        assert "didn't touch any" in intents.execute(intents.plan("minimize spotify", {}))


@pytest.mark.parametrize("phrase,url", [
    ("Okay, now search on this tab, YouTube.", "https://www.youtube.com"),
    ("search for lofi music in this tab", "https://www.google.com/search?q=lofi+music"),
    ("open youtube in this tab", "https://www.youtube.com"),
])
def test_this_tab_is_reused(phrase, url):
    with patch("intents._front_browser", return_value="chrome.exe"):
        assert [s[:2] for s in intents.plan(phrase, {})] == [("here", url)]


def test_confirmed_guess_uses_the_direct_route():
    session = Session()
    session.auto_mouse = session.instant = True
    session.pending = ("minimize this tab", float("inf"))
    with patch("intents.installed_apps", return_value={}), patch("intents.execute", return_value="Minimized.") as run:
        assert session.decide("Yes, yes", "m")[1] == ("Speaking", "Minimized.")
    assert run.call_args.args[0] == [("window", "minimize", None)]
