"""A spoken yes confirms, and YouTube channels can be found by name."""
from unittest.mock import MagicMock, patch

import httpx
import pytest

from companion import Session
import desktop_tasks
import intents
import page_tools


@pytest.mark.parametrize("word", ["Yes.", "yes", "Yeah, do it.", "Okay, yes.", "Go ahead", "Sure", "yes please"])
def test_spoken_yes_runs_the_waiting_request(word):
    session = Session()
    session.auto_mouse = True
    session.route = MagicMock(side_effect=AssertionError("must not ask the model about a yes"))
    session.pending = ("search discovery tales channel", float("inf"))
    assert session.decide(word, "m")[1] == ("Task", "search discovery tales channel")


@pytest.mark.parametrize("word", ["open chrome", "okay open chrome", "yesterday", "no"])
def test_other_words_are_not_a_yes(word):
    assert not desktop_tasks.confirms(word)


def plan(phrase):
    with patch("intents._youtube_title", return_value=None), patch("intents._front_browser", return_value=None):
        return intents.plan(phrase, {})


@pytest.mark.parametrize("phrase", [
    "search channel name discover tales on yt", "search for channel discover tales",
    "search discover tales channel on youtube", "open youtube and search channel name discover tales",
    "search discover tales as a YouTube channel",
])
def test_channel_search(phrase):
    assert plan(phrase) == [("channel", "discover tales", False)]


def test_open_goes_to_the_channel():
    assert plan("open the Discover Tales channel on you tube") == [("channel", "Discover Tales", True)]


def test_search_box_words_are_not_searched():
    assert plan("search in the YouTube search box") == [("noquery",)]


def test_channel_page_is_found():
    page = '{"channelRenderer":{"channelId":"UCabcdefghijklmnopqrstuv","title":{"simpleText":"Discover Tales"}}}'
    reply = httpx.Response(200, text=page, request=httpx.Request("GET", "https://www.youtube.com"))
    with patch("page_tools.httpx.get", return_value=reply):
        assert page_tools.channel("discover tales", True) == (
            "https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv", "Discover Tales")
    assert "search_query=discover+tales" in page_tools.channel("discover tales", False)[0]
