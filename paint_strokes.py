"""Detail the new cottage in Paint with real mouse strokes, only on a verified canvas."""
import time
import re
import win32api
import win32con
import win32gui


SHAPES = {"circle": "Oval", "oval": "Oval", "square": "Rectangle", "rectangle": "Rectangle",
          "triangle": "Triangle", "diamond": "Diamond", "heart": "Heart"}
_SHAPE = "|".join(SHAPES)


def shape_request(task):
    """Recognize simple, unqualified shape drawings and repeated voice instructions."""
    text = task.strip().lower().rstrip(".!? ")
    clauses = re.split(r"[,;.]\s*|\s+(?:and(?: then)?|then)\s+|\s+(?=(?:select|click|draw|drag)\b)", text)
    names = []
    drawing = False
    for clause in clauses:
        match = re.fullmatch(
            rf"(?:(draw|create|make|select|click(?: on)?)|(?:drag (?:it|the mouse) to (create|draw))) "
            rf"(?:a |an |the )?({_SHAPE})(?: (?:on|in) (?:a |the |this )?(?:blank )?(?:page|canvas|paint))?", clause)
        if match:
            names.append(match[3])
            drawing |= (match[1] or match[2]) in ("draw", "make", "create")
        elif not re.fullmatch(r"(?:select (?:the )?appropriate options? from (?:the )?shapes|"
                              r"click(?: on)? (?:a |the )?blank (?:page|canvas))", clause):
            return None
    return names[0] if drawing and names and len(set(names)) == 1 else None


def _row_bounds(row):
    x, y, w, h = (int(row[k]) for k in ("x", "y", "w", "h"))
    return x - w // 2, y - h // 2, x + (w + 1) // 2, y + (h + 1) // 2


def _canvas(rows):
    return next((r for r in rows if r.get("role") == "ControlType.Group"
                 and r.get("name", "").endswith(" on Canvas")), None)


def _button(rows, name):
    hits = [r for r in rows if r.get("name", "").casefold() == name.casefold()
            and r.get("role") in ("ControlType.Button", "ControlType.ListItem")]
    hits = [r for r in hits if r["role"] == "ControlType.Button"] or hits
    points = {(r["x"], r["y"]) for r in hits}
    return next(iter(points)) if len(points) == 1 else None


def _shape_box(row, window, monitor, shape):
    canvas = _row_bounds(row)
    left, top = (max(rect[i] for rect in (canvas, window, monitor)) for i in (0, 1))
    right, bottom = (min(rect[i] for rect in (canvas, window, monitor)) for i in (2, 3))
    side = min(260, (right - left) // 2, (bottom - top) // 2)
    if side < 60:
        return None
    width = side if shape not in ("oval", "rectangle") else min(side * 3 // 2, (right - left) * 2 // 3)
    x, y = (left + right - width) // 2, (top + bottom - side) // 2
    return x, y, x + width, y + side


def _changed_shape(before, after, width, height, shape=None):
    import numpy as np
    delta = abs(np.asarray(before, dtype=np.int16) - np.asarray(after, dtype=np.int16)).max(axis=2)
    ys, xs = np.where(delta > 35)
    if len(xs) < 35 or np.ptp(xs) < width * .75 or np.ptp(ys) < height * .75:
        return False
    if shape in ("circle", "oval", "rectangle", "square"):
        # Sample the expected perimeter. A diagonal line or a selection box
        # can span the entire area without drawing the requested ellipse.
        x = (xs - 3) * 2 / width - 1
        y = (ys - 3) * 2 / height - 1
        radius = np.hypot(x, y) if shape in ("circle", "oval") else np.maximum(abs(x), abs(y))
        edge = abs(radius - 1) < .075
        sectors = np.floor((np.arctan2(y[edge], x[edge]) + np.pi) * 24 / np.pi) % 48
        if len(np.unique(sectors)) < 42:
            return False
    return True


def draw_shape(task, context, cancel=None, status=None):
    """Draw a simple shape in the active Paint canvas using its actual UIA tool and bounds.

    Return None when this task is for the general planner, otherwise a verified outcome.
    """
    shape = shape_request(task)
    if not shape:
        return None
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd or not win32gui.GetWindowText(hwnd).lower().endswith(" - paint"):
        return None
    import win32process
    from windows_context import _proc_name
    if _proc_name(win32process.GetWindowThreadProcessId(hwnd)[1]).lower() != "mspaint.exe":
        return None
    from PIL import ImageGrab
    import numpy as np

    def stopped():
        return ((cancel is not None and cancel.is_set()) or win32api.GetAsyncKeyState(27) < 0
                or win32gui.GetForegroundWindow() != hwnd)

    def valid(point):
        return not stopped() and win32gui.GetAncestor(win32gui.WindowFromPoint(point), 2) == hwnd

    def move(point, dragging=False):
        start = previous = win32api.GetCursorPos()
        for i in range(1, 17):
            if stopped() or win32api.GetCursorPos() != previous:
                return False
            previous = tuple(round(a + (b - a) * i / 16) for a, b in zip(start, point))
            if dragging and not valid(previous):
                return False
            win32api.SetCursorPos(previous)
            time.sleep(.008)
        return valid(point) and win32api.GetCursorPos() == point

    def click(point):
        if not point or not valid(point) or win32api.GetAsyncKeyState(1) < 0 or not move(point):
            return False
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
        return True

    rows = context._query(hwnd)
    canvas = _canvas(rows)
    tool = SHAPES[shape]
    if not canvas or not _button(rows, tool):
        # An older UIA helper or a different Paint layout needs visual planning.
        return None
    if stopped():
        return False, "Drawing cancelled."
    if status:
        status(("Working", f"Selecting {tool} in Paint."))
    if not click(_button(rows, tool)):
        return False, f"I couldn't select {tool} in Paint."
    for _ in range(12):
        if stopped():
            return False, "Drawing cancelled."
        canvas = _canvas(context._query(hwnd))
        if canvas and canvas["name"].casefold() == f"using {tool} tool on canvas".casefold():
            break
        time.sleep(.075)
    else:
        return False, f"Paint did not confirm that the {tool} tool was selected."

    window = win32gui.GetWindowRect(hwnd)
    monitor = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, 2))["Monitor"]
    box = _shape_box(canvas, window, monitor, shape)
    if not box:
        return False, "There isn't enough visible canvas to draw the shape."
    x1, y1, x2, y2 = box
    start, end = (x1, y1), (x2, y2)
    if not all(valid(p) for p in (start, end, (x1, y2), (x2, y1))):
        return False, "The Paint canvas is covered or the active window changed."
    before = ImageGrab.grab((x1 - 3, y1 - 3, x2 + 4, y2 + 4), all_screens=True).convert("RGB")
    pixels = np.asarray(before)
    if stopped() or np.mean((pixels >= 240).all(axis=2)) < .95:
        return False, "I couldn't find a blank spot in the visible canvas."
    if status:
        status(("Drawing", f"Drawing a {shape} on the canvas."))
    if win32api.GetAsyncKeyState(1) < 0 or not move(start):
        return False, "Drawing interrupted."
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    try:
        completed = move(end, dragging=True)
    finally:
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
    if not completed or stopped():
        return False, "Drawing interrupted."
    time.sleep(.15)
    # Selecting the pencil commits the shape so resize handles cannot pass as its outline.
    pencil = _button(context._query(hwnd), "Pencil")
    if not click(pencil):
        return False, "I made the drag but couldn't confirm the finished shape."
    time.sleep(.15)
    if stopped():
        return False, "Drawing interrupted."
    after = ImageGrab.grab((x1 - 3, y1 - 3, x2 + 4, y2 + 4), all_screens=True).convert("RGB")
    if stopped() or not _changed_shape(before, after, x2 - x1, y2 - y1, shape):
        return False, f"I couldn't verify that the {shape} appeared in Paint."
    article = "an" if shape == "oval" else "a"
    return True, f"Drew {article} {shape} in Paint."


def locate():
    import numpy as np
    from PIL import ImageGrab
    a = np.asarray(ImageGrab.grab()).astype("int16")
    def bounds(color):
        rgb = np.frombuffer(bytes.fromhex(color), dtype=np.uint8)
        y,x = np.where((abs(a-rgb) < 4).all(axis=2))
        if len(x)<100:
            return None
        return tuple(map(int,(min(x),min(y),max(x),max(y))))

    door = bounds("235561")
    roof = bounds("74393a")
    if not door or not roof:
        return
    x = (door[0]+door[2])/2
    scale = (roof[2]-roof[0])/540
    y = roof[1]-252*scale
    if not .28 <= scale <= 1.5:
        return
    def point(px,py):
        return round(x+(px-900)*scale),round(y+py*scale)
    for px,py,c in [(900,780,"235561"),(900,455,"28526a"),(560,604,"ffdeb0"),
                    (1250,606,"ffdeb0"),(954,785,"fbc15e"),(820,435,"fff0c9")]:
        u,v = point(px,py)
        if not (0<=u<a.shape[1] and 0<=v<a.shape[0]):
            return
        if max(abs(a[v,u]-np.frombuffer(bytes.fromhex(c),dtype=np.uint8)))>12:
            return
    return point


def draw(path, cancel):
    def stopped():
        return cancel.is_set() or win32api.GetAsyncKeyState(27)<0

    for _ in range(80):
        if stopped():
            return False
        hwnd = win32gui.GetForegroundWindow()
        if hwnd and path.stem in win32gui.GetWindowText(hwnd) and "paint" in win32gui.GetWindowText(hwnd).lower():
            break
        time.sleep(.075)
    else:
        return False
    time.sleep(.35)
    if stopped() or hwnd!=win32gui.GetForegroundWindow():
        return False
    for _ in range(4):
        if stopped() or hwnd!=win32gui.GetForegroundWindow():
            return False
        point=locate()
        if point:
            break
        time.sleep(.25)
    else:
        return False
    # Outline the gable, siding, and window mullions on the newly created artwork.
    paths = [[(645,572),(900,266),(1155,572)],[(490,578),(490,818)],[(1310,578),(1310,818)],
             [(844,455),(956,455)],[(900,399),(900,511)]]
    for x in [645,1155]:
        paths.append([(x-90,630),(x+90,630),(x+90,795),(x-90,795),(x-90,630)])
    previous=win32api.GetCursorPos()
    def valid(pos):
        return (not stopped() and win32gui.GetForegroundWindow()==hwnd
                and path.stem in win32gui.GetWindowText(hwnd)
                and win32gui.GetAncestor(win32gui.WindowFromPoint(pos),2)==hwnd
                and win32api.GetCursorPos()==previous)
    for stroke in paths:
        start = point(*stroke[0])
        if not valid(start) or win32api.GetAsyncKeyState(1)<0:
            return False
        win32api.SetCursorPos(start)
        previous=start
        time.sleep(.045)
        if not valid(start):
            return False
        win32api.mouse_event(2,0,0)
        try:
            for end in stroke[1:]:
                dest=point(*end)
                steps=max(5,int(max(abs(a-b) for a,b in zip(dest,start))/6))
                for i in range(1,steps+1):
                    pos=tuple(round(a+(b-a)*i/steps) for a,b in zip(start,dest))
                    if not valid(pos):
                        return False
                    win32api.SetCursorPos(pos)
                    previous=pos
                    time.sleep(.008)
                start=dest
        finally:
            win32api.mouse_event(4,0,0)
    if stopped() or hwnd!=win32gui.GetForegroundWindow():
        return False
    from PIL import ImageGrab
    time.sleep(.12)
    x,y=point(900,455)
    sample=ImageGrab.grab((x-2,y-2,x+3,y+3))
    return any(max(abs(c-base) for c,base in zip(pixel,(40,82,106)))>20
               for pixel in sample.get_flattened_data())
