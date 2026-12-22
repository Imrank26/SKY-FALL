"""Words and drawing for Skyfall's own pointer."""
import pytest

import sky_cursor as sc


@pytest.mark.parametrize("state,text,expected", [
    ("click 936 984", "click 936 984", "Clicking Google Chrome"),
    ("press win", "press win", "Pressing win"),
    ('type "secret"', 'type "secret"', "Typing"),
    ("Hearing", "Hearing  ·  open chrome…", "open chrome…"),
    ("Listening", "", "Listening"),
    ("Checking", "early step_done p=0.9", "Checking it worked…"),
])
def test_plain_words(state, text, expected):
    assert sc.phrase(state, text, lambda x, y: "Google Chrome") == expected


def test_unknown_target_shows_no_coordinates():
    assert sc.phrase("click 1 2", "click 1 2") == "Clicking…"


@pytest.mark.parametrize("style", sc.STYLES[:-1])
@pytest.mark.parametrize("left", [False, True])
@pytest.mark.parametrize("up", [False, True])
def test_long_text_stays_inside_the_frame(style, left, up):
    image = sc.render(style, "#83ebcf", "word " * 60, "Thinking", left=left, up=up)
    box = image.getbbox()
    assert box[0] > 0 and box[1] > 0 and box[2] < image.width and box[3] < image.height
