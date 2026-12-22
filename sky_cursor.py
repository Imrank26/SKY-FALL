"""Skyfall's own pointer: a click-through overlay that shows where it acts and what it is doing.

It never takes focus or clicks, and Windows leaves it out of screenshots, so the model never sees it.
"""
import ctypes
from ctypes import wintypes
from functools import lru_cache
import math
import time

from PIL import Image, ImageChops, ImageDraw, ImageFont
import win32api
import win32con
import win32gui

STYLES = ("Arrow", "Ring", "Comet", "Off")
COLORS = {"Mint": "#83ebcf", "Violet": "#b79bff", "Orange": "#ffb066", "Blue": "#6db8ff"}
BUSY = {"Thinking", "Decoding", "Loading", "Checking", "Retrying", "Finding"}
WORDS = {"Listening": "Listening", "Hearing": "Listening", "Decoding": "Got it…", "Thinking": "Thinking…",
         "Loading": "Getting ready…", "Working": "Working…", "Moving": "Moving…", "Checking": "Checking it worked…",
         "Retrying": "Trying another way…", "Speaking": "Reply", "Review": "Your OK is needed",
         "Drawing": "Drawing…", "Finding": "Looking…", "Files": "Voice files", "Error": "Something went wrong"}
VERBS = {"click": "Clicking", "double": "Opening", "move": "Going to", "type": "Typing", "press": "Pressing",
         "scroll": "Scrolling", "drag": "Dragging", "wait": "Waiting…", "done": "Checking it worked…"}
W, H, TIP = 430, 128, 40  # drawing area and pointer position, before display scaling


def phrase(state, text="", name_at=lambda x, y: ""):
    """Plain words for a status event. Typed text is never shown."""
    parts = (text or "").split()
    verb = parts[0] if parts else ""
    if verb in VERBS and state not in WORDS:
        label = VERBS[verb]
        if verb in ("click", "double", "move"):
            try:
                name = name_at(float(parts[1]), float(parts[2]))
            except (IndexError, ValueError):
                name = ""
            return f"{label} {name}" if name else {"click": "Clicking…", "double": "Opening…", "move": "Moving…"}[verb]
        return f"{label} {parts[1]}" if verb == "press" and len(parts) > 1 else label
    if state == "Unsure":
        return text
    said = text.split("  ·  ", 1)[1] if "  ·  " in (text or "") else ""
    if said and state in ("Hearing", "Working", "Speaking"):
        return said
    return WORDS.get(state, state)


@lru_cache(maxsize=2)
def _font(size):
    try:
        return ImageFont.truetype("seguisb.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def _rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def render(style, color, text, state="Working", phase=0.0, ripple=None, left=False, up=False, scale=1.0):
    """One frame. The pointer tip is at (TIP, TIP), mirrored by `left` and `up` near screen edges."""
    k = scale * 2  # drawn at double size, then smoothed
    image = Image.new("RGBA", (round(W * k), round(H * k)))
    d = ImageDraw.Draw(image)
    rgb = _rgb("#ff7b7b" if state == "Error" else "#ffd166" if state == "Review" else color)
    tx, ty = (W - TIP if left else TIP), (H - TIP if up else TIP)

    def circle(x, y, r, **kw):
        d.ellipse([v * k for v in (x - r, y - r, x + r, y + r)], **kw)

    if state in ("Listening", "Hearing"):
        pulse = (math.sin(phase * 2 * math.pi) + 1) / 2
        circle(tx, ty, 14 + 10 * pulse, outline=(*rgb, round(190 - 130 * pulse)), width=round(2 * k))
    if ripple is not None:
        circle(tx, ty, 6 + 24 * ripple, outline=(*rgb, round(255 * (1 - ripple))), width=round(3 * k))
    if style == "Arrow":
        shape = [(0, 0), (0, 25), (6.5, 19.5), (11, 29), (16, 26.6), (11.6, 17.6), (20, 17)]
        points = [((tx + x) * k, (ty + y) * k) for x, y in shape]
        d.line(points + points[:2], fill=(13, 22, 32, 255), width=round(5 * k), joint="curve")
        d.polygon(points, fill=(*rgb, 255))
    elif style == "Ring":
        circle(tx, ty, 14, outline=(13, 22, 32, 230), width=round(6 * k))
        circle(tx, ty, 12.5, outline=(*rgb, 255), width=round(3 * k))
        circle(tx, ty, 2.5, fill=(*rgb, 255))
    else:
        for i in range(5, 0, -1):
            circle(tx + i * 4, ty + i * 4, 8 - i, fill=(*rgb, 200 - i * 32))
        circle(tx, ty, 9, fill=(13, 22, 32, 235))
        circle(tx, ty, 7, fill=(*rgb, 255))
    if text:
        font = _font(round(14 * k))
        busy = state in BUSY
        room = (W - TIP - 24 - 28 - (30 if busy else 0)) * k
        text = " ".join(text.split())
        if d.textlength(text, font=font) > room:
            while text and d.textlength(text + "…", font=font) > room:
                text = text[:-1]
            text = text.rstrip() + "…"
        wide = d.textlength(text, font=font) / k + 24 + (30 if busy else 0)
        x = tx - 22 - wide if left else tx + 22
        y = ty - 52 if up else ty + 24
        if up and style == "Arrow":
            y = ty - 40
        d.rounded_rectangle([v * k for v in (x, y, x + wide, y + 30)], radius=15 * k,
                            fill=(16, 24, 33, 240), outline=(*rgb, 255), width=round(1.5 * k))
        d.text(((x + 12) * k, (y + 15) * k), text, font=font, fill=(238, 244, 250, 255), anchor="lm")
        if busy:
            for i in range(3):
                lift = max(0, math.sin((phase - i / 6) * 2 * math.pi)) * 3
                circle(x + wide - 30 + i * 8, y + 16 - lift, 2.3, fill=(*rgb, 255))
    return image.resize((round(W * scale), round(H * scale)), Image.Resampling.LANCZOS)


class _Blend(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ubyte) for name in ("op", "flags", "alpha", "format")]


class _Header(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 6)]


_user = ctypes.WinDLL("user32", use_last_error=True)
_gdi = ctypes.WinDLL("gdi32", use_last_error=True)
_P = ctypes.c_void_p
_user.GetDC.restype, _user.GetDC.argtypes = _P, [_P]
_user.ReleaseDC.argtypes = [_P, _P]
_user.SetWindowDisplayAffinity.argtypes = [_P, wintypes.DWORD]
_user.UpdateLayeredWindow.argtypes = [_P, _P, _P, _P, _P, _P, wintypes.DWORD, _P, wintypes.DWORD]
_gdi.CreateCompatibleDC.restype, _gdi.CreateCompatibleDC.argtypes = _P, [_P]
_gdi.CreateDIBSection.restype = _P
_gdi.CreateDIBSection.argtypes = [_P, _P, wintypes.UINT, _P, _P, wintypes.DWORD]
_gdi.SelectObject.restype, _gdi.SelectObject.argtypes = _P, [_P, _P]
_gdi.DeleteObject.argtypes = [_P]
_gdi.DeleteDC.argtypes = [_P]


def _paint(hwnd, image, x, y):
    r, g, b, a = image.split()
    r, g, b = (ImageChops.multiply(c, a) for c in (r, g, b))  # Windows expects premultiplied alpha
    data = Image.merge("RGBA", (b, g, r, a)).tobytes()
    screen = _user.GetDC(None)
    memory = _gdi.CreateCompatibleDC(screen)
    header = _Header(ctypes.sizeof(_Header), image.width, -image.height, 1, 32)
    bits = _P()
    bitmap = _gdi.CreateDIBSection(memory, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
    try:
        if not bitmap:
            return False
        ctypes.memmove(bits, data, len(data))
        old = _gdi.SelectObject(memory, bitmap)
        position, size, origin = wintypes.POINT(x, y), wintypes.SIZE(*image.size), wintypes.POINT(0, 0)
        blend = _Blend(0, 0, 255, 1)
        ok = _user.UpdateLayeredWindow(hwnd, screen, ctypes.byref(position), ctypes.byref(size), memory,
                                       ctypes.byref(origin), 0, ctypes.byref(blend), 2)
        _gdi.SelectObject(memory, old)
        return bool(ok)
    finally:
        if bitmap:
            _gdi.DeleteObject(bitmap)
        _gdi.DeleteDC(memory)
        _user.ReleaseDC(None, screen)


class SkyCursor:
    """Create and use from the Tk thread; Tk's loop drives the animation."""

    def __init__(self, root, style="Arrow", color="Mint"):
        self.root = root
        self.style = style if style in STYLES else "Arrow"
        self.color = color if color in COLORS else "Mint"
        self.hwnd = None
        self.timer = None
        self.state, self.text = "Working", ""
        self.hide_at = None
        self.clicked_at = 0
        self.pressed = False
        self.position = None
        self.drawn = None
        self.goal = None  # (x, y, callback) while flying to a spot
        self.rest_until = 0

    def _create(self):
        ex = (win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOPMOST |
              win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE)
        self.hwnd = win32gui.CreateWindowEx(ex, "Static", "", win32con.WS_POPUP, 0, 0, 1, 1, 0, 0, 0, None)
        _user.SetWindowDisplayAffinity(self.hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE

    def show(self, state, text="", seconds=None):
        self.state, self.text = state, text
        self.hide_at = time.monotonic() + seconds if seconds else None
        if self.style != "Off" and self.timer is None:
            self._tick()

    def fly_to(self, x, y, label, landed):
        """Travel to a screen position without moving the real mouse, then call landed()."""
        if self.style == "Off":
            landed()
            return
        self.goal = (x, y, landed)
        self.show("Moving", label)

    def hide(self):
        if self.goal and self.goal[2]:
            self.goal[2]()
        self.goal = None
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.hwnd:
            win32gui.DestroyWindow(self.hwnd)
            self.hwnd = None
        self.position = self.drawn = None

    def _tick(self):
        self.timer = None
        now = time.monotonic()
        if self.style == "Off" or (self.hide_at and now >= self.hide_at):
            self.hide()
            return
        try:
            self._frame(now)
        except Exception:  # decoration only: a locked screen or lost display must not stop Skyfall
            self.hide()
            return
        self.timer = self.root.after(16, self._tick)

    def _frame(self, now):
        if not self.hwnd:
            self._create()
        mouse = win32api.GetCursorPos()
        if self.position is None:
            self.position = mouse
        target = self.goal[:2] if self.goal else mouse
        pace = .16 if self.goal else .45
        self.position = tuple(a + (b - a) * pace for a, b in zip(self.position, target))
        if self.goal and math.dist(self.position, target) < 4:
            if self.goal[2]:
                self.goal[2]()
                self.goal = (*self.goal[:2], None)
                self.clicked_at, self.rest_until = now, now + .7
            elif now >= self.rest_until:
                self.goal = None
        down = win32api.GetAsyncKeyState(1) < 0
        if down and not self.pressed:
            self.clicked_at = now
        self.pressed = down
        ripple = (now - self.clicked_at) / .4
        ripple = round(ripple, 2) if ripple < 1 else None
        monitor = win32api.MonitorFromPoint(tuple(map(round, target)), win32con.MONITOR_DEFAULTTONEAREST)
        _, _, right, bottom = win32api.GetMonitorInfo(monitor)["Monitor"]
        scale = self.root.winfo_fpixels("1i") / 96
        x, y = map(round, self.position)
        left, up = x + (W - TIP) * scale > right, y + (H - TIP) * scale > bottom
        moving = self.state in BUSY or self.state in ("Listening", "Hearing")
        phase = int(now * 18) % 18 / 18 if moving else 0
        look = (self.style, COLORS[self.color], self.text, self.state, phase, ripple, left, up, scale)
        x -= round((W - TIP if left else TIP) * scale)
        y -= round((H - TIP if up else TIP) * scale)
        flags = win32con.SWP_NOACTIVATE | win32con.SWP_NOSIZE
        if look != self.drawn:
            _paint(self.hwnd, render(*look), x, y)
            self.drawn = look
            flags |= win32con.SWP_SHOWWINDOW
        win32gui.SetWindowPos(self.hwnd, win32con.HWND_TOPMOST, x, y, 0, 0, flags)
