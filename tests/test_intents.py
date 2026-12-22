"""The instant router, the speech gate and the confirmations. Nothing here touches the desktop."""
from unittest.mock import MagicMock, patch

import pytest

from companion import Session
import intents
from windows_context import resolve_window_goal

APPS = {name: (name.title(), name + "!id") for name in
        ("google chrome", "notepad", "paint", "settings", "visual studio code", "windows media player")}


def kinds(steps):
    return [step[:2] for step in steps] if steps else steps


@pytest.mark.parametrize("phrase,expected", [
    ("So Skyfold, what I want is to open Chrome", [("app", "google chrome")]),
    ("From you, this open chrome", [("app", "google chrome")]),
    ("open vs code", [("app", "visual studio code")]),
    ("open chrome and then open notepad", [("app", "google chrome"), ("app", "notepad")]),
    ("open chrome, open youtube", [("url", "https://www.youtube.com")]),
    ("open a chrome tab and type youtube.com", [("url", "https://youtube.com")]),
    ("open youtube and search for lofi music", [("url", "https://www.youtube.com/results?search_query=lofi+music")]),
    ("search for salt and pepper", [("url", "https://www.google.com/search?q=salt+and+pepper")]),
    ("open a tab and", [("tab", "new")]),
    ("close this tab", [("tab", "close")]),
    ("close this window", [("window", "close")]),
    ("hi can you turn this window off", [("window", "close")]),
    ("minimise the window", [("window", "minimize")]),
])
def test_understood_requests(phrase, expected):
    assert kinds(intents.plan(phrase, APPS)) == expected


def test_address_is_handed_to_the_named_browser():
    assert intents.plan("open chrome and type youtube", APPS) == [
        ("url", "https://www.youtube.com", "youtube", "chrome.exe")]


@pytest.mark.parametrize("request_text,kind", [
    ("In Notepad, create a new Notepad document.", "document"),
    ("In Notepad create a new notepad", "document"),
    ("create a new tab and", "tab"),
])
def test_notepad_new_document(request_text, kind):
    with patch("intents.win32gui.GetForegroundWindow", return_value=42), patch("intents._exe", return_value="notepad.exe"):
        assert intents.plan(request_text, APPS) == [("notepad_new", 42, kind)]
    with patch("intents.win32gui.GetForegroundWindow", return_value=43), patch("intents._press") as press:
        assert "lost focus" in intents.execute([("notepad_new", 42, kind)])
        press.assert_not_called()


def test_multiple_addresses_keep_the_named_browser():
    steps = intents.plan("open chrome and open youtube and open github", APPS)
    assert [step[3] for step in steps] == ["chrome.exe", "chrome.exe"]


@pytest.mark.parametrize("phrase", ["scroll down", "go to youtube", "search for weather", "close this window"])
def test_simple_actions_need_no_app_catalog(phrase):
    with patch("intents.installed_apps", side_effect=AssertionError("unexpected app discovery")):
        assert intents.plan(phrase)


def test_talk_plans_a_clear_request_only_once():
    session = Session()
    session.auto_mouse = session.instant = True
    steps = [("app", "notepad", "notepad!id")]
    with patch("intents.plan", return_value=steps) as plan, patch("intents.execute", return_value="Opening Notepad."):
        assert session.decide("open notepad", "m")[1] == ("Speaking", "Opening Notepad.")
    plan.assert_called_once_with("open notepad")


def test_failed_instant_action_is_the_last_request():
    session = Session()
    session.auto_mouse = session.instant = True
    session.last_request = "open chrome"
    with patch("intents.installed_apps", return_value=APPS), patch("intents.os.startfile", side_effect=OSError("missing")):
        assert session.decide("open notepad", "m")[1] == ("Speaking", "missing")
    assert session.last_request == "open notepad" and not session.silent


def test_new_tab_waits_for_requested_browser():
    with patch("intents.win32gui.GetForegroundWindow", side_effect=[1, 2]), \
         patch("intents._exe", side_effect=["msedge.exe", "chrome.exe"]), \
         patch("intents.time.sleep"), patch("intents._keys") as keys:
        assert intents._tab("new", 4, lambda: False, "chrome.exe") == "Opened a new tab."
    keys.assert_called_once_with("T")


def test_cancelled_tab_wait_does_not_open_a_new_tab():
    with patch("intents.win32gui.GetForegroundWindow", return_value=1), \
         patch("intents._exe", return_value="msedge.exe"), \
         patch("intents.os.startfile") as launch, patch("intents._keys") as keys:
        with pytest.raises(InterruptedError):
            intents._tab("new", 4, lambda: True, "chrome.exe")
    launch.assert_not_called()
    keys.assert_not_called()


def test_named_browser_failure_does_not_open_default_browser():
    steps = intents.plan("open chrome and open youtube", APPS)
    failures = []
    with patch("intents.os.startfile", side_effect=OSError("unavailable")) as launch:
        assert "requested browser" in intents.execute(steps, failures=failures)
    launch.assert_called_once()
    assert failures == steps


@pytest.mark.parametrize("fails", [False, True])
def test_typed_local_task_skips_screen_consent_and_reports_outcome(fails):
    from skyfall import Desktop
    desktop = Desktop.__new__(Desktop)
    desktop.task = MagicMock()
    desktop.task.get.return_value = "open notepad"
    desktop.companion = MagicMock(session=None)
    desktop.companion.auto_mouse.get.return_value = True
    desktop.companion.instant.get.return_value = True
    desktop.show = MagicMock()
    desktop.status = MagicMock()
    desktop.agreed = MagicMock(side_effect=AssertionError("no screen sharing needed"))
    desktop.selected_model = MagicMock(side_effect=AssertionError("no model needed"))
    with patch("intents.installed_apps", return_value=APPS), patch("intents.os.startfile") as launch:
        if fails:
            launch.side_effect = OSError("missing")
        desktop.run_typed()
    desktop.status.configure.assert_called_once_with(text="Local task failed" if fails else "Local task completed")


def test_typed_visual_task_still_requires_screen_consent():
    from skyfall import Desktop
    desktop = Desktop.__new__(Desktop)
    desktop.task = MagicMock()
    desktop.task.get.return_value = "create a spreadsheet"
    desktop.companion = MagicMock(session=None)
    desktop.companion.auto_mouse.get.return_value = True
    desktop.companion.instant.get.return_value = True
    desktop.selected_model = MagicMock(return_value="ollama:demo")
    desktop.agreed = MagicMock(return_value=False)
    with patch("intents.plan", return_value=None), patch("skyfall.sp.Popen") as launch:
        desktop.run_typed()
    assert desktop.agreed.call_args.args[0] == "typed|ollama:demo"
    launch.assert_not_called()


@pytest.mark.parametrize("phrase", [
    "points beneath", "One million", "do not close this window", "open the second result",
    "open chrome and fill in the form", "search salt", "go to settings", "open a house painting in paint",
    "close the popup", "click save", "open ma",
])
def test_anything_unclear_is_left_to_the_model(phrase):
    with patch("intents.find_window", return_value=None):
        assert intents.plan(phrase, APPS) is None


@pytest.mark.parametrize("phrase", [
    "points beneath", "One million", "You all got a little", "And that's it",
    "And local free material then off", "in this current screen on, off",
])
def test_stray_speech_never_becomes_a_task(phrase):
    session = Session()
    session.auto_mouse = session.instant = True
    with patch("intents.execute", side_effect=AssertionError("must not act")):
        assert session.command(phrase) is None


def test_instant_actions_can_be_switched_off():
    session = Session()
    session.auto_mouse = True
    with patch("intents.execute", side_effect=AssertionError("switched off")):
        assert session.command("open chrome") == ("Task", "open chrome")
    session.instant = True
    with patch("intents.installed_apps", return_value=APPS), \
         patch("intents.execute", return_value="Opening Google Chrome.") as run:
        assert session.command("open chrome") == ("Speaking", "Opening Google Chrome.")
    assert kinds(run.call_args.args[0]) == [("app", "google chrome")]


@pytest.mark.parametrize("phrase", ["delete the report", "send the message", "pay the bill",
                                    "shut down the computer", "click don't save", "empty the recycle bin"])
def test_risky_requests(phrase):
    assert intents.risky(phrase)


def test_ordinary_requests_are_not_risky():
    assert not any(map(intents.risky, ["open chrome", "click submit", "scroll down", "close this window"]))


@pytest.mark.parametrize("answer,ran", [(False, []), (True, ["delete the old report"])])
def test_risky_task_waits_for_approval(answer, ran):
    session = Session()
    session.auto_mouse = True
    done = []
    session.task_runner = lambda task: done.append(task) or (True, "Done")
    session.exchange = MagicMock(return_value="")
    session.reply.put(answer)
    with patch("voice_control.recognize"), patch("companion.subprocess.Popen"), \
         patch("voice_control.listen", side_effect=["delete the old report", "stop listening"]):
        session.run("nvidia:x")
    assert done == ran
    assert any(event[0] == "Review" for event in session.events.queue)


def test_close_leaves_the_save_question_to_the_user():
    with patch("intents.win32gui.IsWindow", return_value=True), \
         patch("intents.win32gui.IsWindowVisible", return_value=True), \
         patch("intents.win32gui.GetWindowText", return_value="Untitled - Paint"), \
         patch("intents.win32gui.PostMessage") as post, patch("intents.time.sleep"), \
         patch("intents.win32api.keybd_event", side_effect=AssertionError("no keys")):
        reply = intents.execute([("window", "close", 42)])
    assert "still open" in reply
    post.assert_called_once()


def test_desktop_in_front_means_there_is_no_window_to_close():
    with patch("intents.win32gui.GetForegroundWindow", return_value=5), \
         patch("intents._is_user_window", return_value=False), \
         patch("intents.win32process.GetWindowThreadProcessId", return_value=(1, -1)), \
         patch("intents.win32gui.GetClassName", return_value="Progman"), \
         patch("intents.win32gui.PostMessage", side_effect=AssertionError("must not close")):
        assert "no window" in intents.execute([("window", "close", None)])


def test_a_failed_step_stops_the_chain():
    with patch("intents.os.startfile", side_effect=OSError("missing")) as start:
        intents.execute([("app", "a", "a!id"), ("app", "b", "b!id")])
    assert start.call_count == 1


def test_focus_change_during_pointer_preview_stops_input():
    failures = []
    with patch("intents.win32gui.GetForegroundWindow", side_effect=[42, 43]), \
         patch("intents._place", return_value=(20, 30, "Zoom")), patch("intents._press") as press:
        reply = intents.execute([("keys", ("control", "="))], failures=failures, point=MagicMock())
    assert "changed" in reply and failures
    press.assert_not_called()


def test_talk_survives_a_failed_command():
    session = Session()
    session.exchange = MagicMock()
    with patch("voice_control.recognize"), patch("companion.subprocess.Popen"), \
         patch("voice_control.listen", side_effect=["first", "second", "stop listening"]), \
         patch.object(session, "decide", side_effect=[ValueError("Invalid range"), ("second", ("Speaking", "Ready"))]):
        session.run("ollama:demo")
    session.exchange.assert_not_called()
    assert ("Speaking", "Skyfall  ·  Ready") in session.events.queue
    assert ("Unsure", "Invalid range") in session.events.queue


def test_closing_a_tab_is_never_a_window_goal():
    assert resolve_window_goal("close this tab") is None


@pytest.mark.parametrize("phrase,keys", [
    ("zoom in", ("control", "=")), ("next tab", ("control", "tab")), ("press control c", ("control", "c")),
])
def test_freefall_shortcuts_skip_the_model(phrase, keys):
    assert intents.plan(phrase, APPS) == [("keys", keys)]


@pytest.mark.parametrize("phrase", ["press enter", "press delete", "press alt f4"])
def test_other_keys_keep_the_safety_gate(phrase):
    assert intents.plan(phrase, APPS) is None


@pytest.mark.parametrize("success", [True, False])
def test_instant_results_and_cancellation_are_silent(success):
    session = Session()
    session.auto_mouse = session.instant = True
    session.exchange = MagicMock(return_value="")

    def run(steps, cancel, failures, point=None):
        if not success:
            failures.append(steps[0])
        return "reply"

    with patch("voice_control.recognize"), patch("companion.subprocess.Popen"), \
         patch("intents.installed_apps", return_value=APPS), patch("intents.execute", side_effect=run), \
         patch("voice_control.listen", side_effect=["open notepad", "cancel", "stop listening"]):
        session.run("nvidia:x")
    session.exchange.assert_not_called()
    assert ("Speaking", "Skyfall  ·  reply") in session.events.queue
    assert ("Speaking", "Skyfall  ·  Cancelled.") in session.events.queue


def listen_to(pattern):
    """Run listen() over 40 ms frames: 1 is speech, 0 is silence."""
    import numpy as np
    import voice_control

    heard = []

    class Mic:
        def __init__(self, **_):
            self.frames = iter(pattern)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, size):
            return np.full((size, 1), 0.1 * next(self.frames), dtype="float32"), False

    def recognize(audio, preview=False):
        if preview:
            return ""
        heard.append(len(audio) // 640)
        return "text"

    with patch("sounddevice.InputStream", Mic), patch("voice_control.recognize", recognize):
        assert voice_control.listen(Session()) == "text"
    return heard


def test_transcription_starts_at_the_pause():
    assert listen_to([1] * 20 + [0] * 16) == [24]  # once, four quiet frames in


def test_speech_after_a_pause_is_not_lost():
    heard = listen_to([1] * 20 + [0] * 6 + [1] * 10 + [0] * 16)
    assert heard[-1] == 40  # the transcript used covers everything said
