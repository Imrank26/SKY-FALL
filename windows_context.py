"""Live Windows UI awareness (open windows, taskbar buttons, foreground UIA controls)."""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import threading
from pathlib import Path

import win32gui
import win32process

BRIDGE = Path(__file__).parent / ".win" / "SkyBridge.exe"


def _proc_name(pid: int) -> str:
    import win32api
    import win32con
    try:
        h = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            exe = win32process.GetModuleFileNameEx(h, 0)
            return Path(exe).name
        finally:
            win32api.CloseHandle(h)
    except Exception:
        return ""


def _taskbar_autohide() -> bool:
    try:
        appbar = (ctypes.c_uint * 12)()
        return bool(ctypes.windll.shell32.SHAppBarMessage(4, ctypes.byref(appbar)) & 1)
    except Exception:
        return False


def _taskbar_hwnd() -> int:
    tb = win32gui.FindWindow("Shell_TrayWnd", None)
    if not tb:
        return 0
    found = [0]

    def _pick(hwnd, _):
        cls = win32gui.GetClassName(hwnd)
        if cls == "Windows.UI.Composition.DesktopWindowContentBridge":
            found[0] = hwnd
            return False
        if not found[0] and cls == "MSTaskListWClass":
            found[0] = hwnd
        return True

    try:
        win32gui.EnumChildWindows(tb, _pick, None)
    except Exception:
        pass
    return found[0] or tb


def _top_external_hwnd() -> int:
    my_pid = os.getpid()
    fg = win32gui.GetForegroundWindow()
    if fg and win32gui.IsWindowVisible(fg) and win32process.GetWindowThreadProcessId(fg)[1] != my_pid:
        if win32gui.GetWindowText(fg).strip():
            return fg
    found = [0]

    def _cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd):
            if win32process.GetWindowThreadProcessId(hwnd)[1] != my_pid and win32gui.GetWindowText(hwnd).strip():
                found[0] = hwnd
                return False
        return True

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        pass
    return found[0]


def front_title() -> str:
    hwnd = _top_external_hwnd()
    return win32gui.GetWindowText(hwnd).strip()[:50] if hwnd else ""


def resolve_window_goal(task: str):
    """For single-window close/minimize/maximize commands, track the exact target HWND
    so Brain verifies completion deterministically and never touches a second window."""
    clean = re.sub(r"\bnot (?:close|minimize|maximize)\b", "", task.lower()).strip(" .!?")
    if re.search(r"\band (?:then )?(?:open|launch|start|type|write|search|go to|click|add|new)\b", clean):
        return None
    if re.search(r"\bclose\b.*\btab\b", clean):
        return None  # closing a tab must never close the whole window
    m = re.search(r"\b(close|minimize|minimise|maximize|maximise)\s+(?:the\s+|this\s+)?(.+)$", clean)
    if not m:
        return None
    action = m[1].replace("minimise", "minimize").replace("maximise", "maximize")
    target_phrase = m[2].strip()
    my_pid = os.getpid()
    hwnd = 0
    if re.fullmatch(r"(?:this|current|active|front)?\s*(?:window|app|page|tab|one|it)", target_phrase):
        hwnd = _top_external_hwnd()
    else:
        name = re.sub(r"\s+(?:window|app|application)$", "", target_phrase).strip()
        if not name:
            return None
        matches = []

        def _find(h, _):
            if not win32gui.IsWindowVisible(h):
                return True
            if win32process.GetWindowThreadProcessId(h)[1] == my_pid:
                return True
            title = win32gui.GetWindowText(h).strip()
            if title and name in title.lower():
                matches.append((win32gui.IsIconic(h), h))
            return True

        try:
            win32gui.EnumWindows(_find, None)
        except Exception:
            pass
        if matches:
            matches.sort(key=lambda item: item[0])
            hwnd = matches[0][1]
    if not hwnd:
        return None
    title = win32gui.GetWindowText(hwnd)[:60]

    def check_done() -> str | None:
        if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return f"Closed {title}" if action == "close" else f"Finished {action} on {title}"
        if action == "minimize" and win32gui.IsIconic(hwnd):
            return f"Minimized {title}"
        return None

    return action, hwnd, title, check_done


class WindowsContext:
    """Persistent SkyBridge UIA reader for sub-30ms per-turn window & taskbar hints."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._last_fg: str = ""
        self._task: str = ""
        self._target_note: str = ""
        self.retry_note: str = ""
        # (name, role, x, y, half width, half height) in screenshot pixels, as in parsed commands
        self._points: list[tuple[str, str, float, float, float, float]] = []
        self._window_actions = 0
        self._search: str | None = None  # text typed into Windows Search, while it is open
        self._launched: set[str] = set()

    def _at(self, x: float, y: float):
        near = [(hw * hh, name, role) for name, role, px, py, hw, hh in self._points
                if abs(px - x) <= max(hw, 8) and abs(py - y) <= max(hh, 8)]
        return min(near)[1:] if near else ("", "")

    def name_at(self, x: float, y: float) -> str:
        """The smallest listed control covering this point."""
        return self._at(x, y)[0]

    def is_field(self, x: float, y: float) -> bool:
        return self._at(x, y)[1] in ("Edit", "ComboBox")

    def refuse(self, cmd, frame) -> str | None:
        """Keep the model from closing or minimizing windows the user did not ask about."""
        if why := self._refuse_search(cmd):
            return why
        if cmd.verb == "press":
            keys = {str(k).lower() for k in cmd.args.get("keys", ())}
            changes = (keys & {"alt", "option"} and "f4" in keys or keys & {"cmd", "win"} and keys & {"down", "d", "m"}
                       or keys & {"ctrl", "control"} and keys & {"w", "f4"})
        elif cmd.verb in ("click", "double"):
            changes = self._on_caption(cmd.args["x"], cmd.args["y"], frame)
        else:
            return None
        if not changes:
            return None
        if not re.search(r"\b(?:clos|minimi|maximi|restor|quit|exit|hid|turn off)", self._task, re.I):
            return "the task does not ask to close, minimize or resize any window"
        if self._window_actions and not re.search(r"\b(?:all|both|every|everything|windows|and)\b", self._task, re.I):
            return "one window was already handled and no other window may be touched; write done if it worked"
        self._window_actions += 1
        return None

    def _refuse_search(self, cmd) -> str | None:
        """Return in Windows Search opens a web page when no app matches: the source of stray tabs."""
        if cmd.verb == "press":
            keys = {str(k).lower() for k in cmd.args.get("keys", ())}
            if keys in ({"cmd"}, {"win"}):
                self._search = ""
            elif keys & {"return", "enter"} and self._search:
                import intents
                text, self._search = self._search, None
                app = intents.find_app(text, intents.installed_apps())
                if app is None:
                    return (f"no installed app is called '{text}', so return would open a web search in a new tab. "
                            "Use the exact app name, or tell the user with say that you cannot find it")
                if app in self._launched:
                    return f"'{text}' was already launched; wait and look at the screen instead of opening it again"
                self._launched.add(app)
            elif keys & {"escape", "esc"}:
                self._search = None
        elif cmd.verb == "type" and self._search is not None:
            self._search = (self._search + cmd.args.get("text", "")).strip()
        elif cmd.verb in ("click", "double"):
            self._search = None
        return None

    @staticmethod
    def _on_caption(x: float, y: float, frame) -> bool:
        d = getattr(frame, "display", None)
        if d is None:
            return False
        sx = round(d.x + x * d.width_pt / max(1, frame.width))
        sy = round(d.y + y * d.height_pt / max(1, frame.height))
        try:
            hwnd = win32gui.GetAncestor(win32gui.WindowFromPoint((sx, sy)), 2)
            if not hwnd or win32gui.GetClassName(hwnd) in ("Progman", "WorkerW", "Shell_TrayWnd"):
                return False
            _, top, right, _ = win32gui.GetWindowRect(hwnd)
            scale = ctypes.windll.user32.GetDpiForWindow(hwnd) / 96 or 1
        except Exception:
            return False
        return sx >= right - 146 * scale and sy <= top + 42 * scale

    def set_task(self, task: str = "", target_note: str = "") -> None:
        self._task = task
        self._target_note = target_note
        self._window_actions = 0
        self._search = None
        self._launched = set()

    def _ensure_proc(self) -> subprocess.Popen | None:
        if not BRIDGE.exists():
            return None
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                [str(BRIDGE), "uia"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf8",
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        return self._proc

    def _query(self, hwnd: int, cross_pid: bool = False) -> list[dict]:
        if not hwnd:
            return []
        with self._lock:
            proc = self._ensure_proc()
            if proc is None or proc.stdin is None or proc.stdout is None:
                return []
            try:
                proc.stdin.write(f"{hwnd} {1 if cross_pid else 0}\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
                if not line:
                    self._proc = None
                    return []
                data = json.loads(line)
                return data if isinstance(data, list) else []
            except Exception:
                self._proc = None
                return []

    def hints(self, frame, space: str = "norm1000") -> list[str]:
        d = getattr(frame, "display", None)
        ox = d.x if d else 0.0
        oy = d.y if d else 0.0
        dw = max(1.0, d.width_pt if d else float(frame.width))
        dh = max(1.0, d.height_pt if d else float(frame.height))
        sx = 1000.0 if space == "norm1000" else float(frame.width)
        sy = 1000.0 if space == "norm1000" else float(frame.height)

        def map_pt(px: int, py: int) -> tuple[int, int] | None:
            if not (ox <= px < ox + dw and oy <= py < oy + dh):
                return None
            return round((px - ox) * sx / dw), round((py - oy) * sy / dh)

        def remember(row: dict, name: str, role: str) -> None:
            kx, ky = frame.width / dw, frame.height / dh
            self._points.append((name, role, (int(row["x"]) - ox) * kx, (int(row["y"]) - oy) * ky,
                                 row.get("w", 0) * kx / 2, row.get("h", 0) * ky / 2))

        fg = win32gui.GetForegroundWindow()
        fg_pid = win32process.GetWindowThreadProcessId(fg)[1] if fg else 0
        fg_title = win32gui.GetWindowText(fg)[:70] if fg else ""
        fg_exe = _proc_name(fg_pid) if fg_pid else ""

        my_pid = os.getpid()
        open_wins: list[str] = []

        def _collect(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            if not title or "\n" in title:
                return True
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if pid == my_pid:
                return True
            exe = _proc_name(pid)
            tag = " [minimized]" if win32gui.IsIconic(hwnd) else ""
            label = f"{title[:45]} ({exe}){tag}" if exe else f"{title[:45]}{tag}"
            if label not in open_wins:
                open_wins.append(label)
            return len(open_wins) < 10

        try:
            win32gui.EnumWindows(_collect, None)
        except Exception:
            pass

        self._points = []  # only what is on screen now
        out: list[str] = []
        if self._target_note:
            out.append(self._target_note)
        fg_desc = f'"{fg_title}" ({fg_exe})' if fg_exe else f'"{fg_title}"'
        if self._last_fg and self._last_fg != fg_desc:
            out.append(f"Window transition: Active window changed from {self._last_fg} to {fg_desc}.")
        self._last_fg = fg_desc
        out.append(f"Active window: {fg_desc} | Open windows: {json.dumps(open_wins)}")

        tb_rows = self._query(_taskbar_hwnd(), cross_pid=True)
        tb_items: list[str] = []
        tb_names: list[str] = []
        seen_tb: set[tuple[str, int, int]] = set()
        skip_tb = ("Show Hidden Icons", "Tray Input Indicator", "Network ", "Volume ", "Power ", "Clock ", "Show Desktop", "Add emoji")
        start_pt = None
        search_pt = None
        autohide = _taskbar_autohide()
        for r in tb_rows:
            name = (r.get("name") or "").strip().splitlines()[0][:36]
            if not name or name.startswith(skip_tb):
                continue
            rx, ry = int(r.get("x", -1)), int(r.get("y", -1))
            if name not in tb_names:
                tb_names.append(name)
            pt = map_pt(rx, ry)
            if pt is None:
                continue
            if name == "Start" and start_pt is None:
                start_pt = pt
            elif name == "Search" and search_pt is None:
                search_pt = pt
            key = (name, pt[0] // 8, pt[1] // 8)
            if key in seen_tb:
                continue
            seen_tb.add(key)
            remember(r, name, "Button")
            tb_items.append(f"{name} at {pt[0]} {pt[1]}")
            if len(tb_items) >= 20:
                break
        if tb_items:
            out.append("Taskbar buttons (space-separated X Y): " + "; ".join(tb_items))
        elif autohide:
            names_text = ", ".join(tb_names[:16]) if tb_names else "Start, Search, pinned apps"
            out.append(
                f"Taskbar is auto-hidden off the bottom edge (contains: {names_text}). "
                "To reveal and click it, move 500 999 (or bottom edge), OR press win to open Windows Search."
            )
        if fg_exe.lower() == "searchhost.exe":
            out.append("Windows Search is currently open: type the app name and press return to launch it.")
        if self._task:
            m = re.search(r"\b(?:open|launch|start|switch to|go to)\s+(?:the\s+)?([a-z0-9 .+-]{2,30})", self._task, re.I)
            if m:
                app_q = m[1].split(" and ")[0].strip().lower()
                if app_q and not any(app_q in x.lower() for x in tb_items):
                    if fg_exe.lower() == "searchhost.exe":
                        out.append(f"App finder tip: Search is open now — type '{m[1].strip()}' and press return.")
                    elif autohide and any(app_q in n.lower() for n in tb_names):
                        out.append(
                            f"App finder tip: '{m[1].strip()}' is on the auto-hidden taskbar. "
                            f"Move 500 999 to pop up the taskbar and click '{m[1].strip()}', or press win, type '{m[1].strip()}', and press return."
                        )
                    elif search_pt or start_pt:
                        finder = f"Search at {search_pt[0]} {search_pt[1]}" if search_pt else f"Start at {start_pt[0]} {start_pt[1]}"
                        out.append(f"App finder tip: '{m[1].strip()}' is not visible. Click {finder}, type '{m[1].strip()}', and press return.")
                    else:
                        out.append(
                            f"App finder tip: '{m[1].strip()}' is not visible on screen. "
                            f"Run press win (or move 500 999 to show the taskbar), then type '{m[1].strip()}' and press return."
                        )

        if fg and fg_pid != my_pid:
            fg_rows = self._query(fg, cross_pid=False)
            priority_items: list[str] = []
            ctrl_items: list[str] = []
            seen_ctrl: set[tuple[str, int, int]] = set()
            paint_tool = None
            if fg_exe.lower() == "mspaint.exe":
                from paint_strokes import SHAPES, shape_request
                shape = shape_request(self._task)
                if shape:
                    paint_tool = SHAPES[shape]
                    out.append(f"Paint: choose the exact {paint_tool} control to draw a {shape}. "
                               "Selecting a toolbar tool is only preparation. Drag on the canvas, then check the actual drawing.")
                    canvas = next((r for r in fg_rows if r.get("role") == "ControlType.Group"
                                   and r.get("name", "").endswith(" on Canvas")), None)
                    if canvas:
                        out.append(f"Current Paint canvas tool: {canvas['name']}.")
            skip_roles = {"Window", "Pane", "Group", "ToolBar", "Separator", "ScrollBar", "Thumb", "TitleBar", "StatusBar", "Image"}
            priority_names = ("don't save", "save", "close", "minimize", "maximize", "ok", "yes", "no", "cancel", "confirm", "new tab", "address and search bar")
            for r in fg_rows:
                name = (r.get("name") or "").strip().splitlines()[0][:40]
                role = (r.get("role") or "").replace("ControlType.", "")
                pt = map_pt(int(r.get("x", -1)), int(r.get("y", -1)))
                if not name or pt is None or role in skip_roles or name.startswith(("Vertical ", "Horizontal ")):
                    continue
                key = (name, pt[0] // 8, pt[1] // 8)
                if key in seen_ctrl:
                    continue
                seen_ctrl.add(key)
                remember(r, name, role)
                entry = f"{name}[{role}] at {pt[0]} {pt[1]}"
                low_name = name.lower()
                if paint_tool and low_name == paint_tool.lower():
                    priority_items.insert(0, entry)
                elif any(p == low_name or low_name.startswith(p) for p in priority_names):
                    priority_items.append(entry)
                else:
                    ctrl_items.append(entry)
            # Keep controls requested by name even on a crowded ribbon.
            task_words = set(re.findall(r"\w+", self._task.casefold())) - {
                "the", "a", "an", "to", "and", "in", "on", "this", "that", "button", "click"
            }

            def relevance(entry):
                label = entry.split("[", 1)[0].casefold()
                words = set(re.findall(r"\w+", label))
                shared = task_words & words
                return (bool(shared) and words <= task_words, len(shared), -len(words) if shared else 0)

            combined = sorted(priority_items + ctrl_items, key=relevance, reverse=True)[:35]
            if combined:
                out.append("Active window UI controls (space-separated X Y): " + "; ".join(combined))
        if self.retry_note:
            out.append(self.retry_note)
        return out

    def close(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=1)
                except Exception:
                    pass
            self._proc = None
