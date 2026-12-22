"""Follow-ups, questions and honest reports. No network, microphone or desktop input."""
import json
from unittest.mock import MagicMock, patch

import pytest

from companion import Session
import understand


def hands_free(reply=None, memory=()):
    session = Session()
    session.auto_mouse = True
    session.memory = list(memory)
    session.route = MagicMock(return_value=json.dumps(reply) if isinstance(reply, dict) else reply)
    return session


def meant(kind, request="", say=""):
    return {"kind": kind, "request": request, "say": say}


LOG = [("click the Save button", "I clicked Save As")]


def test_clear_commands_need_no_interpretation():
    session = hands_free()
    assert session.decide("open the report in Excel", "m") == ("open the report in Excel", ("Task", "open the report in Excel"))
    session.route.assert_not_called()


def test_correction_is_resolved_from_the_conversation():
    session = hands_free(meant("run", "open the Save button menu"), LOG)
    assert session.decide("no, the other one", "m")[1] == ("Task", "open the Save button menu")
    sent = json.loads(session.route.call_args.args[1][1]["content"])
    assert sent["log"][0]["user"] == LOG[0][0] and "images" not in session.route.call_args.args[1][1]


def test_a_guess_from_stray_speech_waits_for_yes():
    session = hands_free(meant("run", "open the paint app settings"))
    _, (kind, said) = session.decide("local free material then off", "m")
    assert kind == "Speaking" and "Did you mean" in said
    assert session.decide("yes", "m")[1] == ("Task", "open the paint app settings")


@pytest.mark.parametrize("reply", [meant("ignore"), "not json", meant("run"), {"kind": "run"}])
def test_stray_speech_is_ignored(reply):
    assert hands_free(reply).decide("points beneath", "m")[1] == ("Ignore", "")


def test_model_failure_never_turns_stray_speech_into_action():
    session = hands_free()
    session.route.side_effect = RuntimeError("offline")
    assert session.decide("points beneath", "m")[1] == ("Ignore", "")


def test_question_then_answer_continues_the_task():
    session = hands_free(meant("ask", say="Which report?"), LOG)
    assert session.decide("open that report", "m")[1] == ("Speaking", "Which report?")
    kind, task = session.decide("the December one", "m")[1]
    assert kind == "Task" and "open that report" in task and "the December one" in task


def test_cancel_drops_the_question():
    session = hands_free()
    session.awaiting = ("open the report", "Which one?", float("inf"))
    assert session.decide("never mind", "m")[1] == ("Speaking", "Cancelled.")
    assert session.awaiting is None


def test_unrelated_command_supersedes_clarification():
    session = hands_free()
    session.awaiting = ("open the report", "Which one?", float("inf"))
    assert session.decide("open calculator", "m")[1] == ("Task", "open calculator")
    assert session.awaiting is None


def test_new_conversation_turn_invalidates_old_guess():
    session = hands_free(meant("reply", say="Ready"), LOG)
    session.pending = ("close the window", float("inf"))
    session.decide("did that work?", "m")
    assert "No task" in session.decide("yes", "m")[1][1]


def test_wake_word_required_for_new_action_during_question():
    session = hands_free()
    session.wake = True
    session.awaiting = ("open the report", "Which one?", float("inf"))
    session.exchange = MagicMock()
    session.task_runner = MagicMock(return_value=(True, "Ready"))
    with patch("voice_control.recognize"), patch("companion.subprocess.Popen") as bridge, \
         patch("voice_control.listen", side_effect=["close the window", "Skyfall open calculator", "stop listening"]):
        session.run("ollama:demo")
    bridge.assert_not_called()
    session.exchange.assert_not_called()
    session.task_runner.assert_called_once_with("open calculator")


def test_again_repeats_the_last_request():
    session = hands_free()
    assert "nothing to repeat" in session.decide("try again", "m")[1][1]
    session.last_request = "open the report in Excel"
    assert session.decide("do it again", "m")[1] == ("Task", "open the report in Excel")


def test_resolved_risky_request_still_asks():
    session = hands_free(meant("run", "delete the old report"), LOG)
    ran = []
    session.task_runner = lambda task: ran.append(task) or (True, "x")
    session.exchange = MagicMock(return_value="")
    session.reply.put(False)
    with patch("voice_control.recognize"), patch("companion.subprocess.Popen"), \
         patch("voice_control.listen", side_effect=["no, the other one", "stop listening"]):
        session.run("nvidia:x")
    assert ran == [] and "Nothing was done" in session.memory[-1][1]
    session.exchange.assert_not_called()


def test_text_to_type_is_never_reinterpreted():
    assert not understand.refers_back("type that is fine with me")


def test_reports_say_what_happened():
    def report(status, **kw):
        return understand.report(status, "open chrome", window="Paint", name_at=lambda x, y: "Google Chrome", **kw)

    assert report("done", summary="Chrome is open on YouTube") == (True, "Chrome is open on YouTube")
    assert report("done", summary="verified complete by step_done (p=0.99)") == (True, "Done: open chrome")
    assert report("asked", said=["Which profile?"]) == (False, "Which profile?")
    ok, text = report("stuck", tried=["click 936 984", "click 936 984"])
    assert not ok and text.startswith("I clicked Google Chrome, but nothing changed. Paint is in front.")
    ok, text = report("unverified", tried=["press win"])
    assert not ok and "can't confirm" in text


def make_runner(monkeypatch, outcomes):
    from live_runner import WarmLiveRunner
    runner = WarmLiveRunner("fake:demo")
    notes = []

    async def attempt(task, cancel, status, note=""):
        notes.append(note)
        return outcomes[len(notes) - 1]

    monkeypatch.setattr(runner, "_attempt", attempt)
    return runner, notes


def test_stuck_task_tries_one_other_way(monkeypatch):
    runner, notes = make_runner(monkeypatch, [("stuck", False, "stuck", ["click 1 1"]), ("done", True, "Opened", [])])
    assert runner.run_task("open chrome") == (True, "Opened")
    assert notes[0] == "" and "click 1 1" in notes[1]
    runner.close()


@pytest.mark.parametrize("task,status", [("send the email", "stuck"), ("open chrome", "timeout")])
def test_no_blind_retry(monkeypatch, task, status):
    runner, notes = make_runner(monkeypatch, [(status, False, "no", [])] * 2)
    assert runner.run_task(task) == (False, "no")
    assert len(notes) == 1
    runner.close()


def test_a_question_from_the_task_is_flagged(monkeypatch):
    runner, _ = make_runner(monkeypatch, [("asked", False, "Which one?", [])])
    assert runner.run_task("open the file") == (False, "Which one?") and runner.asked
    runner.close()


def test_task_startup_failure_leaves_runner_available(monkeypatch):
    from live_runner import WarmLiveRunner
    runner = WarmLiveRunner("fake:demo")
    attempts = []

    async def attempt(task, cancel, status, note=""):
        attempts.append(task)
        if len(attempts) == 1:
            raise OSError("capture unavailable")
        return "done", True, "Opened", []

    monkeypatch.setattr(runner, "_attempt", attempt)
    try:
        assert runner.run_task("open chrome") == (False, "Task error: capture unavailable")
        assert runner.run_task("open notepad") == (True, "Opened")
    finally:
        runner.close()


def test_already_cancelled_task_never_starts(monkeypatch):
    import threading
    runner, notes = make_runner(monkeypatch, [])
    cancel = threading.Event()
    cancel.set()
    try:
        assert runner.run_task("open chrome", cancel) == (False, "Task cancelled.")
        assert not notes
    finally:
        runner.close()


@pytest.mark.parametrize("failures,ok", [(1, True), (2, False)])
def test_unreadable_check_is_asked_once_more(failures, ok):
    import asyncio
    from live_runner import PatientDecider

    class Inner:
        name, calls = "x", 0

        async def decide(self, questions, **_):
            self.calls += 1
            if self.calls <= failures:
                raise ValueError("unreadable")
            return ["answer"]

    if ok:
        assert asyncio.run(PatientDecider(Inner()).decide([])) == ["answer"]
    else:
        with pytest.raises(ValueError):
            asyncio.run(PatientDecider(Inner()).decide([]))


@pytest.mark.parametrize("phrase", ["Please minimize this window.", "hide this window"])
def test_this_window_means_the_users_window_while_talking(phrase):
    session = hands_free()
    session.instant = session.talking = True
    with patch("intents.installed_apps", return_value={}), patch("intents.execute", return_value="Minimized Paint.") as run:
        assert session.decide(phrase, "m")[1] == ("Speaking", "Minimized Paint.")
    assert run.call_args.args[0] == [("window", "minimize", None)]


def test_listening_does_not_wipe_a_reply():
    from types import SimpleNamespace
    from companion import Companion
    companion = Companion.__new__(Companion)
    companion.app, companion.state, companion.transcript = MagicMock(), MagicMock(), []
    companion.session = session = SimpleNamespace(events=__import__("queue").Queue(), warm_runner=None)
    for event in [("Speaking", "Skyfall  ·  Minimized Paint."), ("Listening", "")]:
        session.events.put(event)
    companion.poll(session)
    assert [call.args for call in companion.app.cursor.show.call_args_list] == [("Speaking", "Minimized Paint.")]
