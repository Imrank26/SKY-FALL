"""Everyday requests handled directly by Windows. No model, no guessed coordinates.

plan() returns steps only when every clause of a request is understood.
Anything else returns None and goes to the vision model as before.
"""
import ctypes
import difflib
import json
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import quote_plus

import win32api
import win32con
import win32gui
import win32process

import desktop_tasks
import page_tools
from freefall import instant

SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com",
    "gmail": "https://mail.google.com", "google drive": "https://drive.google.com",
    "google maps": "https://maps.google.com", "github": "https://github.com",
    "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    "whatsapp": "https://web.whatsapp.com", "linkedin": "https://www.linkedin.com",
    "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "wikipedia": "https://www.wikipedia.org", "amazon": "https://www.amazon.in",
}
SEARCH = {"google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query="}
BROWSERS = {"google chrome": "chrome.exe", "microsoft edge": "msedge.exe",
            "firefox": "firefox.exe", "brave": "brave.exe"}
ALIASES = {"chrome": "google chrome", "google": "google chrome", "edge": "microsoft edge",
           "vs code": "visual studio code", "vscode": "visual studio code",
           "cmd": "command prompt", "explorer": "file explorer"}
# Files that only display or play. Anything that can run code is never opened by voice.
SAFE_FILES = set(".txt .md .pdf .docx .xlsx .pptx .csv .png .jpg .jpeg .gif .webp .mp4 .mov .mkv .mp3 .wav .lnk .url".split())
DOMAIN = re.compile(r"(?:[a-z0-9-]+\.)+(?:com|org|net|in|io|ai|edu|gov|co|dev|app)")

# Shortcuts from Freefall's instant grammar that only move around or edit reversibly.
# Enter, delete and window chords still go through the model and its safety gate.
SAFE_KEYS = {("control", key) for key in ("t", "r", "z", "f", "c", "v", "a", "s", "tab", "=", "-")} | {
    ("control", "shift", "tab"), ("alt", "left"), ("alt", "right"), ("escape",)}

_FILLER = re.compile(r"^(?:(?:and|so|then|also|from you(?:,? this)?|we can|can you|could you|please|just|now)\b[\s,]*)+", re.I)
_NEGATION = re.compile(r"\b(?:don'?t|do not|not|never|without|instead)\b", re.I)
_VERB = r"(?:open|launch|start|close|minimi[sz]e|maximi[sz]e|restore|search|type|go to|new tab|play|scroll)"
_SPLIT = re.compile(r"\s*(?:,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+then\s+|\s+and\s+|\s+then\s+)"
                    r"(?=(?:please |just )?" + _VERB + r"\b)", re.I)

_ACTION_VERBS = re.compile(
    r"^(?:(?:please|just|now|also|and|then|again|kindly|can you|could you|would you)\b[\s,]*)*"
    r"(?:open|launch|start|draw|create|make|edit|resize|switch|select|press|save|close|copy|paste|rename|"
    r"check|find|show|play|pause|refresh|reload|turn|focus|restore|minimi[sz]e|maximi[sz]e|search|navigate|"
    r"go|trim|mute|unmute|paint|zoom|sign|log|type|write|enter|click|double|right|middle|left|move|scroll|"
    r"drag|hit|tap|new|add|delete|remove|send|reply|download|upload|install|uninstall|run|stop|watch|visit|"
    r"put|bring|hide|set|increase|decrease|raise|lower|fill|attach|print|share|undo|redo|cut|"
    r"shut|restart|buy|pay|order|post|submit|empty|format|erase|message|email|call|book)\b", re.I)

_RISKY = re.compile(
    r"\b(?:delete|erase|wipe|format|uninstall|discard|don'?t save|shut ?down|restart|reboot|"
    r"log ?out|sign out|send|pay|buy|purchase|place (?:an |the )?order|transfer|publish|"
    r"empty (?:the )?(?:recycle bin|trash))\b", re.I)


def actionable(text):
    """True only for speech that opens with a command. Stray talk must never drive the PC."""
    return bool(_ACTION_VERBS.match(text.strip()))


def risky(text):
    """Requests that can lose data, spend money or send something get a confirmation."""
    return bool(_RISKY.search(text or ""))


def _norm(name):
    return " ".join(re.sub(r"[^a-z0-9+]+", " ", name.lower()).split())


_apps = None
_apps_lock = threading.Lock()


def installed_apps():
    """Every Start menu entry, Store apps included, as {name: (display, app id)}."""
    global _apps
    if _apps is not None:
        return _apps
    # Talk can prewarm the catalog while the first request is being planned.
    with _apps_lock:
        if _apps is not None:
            return _apps
        import pythoncom
        from win32com.client import dynamic
        pythoncom.CoInitialize()
        items = item = None
        try:
            items = dynamic.Dispatch("Shell.Application").NameSpace("shell:AppsFolder").Items()
            found = {}
            for i in range(items.Count):
                item = items.Item(i)
                if "uninstall" not in item.Name.lower():
                    found[_norm(item.Name)] = (item.Name, item.Path)
            _apps = found
        except (pythoncom.com_error, AttributeError):
            return {}
        finally:
            items = item = None  # release COM objects before uninitializing
            pythoncom.CoUninitialize()
        return _apps


def closest(name, names):
    """The one name that sounds like this, or None: 'anti-gravity ID' finds 'antigravity ide'."""
    query = _norm(name).replace(" ", "")
    flat = {key: _norm(key).replace(" ", "") for key in names}
    exact = [key for key, value in flat.items() if value == query]
    if len(exact) == 1:
        return exact[0]
    if len(query) < 5:
        return None
    scored = sorted(((difflib.SequenceMatcher(None, query, value).ratio(), key) for key, value in flat.items()),
                    reverse=True)
    if scored and scored[0][0] >= .82 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= .03):
        return scored[0][1]
    return None


def chrome_profiles():
    """{profile name: folder} from Chrome's own list."""
    try:
        path = Path(os.environ["LOCALAPPDATA"]) / "Google/Chrome/User Data/Local State"
        cache = json.loads(path.read_text(encoding="utf-8"))["profile"]["info_cache"]
        return {str(info.get("name") or folder): folder for folder, info in cache.items()}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}


def find_app(name, apps):
    query = _norm(name)
    query = ALIASES.get(query, query)
    if query in apps:
        return query
    if len(query) < 3:
        return None
    words = set(query.split())
    hits = [key for key in apps if words <= set(key.split())]
    return hits[0] if len(hits) == 1 else closest(query, apps)


def _exe(hwnd):
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            return Path(win32process.GetModuleFileNameEx(handle, 0)).name.lower()
        finally:
            win32api.CloseHandle(handle)
    except Exception:
        return ""


def _is_user_window(hwnd):
    """A real application window: never the desktop, the taskbar, Skyfall or a hidden ghost."""
    if not hwnd or not win32gui.IsWindowVisible(hwnd) or not win32gui.GetWindowText(hwnd).strip():
        return False
    if win32process.GetWindowThreadProcessId(hwnd)[1] == os.getpid():
        return False
    if win32gui.GetClassName(hwnd) in ("Progman", "WorkerW", "Shell_TrayWnd"):
        return False
    if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
        return False
    cloaked = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return not cloaked.value


def _user_windows():
    result = []

    def collect(hwnd, _):
        if _is_user_window(hwnd):
            result.append(hwnd)

    win32gui.EnumWindows(collect, None)
    return result


def current_window():
    front = win32gui.GetForegroundWindow()
    if _is_user_window(front):
        return front
    # Look behind Skyfall itself, or when focus is nowhere or on the taskbar. With the
    # desktop in front there is no "this window".
    if (not front or win32process.GetWindowThreadProcessId(front)[1] == os.getpid()
            or win32gui.GetClassName(front) == "Shell_TrayWnd"):
        return next((h for h in _user_windows() if not win32gui.IsIconic(h)), None)
    return None


def find_window(name):
    """Match an application by program name or title suffix, never by any word in a title."""
    query = _norm(name)
    query = ALIASES.get(query, query)
    for hwnd in _user_windows():
        title = win32gui.GetWindowText(hwnd)
        app = _norm(re.split(r" [-—–] ", title)[-1])
        stem = _exe(hwnd).removesuffix(".exe")
        if query in (app, _norm(title), stem) or ALIASES.get(stem) == query:
            return hwnd
    return None


def _find_titled(name):
    """Looser match for harmless actions: the one visible window whose title contains the words."""
    query = _norm(name).replace(" ", "")
    if len(query) < 4:
        return None
    hits = [h for h in _user_windows() if not win32gui.IsIconic(h)
            and query in _norm(win32gui.GetWindowText(h)).replace(" ", "")]
    return hits[0] if len(hits) == 1 else None


def _browser_windows(exe=None):
    return [h for h in _user_windows() if (_exe(h) == exe if exe else _exe(h) in BROWSERS.values())]


def _window_step(clause):
    every = re.fullmatch(r"close (?:all|every)(?: (?:of )?(?:the|my))?(?: open)? tabs?"
                         r"(?: (?:from|in|on|of) (?:the |my )?(?:(chrome|google chrome|edge|microsoft edge|firefox|brave)|browser))?",
                         clause, re.I)
    if every:
        if every[1]:
            name = every[1].lower()
            return "alltabs", tuple(_browser_windows(BROWSERS[ALIASES.get(name, name)]))
        return "alltabs", tuple(_browser_windows()[:1])  # the browser window nearest the front
    off = re.fullmatch(r"turn (?:(?:this|the) )?(?:window|it) off|turn off (?:(?:this|the) )?window", clause, re.I)
    match = re.fullmatch(r"(close|minimi[sz]ed?|hide|maximi[sz]e|restore) (.+)", clause, re.I)
    if off:
        return "window", "close", None
    if not match:
        return None
    action = re.sub(r"^(minimi[sz]e)d$", r"\1", match[1].lower()).replace("minimise", "minimize").replace("maximise", "maximize").replace("hide", "minimize")
    target = re.sub(r"^(?:(?:this|the|that|my|current|active|front)\b ?)+", "", match[2].lower())
    target = re.sub(r" ?\b(?:window|app|application)$", "", target).strip()
    if target == "tab":
        # Windows can't minimize one tab, so the browser window holding it is meant.
        return ("tab", "close") if action == "close" else ("window", action, None)
    if target in ("", "it", "one"):
        return "window", action, None
    hwnd = find_window(target)
    if not hwnd and action != "close":
        # Settle these here: a model hunting for the button can hit the wrong window.
        hwnd = _find_titled(target)
        if not hwnd and re.match(r"(?:this|current|active)\b", match[2], re.I):
            return "window", action, None
        if not hwnd and len(target.split()) <= 3:
            return "missing", action, target
    return ("window", action, hwnd) if hwnd else None


def _desktop_item(name):
    from win32com.shell import shell
    hits = {}
    for ident in (16, 25):  # this user's desktop, then the shared one
        try:
            folder = Path(shell.SHGetFolderPath(0, ident, 0, 0))
            for item in folder.iterdir():
                if not item.name.lower().startswith(".env") and (item.is_dir() or item.suffix.lower() in SAFE_FILES):
                    hits.setdefault(item.stem, item)
        except OSError:
            continue
    key = closest(name, hits)
    return hits[key] if key else None


def _open_step(clause, apps):
    match = re.fullmatch(r"(open|launch|start|go to|visit)(?: up)? (?:(?:a|an|the|my) )?(.+?)", clause, re.I)
    if not match:
        return None
    verb, name = match[1].lower(), match[2].strip(' "')
    person = re.fullmatch(r"(?:google )?chrome (?:profile )?(?:named?|called|profile|for)(?: as)? (.+)", name, re.I)
    if person:
        people = chrome_profiles()
        key = closest(person[1], people)
        return ("profile", people[key], key) if key else ("noprofile", person[1], ", ".join(list(people)[:6]))
    on_desktop = re.fullmatch(r"(.+?) (?:from|on|in) (?:my |the )?desktop", name, re.I)
    if on_desktop:
        item = _desktop_item(on_desktop[1])
        if item:
            return "path", item, item.stem
        apps = installed_apps() if apps is None else apps
        key = find_app(on_desktop[1], apps)
        return ("app", key, apps[key][1]) if key else None
    site = re.sub(r" (?:website|site|page)$", "", name.lower())
    navigating = verb in ("go to", "visit")
    if not navigating:
        apps = installed_apps() if apps is None else apps
        app = re.sub(r" (?:app|application)$", "", name)
        key = find_app(app, apps)
        if key:
            return "app", key, apps[key][1]
        try:
            local = desktop_tasks.parse("open " + name)
        except ValueError:
            return None
        if local and local[0] == "folder":
            return "folder", local[1]
        if local and local[0] == "app":
            return "exe", local[1]
    if site in SITES:
        return "url", SITES[site], site
    if DOMAIN.fullmatch(site):
        return "url", "https://" + site, site
    return None


def _youtube_title():
    """What the YouTube tab in front shows, '' on its home page, None when YouTube isn't in front."""
    if not _front_browser():
        return None
    title = win32gui.GetWindowText(win32gui.GetForegroundWindow())
    match = re.match(r"(?:\(\d+\) )?(?:(.*) - )?YouTube(?: - |$)", title)
    return (match[1] or "") if match else None


def _song(words):
    """'a song saying by Justin Bieber' -> 'Justin Bieber song'."""
    words = words.strip(' ",')
    match = re.fullmatch(r"(?:a |an |the |any |some )?(song|video|music)s? (?:(?:saying|called|named|by|of|from) )+(.+)", words, re.I)
    return f"{match[2]} {match[1].lower()}" if match else re.sub(r"^(?:a|an|the|some|any) ", "", words, flags=re.I)


_ANY = r"(?:(?:the |a |any |some )?(?:first |top )?(?:song|video|one|result|music)|first one)"


def _media_step(clause, apps):
    if re.fullmatch(r"(?:play|pause|resume|stop|unpause)(?: (?:it|this|that|(?:the|this) (?:song|video|music)))?", clause, re.I):
        return ("playpause", None) if _youtube_title() is not None else None
    match = re.fullmatch(r"play (?:me )?(.+?)(?: (?:on|from|in) (?:youtube|this tab))?", clause, re.I)
    if not match:
        return None
    wanted = match[1]
    if re.fullmatch(_ANY, wanted, re.I):
        title = _youtube_title()
        return ("play", title) if title else None
    if re.search(r"\b(?:it|that|this|next|previous)\b", wanted, re.I):
        return None
    apps = installed_apps() if apps is None else apps
    key = find_app(wanted, apps)
    return ("app", key, apps[key][1]) if key else ("play", _song(wanted))


def _scroll_step(clause):
    seek = (re.fullmatch(r"(?:keep )?scroll(?:ing)?(?: down| up)?(?: (?:this|the) (?:tab|page))? (?:until|till) (?:you |i |we )?(?:can )?"
                         r"(?:see|find|reach|get to) (.+)", clause, re.I)
            or re.fullmatch(r"(?:scroll(?: down)? (?:and|to) (?:find|look for)|find) (.+?)(?: (?:on|in) (?:this|the) (?:page|tab))?", clause, re.I)
            if re.search(r"\bscroll|\b(?:this|the) (?:page|tab)$", clause, re.I) else None)
    if seek:
        return "seek", re.sub(r"^(?:the|a|an) ", "", seek[1].strip(' "'), flags=re.I)
    match = re.fullmatch(r"(?:keep )?scroll(?:ing)?(?: (?:(?:this|the|my) )?(?:tab|page|window|screen))?(?: (up|down))?"
                         r"(?: (?:(?:this|the|my) )?(?:tab|page|window|screen))?"
                         r"(?: (a (?:little|bit|little bit)|a lot|more|to the (?:top|bottom|end)))?"
                         r"(?: of (?:the|this) page)?", clause, re.I)
    if not match:
        return None
    how = (match[2] or "").lower()
    up = (match[1] or "").lower() == "up" or how == "to the top"
    notches = 60 if how.startswith("to the") else 2 if "little" in how or "bit" in how else 12 if "lot" in how else 5
    return "scroll", -notches if up else notches


def _here_step(clause):
    """'Search on this tab, YouTube': use the tab in front instead of opening another."""
    here = r"(?:on|in|using) (?:this|the current|the same) (?:tab|page|browser|window)"
    match = (re.fullmatch(rf"(search|open|go to|type|look up)(?: for)?,? {here}[, ]+(?:for )?(.+)", clause, re.I)
             or re.fullmatch(rf"(search|open|go to|type|look up)(?: for)? (.+?),? {here}", clause, re.I))
    if not match or not _front_browser():
        return None
    words = match[2].strip(' ",')
    engine = re.fullmatch(r"(?:(google|youtube) for (.+)|(.+) on (google|youtube))", words, re.I)
    if engine:
        return "here", SEARCH[(engine[1] or engine[4]).lower()] + quote_plus(engine[2] or engine[3]), words
    if words.lower() in SITES:
        return "here", SITES[words.lower()], words
    if DOMAIN.fullmatch(words.lower()):
        return "here", "https://" + words.lower(), words
    if match[1].lower() in ("search", "look up"):
        return "here", SEARCH["google"] + quote_plus(words), "results for " + words
    return None


def _step(clause, before, apps):
    clause = _FILLER.sub("", clause).strip(" .!?")
    new_document = re.fullmatch(
        r"(?:in notepad,? )?(?:create|add|open|make) (?:a )?new "
        r"(?:notepad(?: document)?|document|tab)(?: in notepad)?", clause, re.I)
    if new_document and not before:
        front = win32gui.GetForegroundWindow()
        if front and _exe(front) == "notepad.exe":
            return "notepad_new", front, "tab" if "tab" in clause.lower().split() else "document"
        if "notepad" in clause.lower():
            return None
    # Named shortcuts are exact matches so dictated text never turns into a chord.
    shortcut_keys = {
        "copy": ("control", "c"), "copy selection": ("control", "c"),
        "select all": ("control", "a"),
    }
    if not before and clause.casefold() in shortcut_keys:
        return "keys", shortcut_keys[clause.casefold()]
    tab_number = re.fullmatch(r"(?:go|switch) to (?:the )?tab (?:number )?([1-8])", clause, re.I)
    if tab_number and not before and _front_browser():
        return "browser_keys", ("control", tab_number[1])
    step = _here_step(clause) or _scroll_step(clause) or _media_step(clause, apps)
    if step:
        return step
    if re.fullmatch(r"(?:open )?(?:(?:a|the) )?(?:new )?(?:(?:chrome|edge|browser) )?tab(?: in (?:chrome|edge|the browser))?", clause, re.I):
        return "tab", "new"
    step = _window_step(clause)
    if step:
        return step
    shortcut = instant.match(clause, platform="windows")
    if shortcut is None:
        browser = _front_browser()
        if browser:
            shortcut = instant.match(clause, platform="windows", app=browser)
    if shortcut and shortcut.kind == "press" and shortcut.keys in SAFE_KEYS:
        return "keys", shortcut.keys
    browsing = bool(before) and (before[-1][0] in ("url", "tab") or before[-1][0] == "app" and before[-1][1] in BROWSERS)
    search = re.fullmatch(r"(?:search(?: (?:on )?(google|youtube))?(?: for)?|(google)|look up) (.+?)(?: (?:on|in) (google|youtube))?", clause, re.I)
    if search:
        engine = search[1] or search[2] or search[4]
        # A bare "search X" may mean the search box of the app in front.
        box = re.fullmatch(r"(?:(?:in|on) )?(?:the )?(?:(?:youtube|google) )?search (?:box|bar)(?: for)?(?: (.+))?", search[3], re.I)
        if box:
            if not box[1]:
                return "noquery",
            search = re.fullmatch(r"(?:search(?: (?:on )?(google|youtube))?(?: for)?|(google)|look up) (.+?)(?: (?:on|in) (google|youtube))?",
                                  "search " + box[1], re.I)
            engine = engine or search[1] or search[4]
        if not engine and not browsing and _youtube_title() is not None:
            words = _song(search[3])
            return "here", SEARCH["youtube"] + quote_plus(words), "YouTube results for " + words
        if not (engine or browsing or re.match(r"(?:search for|look up) ", clause, re.I)):
            return None
        if not engine:
            engine = "youtube" if before and before[-1][0] == "url" and "youtube" in before[-1][1] else "google"
        return "url", SEARCH[engine.lower()] + quote_plus(search[3]), "results for " + search[3]
    typed = re.fullmatch(r"(?:type|enter|go to) (.+)", clause, re.I)
    if typed and browsing:
        site = typed[1].lower().strip(' "')
        if site in SITES:
            return "url", SITES[site], site
        if DOMAIN.fullmatch(site):
            return "url", "https://" + site, site
        return None
    return _open_step(clause, apps)


def _channel_step(text):
    """'search channel name Discover Tales on yt', 'open the Discover Tales channel'."""
    verb = r"(search|find|look up|open|go to|show)(?: for)?(?: me)?"
    where = r"(?: (?:on|in) youtube(?: search (?:box|bar))?)?"
    match = (re.fullmatch(rf"{verb} (?:(?:a|the) )?(?:youtube )?channel(?: (?:name|named|called))?(?: is)? (.+?){where}", text, re.I)
             or re.fullmatch(rf"{verb} (?:(?:a|the) )?(.+?)(?: as)?(?: a)? (?:youtube )?channel{where}", text, re.I))
    if not match:
        return None
    name = match[2].strip(' ",')
    if name.lower() in ("new", "this", "that", "my", "the", "next", "previous"):
        return None
    return "channel", name, match[1].lower() in ("open", "go to")


def plan(text, apps=None):
    text = _FILLER.sub("", desktop_tasks.normalize(text)).strip(" .!?")
    text = re.sub(r"\b(?:yt|you tube)\b", "youtube", text, flags=re.I)
    text = re.sub(r"[\s,]+(?:and|then)$", "", text, flags=re.I)
    if not text or _NEGATION.search(text) or desktop_tasks.HOUSE.fullmatch(text):
        return None
    # A free-form query must not absorb a second action we cannot execute locally.
    if re.search(r"\bthen\s+(?:please\s+)?(?:click|select|press|write|save|download|send|delete|upload|draw)\b", text, re.I):
        return None
    music = re.fullmatch(r"(?:search|open|go to) (?:www\.)?youtube(?:\.com)?,? (?:and |then )?(?:start )?play(?:ing)? (.+)", text, re.I)
    if music and not re.search(r"\b(?:and then|then|and (?:click|open|send|delete|play|search|press|download))\b", music[1], re.I):
        if not re.fullmatch(_ANY, music[1], re.I) and not re.search(r"\b(?:it|that|this|next|previous)\b", music[1], re.I):
            return [("play", _song(re.sub(r" on youtube$", "", music[1], flags=re.I)))]
    both = re.fullmatch(r"(?:(?:open|go to) youtube,? (?:and )?(?:then )?)?(?:search|look up|find)(?: on youtube)?(?: for)? (.+?)"
                        rf"(?: on youtube)?,? and (?:then )?play (?:it|that|that song|{_ANY})", text, re.I)
    if both:
        return [("play", _song(both[1]))]
    channel = _channel_step(re.sub(r"^(?:open|go to) youtube,? (?:and )?(?:then )?(?=search|find|open|look|show)", "", text, flags=re.I))
    if channel:
        return [channel]
    clauses = []
    for part in _SPLIT.split(text):
        # "open chrome open youtube" arrives from speech with no separator.
        if re.match(r"(?:open|launch|start|go to)\b", part, re.I):
            clauses += re.split(r"\s+(?=(?:open|launch|go to) )", part, flags=re.I)
        else:
            clauses.append(part)
    steps = []
    for clause in clauses:
        step = _step(clause, steps, apps)
        if not step:
            return None
        # Hand the address to the browser that was just named.
        if step[0] == "url" and steps and steps[-1][0] == "app" and steps[-1][1] in BROWSERS:
            step = step[:3] + (BROWSERS[steps.pop()[1]],)
        elif step[0] == "url" and steps and steps[-1] == ("tab", "new"):
            steps.pop()  # the address opens in a tab of its own
        # "open youtube and search for X" needs only the results page.
        if step[0] == "url" and steps and steps[-1][0] == "url" and step[1].startswith(steps[-1][1] + "/"):
            step = step[:3] + steps.pop()[3:]
        elif step[0] == "url" and steps and steps[-1][0] == "url" and len(steps[-1]) > 3:
            step = step[:3] + steps[-1][3:]
        if step[0] == "play" and steps and steps[-1][0] in ("url", "here") and "youtube" in steps[-1][1]:
            steps.pop()  # the video page replaces the page before it
        steps.append(step)
    return steps


def _front_browser():
    """The browser in front, in the form Freefall's browser-only shortcuts expect."""
    front = win32gui.GetForegroundWindow()
    exe = _exe(front) if front else ""
    return exe if exe in BROWSERS.values() else None


def _press(keys):
    front = current_window()
    if not front or front != win32gui.GetForegroundWindow():
        raise OSError("There's no window in front for that shortcut.")
    codes = {"control": 0x11, "shift": 0x10, "alt": 0x12, "tab": 0x09, "escape": 0x1B,
             "left": 0x25, "right": 0x27, "=": 0xBB, "-": 0xBD}
    codes = [codes.get(key) or ord(key.upper()) for key in keys]
    pressed = []
    try:
        for code in codes:
            if win32gui.GetForegroundWindow() != front:
                raise OSError("The active window changed. I stopped the shortcut.")
            win32api.keybd_event(code, 0, 0, 0)
            pressed.append(code)
    finally:
        for code in reversed(pressed):
            win32api.keybd_event(code, 0, win32con.KEYEVENTF_KEYUP, 0)
    return "Pressed " + "+".join(keys) + "."


def _keys(key):
    win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
    win32api.keybd_event(ord(key), 0, 0, 0)
    win32api.keybd_event(ord(key), 0, win32con.KEYEVENTF_KEYUP, 0)
    win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)


def _go_here(url):
    """Load an address in the browser tab in front."""
    from freefall.act.events import OSEvent
    from freefall.act.windows import WindowsBackend

    front = win32gui.GetForegroundWindow()
    if not _front_browser():
        raise OSError("The browser isn't in front any more, so I left the page alone.")
    _keys("L")
    time.sleep(.15)
    backend = WindowsBackend()
    for char in url:
        if win32gui.GetForegroundWindow() != front:
            raise OSError("Another window came to the front, so I stopped typing.")
        backend.post(OSEvent("unicode", text=char))
    if win32gui.GetForegroundWindow() != front:
        raise OSError("Another window came to the front, so I stopped.")
    win32api.keybd_event(win32con.VK_RETURN, 0, 0, 0)
    win32api.keybd_event(win32con.VK_RETURN, 0, win32con.KEYEVENTF_KEYUP, 0)


def _open_names():
    names = []
    for hwnd in _user_windows():
        name = re.split(r" [-—–] ", win32gui.GetWindowText(hwnd))[-1].strip()[:30]
        if name not in names:
            names.append(name)
    return ", ".join(names[:5]) or "nothing"


def _tab(kind, wait, stopped, expected_browser=None):
    deadline = time.monotonic() + wait
    while True:
        if stopped():
            raise InterruptedError()
        front = win32gui.GetForegroundWindow()
        exe = _exe(front) if front else ""
        if exe in BROWSERS.values() and (expected_browser is None or exe == expected_browser):
            _keys("T" if kind == "new" else "W")
            return "Opened a new tab." if kind == "new" else "Closed the tab."
        if time.monotonic() >= deadline:
            break
        time.sleep(.1)
    if expected_browser:
        raise OSError("The requested browser didn't come to the front, so I left the tabs alone.")
    if kind == "new":
        os.startfile(SITES["google"])
        return "Opened a new browser tab."
    raise OSError("No browser is in front, so I didn't close a tab.")


def _window(action, hwnd):
    hwnd = hwnd or current_window()
    if not hwnd or not win32gui.IsWindow(hwnd):
        raise OSError(f"There's no window in front to {action}.")
    title = win32gui.GetWindowText(hwnd)[:50]
    if action != "close":
        show = {"minimize": win32con.SW_MINIMIZE, "maximize": win32con.SW_MAXIMIZE, "restore": win32con.SW_RESTORE}
        win32gui.ShowWindow(hwnd, show[action])
        return f"{action.capitalize()}d {title}."
    # WM_CLOSE lets the app ask about unsaved work. Skyfall never answers that question.
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    for _ in range(15):
        time.sleep(.1)
        if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return f"Closed {title}."
    raise OSError(f"{title} is still open. It may be asking you to save. I left that choice to you.")


def _place(step, target):
    """Where the arrow should go before this step, and what it says. None: nowhere sensible."""
    kind = step[0]
    if kind == "window":
        if not target or win32gui.IsIconic(target):
            return None
        _, top, right, _ = win32gui.GetWindowRect(target)
        scale = ctypes.windll.user32.GetDpiForWindow(target) / 96 or 1
        offset = {"close": 23, "maximize": 69, "restore": 69, "minimize": 115}[step[1]]
        label = {"close": "Closing", "maximize": "Maximizing", "restore": "Restoring", "minimize": "Minimizing"}[step[1]]
        return round(right - offset * scale), round(top + 18 * scale), label + " this window"
    if kind in ("scroll", "seek", "playpause"):
        front = current_window()
        if not front:
            return None
        left, top, right, bottom = win32gui.GetWindowRect(front)
        label = ("Looking for " + step[1] if kind == "seek" else "Play or pause" if kind == "playpause"
                 else "Scrolling " + ("down" if step[1] > 0 else "up"))
        return (left + right) // 2, (top + bottom) // 2, label
    if kind in ("tab", "here", "keys"):
        front = win32gui.GetForegroundWindow()
        if not front:
            return None
        left, top, right, bottom = win32gui.GetWindowRect(front)
        if kind == "keys":
            return (left + right) // 2, (top + bottom) // 2, "Pressing " + "+".join(step[1])
        scale = ctypes.windll.user32.GetDpiForWindow(front) / 96 or 1
        if kind == "here":
            return left + (right - left) // 3, round(top + 62 * scale), "Opening " + step[2]
        return left + (right - left) // 3, round(top + 20 * scale), "New tab" if step[1] == "new" else "Closing this tab"
    if kind in ("app", "exe", "url", "folder", "path", "profile", "play", "channel"):
        bar = win32gui.FindWindow("Shell_TrayWnd", None)
        if not bar:
            return None
        left, top, right, bottom = win32gui.GetWindowRect(bar)
        screen = win32api.GetSystemMetrics(1)
        if kind == "channel":
            return (left + right) // 2, min((top + bottom) // 2, screen - 12), "Finding the channel " + step[1]
        if kind == "play":
            return (left + right) // 2, min((top + bottom) // 2, screen - 12), "Finding " + step[1]
        name = str(step[1] if kind in ("app", "folder") else step[2] if len(step) > 2 else "it")
        return (left + right) // 2, min((top + bottom) // 2, screen - 12), "Opening " + name
    return None


def execute(steps, cancel=None, failures=None, point=None):
    """Run the steps in order and stop at the first one that fails."""
    stopped = lambda: cancel is not None and cancel.is_set()
    done = []
    opened = False
    expected_browser = None
    for step in steps:
        if stopped():
            raise InterruptedError()
        kind = step[0]
        # Settle which window is meant before the arrow flies, so nothing can change it on the way.
        target = (step[2] or current_window()) if kind == "window" else None
        focus_sensitive = kind in ("keys", "browser_keys", "scroll", "seek", "playpause", "here", "tab")
        original = win32gui.GetForegroundWindow() if focus_sensitive else None
        if point:
            try:
                place = _place(step, target)
            except (win32gui.error, OSError):
                place = None
            if place:
                point(*place)
            if stopped():
                raise InterruptedError()
        try:
            if focus_sensitive and original != win32gui.GetForegroundWindow():
                raise OSError("The active window changed. I stopped before acting.")
            if kind == "window":
                done.append(_window(step[1], target))
            elif kind == "alltabs":
                if not step[1]:
                    raise OSError("There's no browser window open.")
                for hwnd in step[1]:
                    if stopped():
                        raise InterruptedError()
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                done.append("Closed all the tabs." if len(step[1]) == 1 else
                            f"Closed all the tabs in {len(step[1])} windows.")
            elif kind == "profile":
                os.startfile("chrome.exe", arguments=f'--profile-directory="{step[1]}"')
                done.append(f"Opening Chrome for {step[2]}.")
                opened = True
                expected_browser = "chrome.exe"
            elif kind == "noprofile":
                raise OSError(f"I can't find a Chrome profile called {step[1]}. "
                              + (f"You have: {step[2]}." if step[2] else "I couldn't read your profiles."))
            elif kind == "missing":
                raise OSError(f"I can't find a window called {step[2]}, so I didn't touch any. "
                              f"Open now: {_open_names()}.")
            elif kind in ("scroll", "seek", "playpause"):
                front = current_window()
                if not front or front != win32gui.GetForegroundWindow():
                    raise OSError("There's no window in front to scroll." if kind != "playpause" else "YouTube isn't in front.")
                if kind == "scroll":
                    if not page_tools.scroll(front, step[1], stopped):
                        raise OSError("The window changed, so I stopped scrolling.")
                    done.append("Scrolled " + ("down." if step[1] > 0 else "up."))
                elif kind == "playpause":
                    if _youtube_title() is None:
                        raise OSError("YouTube isn't in front.")
                    win32api.keybd_event(ord("K"), 0, 0, 0)
                    win32api.keybd_event(ord("K"), 0, win32con.KEYEVENTF_KEYUP, 0)
                    done.append("Done.")
                else:
                    hit = page_tools.seek(front, step[1], stopped)
                    if not hit:
                        raise OSError(f"I scrolled down but couldn't find {step[1]}.")
                    if point:
                        point(hit["x"], hit["y"], "Here it is")
                    done.append(f"Found {hit['name'][:80]}.")
            elif kind == "play":
                video = page_tools.first_video(step[1])
                if stopped():
                    raise InterruptedError()
                address = video[0] if video else SEARCH["youtube"] + quote_plus(step[1])
                if _youtube_title() is not None:
                    _go_here(address)
                else:
                    os.startfile(address)
                if not video:
                    raise OSError(f"I couldn't pick a video, so I opened the results for {step[1]}.")
                done.append(f"Playing {video[1][:80]}.")
                opened = True
                expected_browser = None
            elif kind == "noquery":
                raise OSError("What should I search for? Say search, then the words.")
            elif kind == "channel":
                address, title = page_tools.channel(step[1], step[2])
                if stopped():
                    raise InterruptedError()
                if _youtube_title() is not None:
                    _go_here(address)
                else:
                    os.startfile(address)
                done.append(f"Opening the {title} channel." if "/channel/" in address
                            else f"Here are the channels called {step[1]}.")
                opened = True
                expected_browser = None
            elif kind == "here":
                _go_here(step[1])
                done.append(f"Opening {step[2]} in this tab.")
            elif kind == "notepad_new":
                if win32gui.GetForegroundWindow() != step[1] or _exe(step[1]) != "notepad.exe":
                    raise OSError("Notepad lost focus. I stopped before sending the shortcut.")
                from freefall.safety.acting import acting
                with acting():
                    done.append(_press(("control", "t" if step[2] == "tab" else "n")))
            elif kind == "browser_keys":
                if not _front_browser():
                    raise OSError("The browser is no longer in front.")
                done.append(_press(step[1]))
            elif kind == "keys":
                done.append(_press(step[1]))
            elif kind == "tab":
                done.append(_tab(step[1], 4 if opened else 0, stopped, expected_browser))
            elif kind == "app":
                os.startfile("shell:AppsFolder\\" + step[2])
                done.append(f"Opening {installed_apps().get(step[1], (step[1],))[0]}.")
                opened = True
                expected_browser = BROWSERS.get(step[1])
            elif kind == "url":
                expected_browser = step[3] if len(step) > 3 else None
                if len(step) > 3:
                    try:
                        os.startfile(step[3], arguments=step[1])
                    except OSError:
                        raise OSError(f"Couldn't open {step[2]} in the requested browser.") from None
                else:
                    os.startfile(step[1])
                done.append(f"Opening {step[2]}.")
                opened = True
            elif kind == "path":
                os.startfile(str(step[1]))
                done.append(f"Opening {step[2]}.")
                opened = True
                expected_browser = None
            else:
                done.append(desktop_tasks.launch(("folder" if kind == "folder" else "app", step[1])))
                opened = True
                expected_browser = None
        except InterruptedError:
            raise
        except (OSError, ValueError, win32gui.error) as exc:
            done.append(str(exc) if isinstance(exc, (OSError, ValueError)) and exc.args and len(exc.args) == 1
                        else "Windows wouldn't let me do that.")
            if failures is not None:
                failures.append(step)
            break
    return " ".join(done)
