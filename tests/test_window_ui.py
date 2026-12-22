"""The Do it button: one click, with consent once and a question before risky work."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import skyfall


def app(tmp_path, task, hands_free=True):
    a = skyfall.Desktop.__new__(skyfall.Desktop)
    a.consent_file, a.job = tmp_path / "ok.txt", None
    a.task = SimpleNamespace(get=lambda *_: task)
    a.model = SimpleNamespace(get=lambda: "nvidia:x")
    a.companion = SimpleNamespace(auto_mouse=SimpleNamespace(get=lambda: hands_free))
    a.start, a.show = MagicMock(), MagicMock()
    return a


def run(a, ok=True, yes=True):
    with patch("skyfall.messagebox.askokcancel", return_value=ok) as consent, \
         patch("skyfall.messagebox.askyesno", return_value=yes) as risky:
        a.run_typed()
    return consent.call_count, risky.call_count


def test_runs_without_console_and_asks_only_once(tmp_path):
    a = app(tmp_path, "open the report")
    assert run(a) == (1, 0)
    a.start.assert_called_once_with("Live", auto_live=True)
    assert run(app(tmp_path, "open the report")) == (0, 0)


@pytest.mark.parametrize("ok,yes,task", [(False, True, "open x"), (True, False, "delete the report"), (True, True, "")])
def test_nothing_runs_without_an_ok(tmp_path, ok, yes, task):
    a = app(tmp_path, task)
    run(a, ok, yes)
    a.start.assert_not_called()


def test_mouse_off_keeps_the_console(tmp_path):
    a = app(tmp_path, "open x", hands_free=False)
    assert run(a) == (0, 0)
    a.start.assert_called_once_with("Live")
