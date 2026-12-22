"""Talk asks once per destination, then starts straight away."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from companion import Companion


def make(tmp_path, model="nvidia:x", hands_free=True):
    companion = Companion.__new__(Companion)
    companion.app = SimpleNamespace(consent_file=tmp_path / "talk_ok.txt", root=MagicMock(),
                                    selected_model=lambda: model)
    companion.auto_mouse = SimpleNamespace(get=lambda: hands_free)
    companion.begin = MagicMock()
    return companion


def talk(companion, answer=True):
    with patch("companion.messagebox.askokcancel", return_value=answer) as ask:
        companion.talk()
    return ask.call_count, companion.begin.call_count


def test_asks_only_the_first_time(tmp_path):
    assert talk(make(tmp_path)) == (1, 1)
    assert talk(make(tmp_path)) == (0, 1)


def test_cancel_is_not_remembered(tmp_path):
    assert talk(make(tmp_path), answer=False) == (1, 0)
    assert talk(make(tmp_path)) == (1, 1)


def test_a_new_destination_or_mouse_setting_asks_again(tmp_path):
    talk(make(tmp_path))
    assert talk(make(tmp_path, model="openrouter:x")) == (1, 1)
    assert talk(make(tmp_path, hands_free=False)) == (1, 1)
    assert talk(make(tmp_path)) == (0, 1)
