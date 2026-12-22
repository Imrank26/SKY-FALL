"""Scrolling, seeking and playing. No real input, browser or network."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

import intents
import page_tools


def plan(phrase, title=None):
    with patch("intents._youtube_title", return_value=title), patch("intents._front_browser", return_value=None):
        return intents.plan(phrase, {"notepad": ("Notepad", "n"), "spotify": ("Spotify", "s")})


@pytest.mark.parametrize("phrase,notches", [
    ("scroll down", 5), ("scroll up", -5), ("scroll", 5), ("scroll the tab", 5), ("scroll this tab down", 5),
    ("scroll up a little", -2), ("scroll down a lot", 12), ("keep scrolling", 5),
    ("scroll to the top", -60), ("scroll to the bottom", 60),
])
def test_scrolling(phrase, notches):
    assert plan(phrase) == [("scroll", notches)]


@pytest.mark.parametrize("phrase", ["scroll until you see comments", "scroll down until you find the comments",
                                    "find comments on this page", "scroll down to find comments"])
def test_seeking(phrase):
    assert plan(phrase) == [("seek", "comments")]


@pytest.mark.parametrize("phrase,query", [
    ("I want you to play Justin Bieber song.", "Justin Bieber song"),
    ("play a song by Justin Bieber on youtube", "Justin Bieber song"),
    ("Can you search youtube.com and start playing Justin Bieber song?", "Justin Bieber song"),
    ("open youtube and play baby by justin bieber", "baby by justin bieber"),
    ("search justin bieber song and play it", "justin bieber song"),
    ("open youtube and search for justin bieber and play a song", "justin bieber"),
])
def test_playing(phrase, query):
    assert plan(phrase) == [("play", query)]


def test_youtube_in_front():
    assert plan("play the first one", "Justin Bieber song") == [("play", "Justin Bieber song")]
    assert plan("pause the video", "Baby") == [("playpause", None)]
    assert plan("I want you to search a song saying by Justin Bieber.", "")[0][:2] == (
        "here", "https://www.youtube.com/results?search_query=Justin+Bieber+song")


@pytest.mark.parametrize("phrase", ["play the first one", "pause", "find my keys", "play it again"])
def test_unclear_without_youtube(phrase):
    assert plan(phrase) is None


def test_play_prefers_an_installed_app():
    assert plan("play spotify") == [("app", "spotify", "s")]


def test_first_video_is_read_from_results():
    page = '{"videoRenderer":{"videoId":"abcdefghijk","x":1,"title":{"runs":[{"text":"Baby \\"live\\""}]}}}'
    reply = httpx.Response(200, text=page, request=httpx.Request("GET", "https://www.youtube.com"))
    with patch("page_tools.httpx.get", return_value=reply):
        assert page_tools.first_video("baby") == ("https://www.youtube.com/watch?v=abcdefghijk", 'Baby "live"')
    with patch("page_tools.httpx.get", side_effect=httpx.ConnectError("offline")):
        assert page_tools.first_video("baby") is None


def test_play_falls_back_to_results():
    with patch("page_tools.first_video", return_value=None), patch("intents._youtube_title", return_value=None), \
         patch("intents.os.startfile") as start:
        reply = intents.execute([("play", "baby")])
    assert "opened the results" in reply and "search_query=baby" in start.call_args.args[0]


def test_seek_scrolls_until_it_appears():
    hit = {"name": "Comments", "x": 1, "y": 2}
    with patch("page_tools.win32gui.GetForegroundWindow", return_value=5), patch("page_tools.time.sleep"), \
         patch("page_tools.locate", side_effect=[None, None, hit]), patch("page_tools.scroll", return_value=True) as wheel:
        assert page_tools.seek(5, "comments") == hit
    assert wheel.call_count == 2


def test_seek_stops_when_the_window_changes():
    with patch("page_tools.win32gui.GetForegroundWindow", return_value=9), \
         patch("page_tools.scroll", side_effect=AssertionError("scrolled the wrong window")):
        assert page_tools.seek(5, "comments") is None


def test_click_on_something_below_the_fold():
    import voice_control as vc
    from companion import Session
    session = Session()
    session.auto_mouse = True
    region = {"left": 0, "top": 0, "width": 1000, "height": 1000}
    with patch.multiple("voice_control.win32gui", GetForegroundWindow=lambda: 7, WindowFromPoint=lambda p: 7,
                        GetAncestor=lambda h, f: 7), \
         patch("voice_control.external", return_value=True), patch("voice_control.controls", return_value=[]), \
         patch("voice_control.win32api.GetCursorPos", return_value=(5, 5)), patch("voice_control.glide", return_value=True) as glide, \
         patch("voice_control.win32api.mouse_event"), \
         patch("page_tools.seek", return_value={"name": "Baby (Official)", "x": 300, "y": 400}) as seek:
        reply = vc.respond(session, "m", [], "click on baby official",
                           lambda *a: '{"action":"answer","x":0,"y":0,"text":"It is not on the screen"}', lambda: (region, "img"))
    assert reply == "Clicked." and seek.call_args.args[:2] == (7, "baby official")
    assert glide.call_args_list[0].args[1] == (300, 400)
