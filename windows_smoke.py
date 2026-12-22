import queue
import subprocess as sp
import threading
import time
import uuid
import win32gui
from companion import Session, windows

MODEL = "ollama:gemma4:e2b"


def run(*args, test=False):
    s = Session()
    t = threading.Thread(target=s.run, args=(MODEL, *args), kwargs=dict(test=test), daemon=True)
    t.start()
    events = []
    try:
        while True:
            name, data = s.events.get(timeout=140)
            print(name, data, flush=True)
            events.append((name, data))
            if name == "Error":
                raise RuntimeError(data)
            if name == "Approve":
                assert data["action"] == "invoke" and data["name"] == "Test button"
                s.reply.put(True)
            if name == "End":
                return events
    finally:
        s.stop()


def fixture():
    title = "SkyTest" + uuid.uuid4().hex[:10]
    script = """
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object Windows.Forms.Form
$f.Text = 'TITLE'
$b = New-Object Windows.Forms.Button
$b.Text = 'Test button'
$b.Width = 120
$b.Add_Click({$f.Text = 'TITLE done'})
$f.Controls.Add($b)
$edit = New-Object Windows.Forms.TextBox
$edit.Top = 50
$edit.AccessibleName = "Message"
$edit.Add_TextChanged({$f.Text = "TITLE " + $edit.Text})
$f.Controls.Add($edit)
$f.ShowDialog()
""".replace("TITLE", title)
    p = sp.Popen(["powershell.exe", "-NoProfile", "-Command", script], creationflags=sp.CREATE_NO_WINDOW)
    for _ in range(100):
        for item in windows().values():
            if item[1:] == (p.pid, title):
                return p, item
        time.sleep(.1)
    p.terminate()
    raise RuntimeError("Fixture unavailable")


def edit_test(target, cancel=False):
    from companion import BRIDGE
    with sp.Popen([str(BRIDGE), "window", str(target[0]), str(target[1])],
                  stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE, text=True,
                  encoding="utf8", creationflags=sp.CREATE_NO_WINDOW) as p:
        session = Session()
        session.proc = p
        rows = session.exchange(target[2], plain=True)
        field = next(row for row in rows if row["edit"] and row["name"] == "Message")
        if cancel:
            p.stdin.close()
            return
        session.exchange(dict(id=str(field["id"]), action="edit", name=field["name"],
                              role=field["role"], text="verified"))


if __name__ == "__main__":
    a, target = fixture()
    try:
        b, other = fixture()
        try:
            print(target,other,flush=True)
            run(target, "Click the Test button")
            time.sleep(.5)
            print(a.poll(),b.poll(),win32gui.GetWindowText(target[0]),win32gui.GetWindowText(other[0]),flush=True)
            assert win32gui.GetWindowText(target[0]) == target[2]+" done"
            assert win32gui.GetWindowText(other[0]) == other[2]
            print("Window isolation passed")
            updated = (*target[:2], target[2]+" done")
            for _ in range(3):
                edit_test(updated, cancel=True)
                assert win32gui.GetWindowText(target[0]) == updated[2]
                assert win32gui.GetWindowText(other[0]) == other[2]
            edit_test(updated)
            time.sleep(.3)
            assert win32gui.GetWindowText(target[0]) == target[2]+" verified"
            assert win32gui.GetWindowText(other[0]) == other[2]
            try:
                edit_test(updated)
            except RuntimeError as e:
                assert "Window changed" in str(e)
            else:
                raise AssertionError("Stale target accepted")
            print("Edit, cancel and stale-window checks passed")
        finally:
            b.terminate()
    finally:
        a.terminate()
    events = run(test=True)
    assert sum(name == "Speaking" and len(text)>12 for name,text in events)==2
    print("Two speech turns passed")


