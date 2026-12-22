"""Scrolling, finding things further down a page, and playing a song or video on YouTube."""
import json
import re
import subprocess
import time

import httpx
import win32api
import win32gui

NOTCH = 120


def scroll(hwnd, notches, stopped=lambda: False):
    """Wheel over the middle of the window. Positive scrolls down."""
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    x, y = win32api.GetCursorPos()
    if win32gui.GetAncestor(win32gui.WindowFromPoint((x, y)), 2) != hwnd:
        win32api.SetCursorPos(((left + right) // 2, (top + bottom) // 2))
    for _ in range(abs(notches)):
        if stopped() or win32gui.GetForegroundWindow() != hwnd:
            return False
        win32api.mouse_event(0x0800, 0, 0, -NOTCH if notches > 0 else NOTCH)
        time.sleep(.03)
    return True


def locate(hwnd, words):
    """{name, x, y} of the best match on the page, brought into view if it was further down. Or None."""
    from companion import BRIDGE
    try:
        run = subprocess.run([str(BRIDGE), "find", str(hwnd)], input=json.dumps(words) + "\n", text=True,
                             encoding="utf8", capture_output=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
        return json.loads(run.stdout) if run.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def seek(hwnd, words, stopped=lambda: False, tries=7):
    """Look for the words, scrolling down for more of the page until they turn up."""
    for attempt in range(tries):
        if stopped() or win32gui.GetForegroundWindow() != hwnd:
            return None
        if hit := locate(hwnd, words):
            return hit
        if attempt < tries - 1:
            if not scroll(hwnd, 6, stopped):
                return None
            time.sleep(.5)  # let the page load more
    return None


def channel(name, direct):
    """(address, title). The channel's page when asked to open it, otherwise the channel search results."""
    results = str(httpx.URL("https://www.youtube.com/results", params={"search_query": name, "sp": "EgIQAg=="}))
    if not direct:
        return results, name
    try:
        page = httpx.get(results, timeout=8, follow_redirects=True,
                         headers={"Accept-Language": "en", "User-Agent": "Mozilla/5.0"})
        page.raise_for_status()
    except httpx.HTTPError:
        return results, name
    hit = re.search(r'"channelRenderer":\{"channelId":"(UC[\w-]{22})","title":\{"simpleText":("(?:[^"\\]|\\.)*")', page.text)
    if not hit:
        return results, name
    title = json.loads(hit[2])
    plain = lambda s: re.sub(r"\W+", "", s.casefold())
    if plain(name) not in plain(title):
        return results, name  # a different channel came first: let the user pick
    return "https://www.youtube.com/channel/" + hit[1], title


def first_video(query):
    """(address, title) of YouTube's first result, or None."""
    try:
        page = httpx.get("https://www.youtube.com/results", params={"search_query": query}, timeout=8,
                         follow_redirects=True, headers={"Accept-Language": "en", "User-Agent": "Mozilla/5.0"})
        page.raise_for_status()
    except httpx.HTTPError:
        return None
    hit = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".{0,4000}?"title":\{"runs":\[\{"text":("(?:[^"\\]|\\.)*")', page.text)
    if not hit:
        return None
    try:
        title = json.loads(hit[2])
    except ValueError:
        title = query
    return "https://www.youtube.com/watch?v=" + hit[1], title
