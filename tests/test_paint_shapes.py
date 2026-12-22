"""Paint shape tasks must select the actual tool, drag, and verify the pixels."""
import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PIL import Image, ImageDraw

import paint_strokes as paint
from freefall.decide.base import step_done
from freefall.decide.fake import FakeDecider
from live_runner import DrawingDecider


@pytest.mark.parametrize("phrase", [
    "draw a circle",
    "select circle and draw a circle",
    "Draw a circle on a blank page, select the appropriate options from the shapes and draw a circle on the blank page.",
    "Select circle select circle click on the circle and click the blank page and drag it to create a circle",
])
def test_recognizes_spoken_circle_requests(phrase):
    assert paint.shape_request(phrase) == "circle"


@pytest.mark.parametrize("phrase", ["draw a red circle", "do not draw a circle", "draw a circle and a square", "select circle"])
def test_complex_or_non_drawing_requests_stay_with_planner(phrase):
    assert paint.shape_request(phrase) is None


def row(name, role, x, y, w=25, h=25):
    return dict(name=name, role="ControlType." + role, x=x, y=y, w=w, h=h)


def test_shape_tool_prefers_button_inside_list_item():
    assert paint._button([row("Oval", "ListItem", 100, 100), row("Oval", "Button", 105, 101)], "Oval") == (105, 101)


@pytest.mark.parametrize("changed", [False, True])
def test_draw_circle_checks_selected_tool_and_changed_canvas(monkeypatch, changed):
    canvas = row("Using Right arrow tool on Canvas", "Group", 550, 450, 800, 600)
    selected = dict(canvas, name="Using Oval tool on Canvas")
    rows = [row("Oval", "Button", 500, 100), row("Pencil", "Button", 200, 100)]
    context = MagicMock()
    context._query.side_effect = [rows + [canvas], rows + [selected], rows + [selected]]
    hwnd = 42
    cursor = [(150, 150)]
    mouse = []
    monkeypatch.setattr(paint.win32gui, "GetForegroundWindow", lambda: hwnd)
    monkeypatch.setattr(paint.win32gui, "GetWindowText", lambda _hwnd: "Untitled - Paint")
    monkeypatch.setattr(paint.win32gui, "GetWindowRect", lambda _hwnd: (0, 0, 1100, 800))
    monkeypatch.setattr(paint.win32gui, "WindowFromPoint", lambda _pt: hwnd)
    monkeypatch.setattr(paint.win32gui, "GetAncestor", lambda _hwnd, _flag: hwnd)
    monkeypatch.setattr("win32process.GetWindowThreadProcessId", lambda _hwnd: (1, 10))
    monkeypatch.setattr("windows_context._proc_name", lambda _pid: "mspaint.exe")
    monkeypatch.setattr(paint.win32api, "GetAsyncKeyState", lambda _key: 0)
    monkeypatch.setattr(paint.win32api, "GetCursorPos", lambda: cursor[0])
    monkeypatch.setattr(paint.win32api, "SetCursorPos", lambda point: cursor.__setitem__(0, point))
    monkeypatch.setattr(paint.win32api, "mouse_event", lambda event, *_: mouse.append((event, cursor[0])))
    monkeypatch.setattr(paint.win32api, "MonitorFromWindow", lambda *_: 1)
    monkeypatch.setattr(paint.win32api, "GetMonitorInfo", lambda _: {"Monitor": (0, 0, 1100, 800)})
    monkeypatch.setattr(paint.time, "sleep", lambda _: None)

    def grab(box, **_):
        img = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), "white")
        if changed and len(mouse) == 6:
            ImageDraw.Draw(img).ellipse((3, 3, img.width - 4, img.height - 4), outline="black", width=3)
        return img

    monkeypatch.setattr("PIL.ImageGrab.grab", grab)
    ok, message = paint.draw_shape("draw a circle", context)
    assert ok is changed
    assert "Drew a circle" in message if changed else "couldn't verify" in message
    assert mouse[0][1] == (500, 100)
    start, end = mouse[2][1], mouse[3][1]
    assert end[0] - start[0] == end[1] - start[1] == 260
    assert mouse[4][1] == (200, 100)


def test_visual_decider_cannot_report_drawing_done_after_toolbar_click():
    timings = [SimpleNamespace(command="click 550 105", extra={"verdict": "allow"})]
    verifier = DrawingDecider(FakeDecider({"step_done": 1}), lambda: timings)
    question = step_done()
    assert asyncio.run(verifier.decide([question]))[0].probability == 0
    timings.append(SimpleNamespace(command="drag 300 300 500 500", extra={"verdict": "allow", "error": "failed"}))
    assert asyncio.run(verifier.decide([question]))[0].probability == 0
    timings.append(SimpleNamespace(command="drag 300 300 500 500", extra={"verdict": "allow"}))
    assert asyncio.run(verifier.decide([question]))[0].probability == 1
