"""No invented speech, no stray tabs, and the arrow arrives before the action."""
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from companion import Session, WAKE
from freefall.commands import parse_line
from freefall.providers import groq
import intents
import voice_control as vc
from windows_context import WindowsContext

APPS = {"google chrome": ("Google Chrome", "c"), "antigravity": ("Antigravity", "a"),
        "antigravity ide": ("Antigravity IDE", "i"), "notepad": ("Notepad", "n")}


@pytest.mark.parametrize("text", ["I'm sorry. " * 40, "I'm not sure if " * 30, "Thank you.", "Thank you. Thank you.", "you", ""])
def test_invented_speech_is_dropped(text):
    assert not vc.plausible(text)


@pytest.mark.parametrize("text", ["Open Chrome.", "Close this tab", "open chrome and then open notepad and then open paint", "yes", "No."])
def test_real_requests_are_kept(text):
    assert vc.plausible(text)


def test_noise_never_reaches_whisper():
    noise = np.random.default_rng(1).normal(0, .05, 48000).astype("float32")
    with patch.dict(vc._models, clear=True), patch("faster_whisper.WhisperModel", side_effect=AssertionError):
        assert vc.recognize(noise) == ""


@pytest.mark.parametrize("heard,app", [("open anti-gravity", "antigravity"), ("Now open anti gravity ID", "antigravity ide")])
def test_misheard_app_names(heard, app):
    assert [s[:2] for s in intents.plan(heard, APPS)] == [("app", app)]


def test_chrome_profile_by_name():
    with patch("intents.chrome_profiles", return_value={"Tingrani": "Profile 3", "Work": "Default"}):
        assert intents.plan("Open Chrome named as Tingran", APPS) == [("profile", "Profile 3", "Tingrani")]
        assert intents.plan("open chrome profile zebra", APPS)[0][0] == "noprofile"


def test_close_all_tabs_is_direct():
    with patch("intents._browser_windows", return_value=[7, 8]):
        assert intents.plan("close all the tabs", APPS) == [("alltabs", (7,))]
        assert intents.plan("and close all the tabs from the chrome", APPS) == [("alltabs", (7, 8))]


def run_lines(lines):
    ctx = WindowsContext()
    ctx.set_task("open something")
    with patch("intents.installed_apps", return_value=APPS), patch.object(WindowsContext, "_on_caption", return_value=False):
        return [ctx.refuse(parse_line(raw, width=1280, height=720), None) for raw in lines]


def test_search_never_opens_a_web_page():
    assert "web search" in run_lines(["press win", 'type "Chrome named as Tingran"', "press return"])[2]


def test_an_app_is_launched_once():
    replies = run_lines(["press win", 'type "notepad"', "press return"] * 2)
    assert replies[:5] == [None] * 5 and "already launched" in replies[5]


def test_return_elsewhere_is_allowed():
    assert run_lines(["click 600 61", 'type "youtube.com"', "press return"]) == [None] * 3


def test_arrow_lands_before_the_window_is_minimized():
    order = []
    with patch("intents.current_window", return_value=42), patch("intents.win32gui.IsIconic", return_value=False), \
         patch("intents.win32gui.GetWindowRect", return_value=(0, 0, 1000, 700)), \
         patch("intents._window", side_effect=lambda a, h: order.append(("act", a, h)) or "ok"):
        intents.execute([("window", "minimize", None)], point=lambda x, y, label: order.append(("point", label)))
    assert order == [("point", "Minimizing this window"), ("act", "minimize", 42)]


def test_one_bad_reply_keeps_the_cloud_model():
    session = Session()
    session.cloud_key = "k"
    with patch("companion.groq.vision", side_effect=[groq.ProviderError("hiccup"), "good"]):
        assert session.route(groq.NVIDIA, []) == "good"
    with patch("companion.groq.vision", side_effect=groq.ProviderError("down")), patch("companion.chat", return_value="local"):
        assert session.route(groq.NVIDIA, []) == "local"
    assert session.cloud_key == "k" and session.retry_at > 0


@pytest.mark.parametrize("heard", ["Skyfall, open Chrome", "Hey Skyfall open Chrome", "Sky fall, open Chrome", "Skype all, open Chrome"])
def test_wake_name(heard):
    assert heard[WAKE.match(heard).end():] == "open Chrome"


def test_wake_mode_ignores_other_talk():
    session = Session()
    session.wake = session.auto_mouse = True
    session.exchange = MagicMock(return_value="")
    session.decide = MagicMock(return_value=("x", ("Ignore", "")))
    with patch("voice_control.recognize"), patch("companion.subprocess.Popen"), \
         patch("voice_control.listen", side_effect=["Open the door please", "Skyfall, open Chrome", "stop listening"]):
        session.run("nvidia:x")
    assert [c.args[0] for c in session.decide.call_args_list] == ["open Chrome"]
