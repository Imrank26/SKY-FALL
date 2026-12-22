"""Manual Windows smoke test. Opens a temporary screenshot.txt using the real Talk loop."""
import ctypes
from pathlib import Path
import subprocess
import tempfile
import time
from unittest.mock import patch
import wave

import numpy as np
import win32gui
import companion
import explorer_voice
import skyfall
import voice_control


def run():
    ctypes.windll.user32.SetProcessDPIAware()
    folder = Path(tempfile.mkdtemp(prefix="Skyfall-command-"))
    target = folder / "screenshot.txt"
    target.write_text("Skyfall Windows voice verification", encoding="utf8")
    wav = folder / "command.wav"
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", """
Add-Type -AssemblyName System.Speech
$s=New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SetOutputToWaveFile((Join-Path $pwd 'command.wav'))
$s.Speak('Minimize this window and open a file named screenshot.')
$s.Dispose()
"""],check=True,cwd=folder)
    with wave.open(str(wav)) as f:
        a = np.frombuffer(f.readframes(f.getnframes()),dtype="<i2")/32768.
        heard = voice_control.recognize(np.interp(np.arange(0,len(a),f.getframerate()/16000),
                                                 np.arange(len(a)),a).astype("float32"))
    print("Whisper:", heard,flush=True)
    assert "minimize" in heard.lower() and "open" in heard.lower()
    root=skyfall.tk.Tk()
    app=skyfall.Desktop(root)
    root.update()
    assert root.state()=="normal"
    before=set()
    def windows():
        found=set()
        win32gui.EnumWindows(lambda h,_: found.add(h) if win32gui.GetClassName(h)=="Notepad"
            and "screenshot" in win32gui.GetWindowText(h).lower() else None,None)
        return found
    before=windows()
    actual=explorer_voice.open_path
    def checked(session,p):
        assert p==target
        print("Selected exact temporary file",flush=True)
        return actual(session,p)
    with (patch("explorer_voice.places",return_value={"downloads":folder}),
          patch("explorer_voice.open_path",side_effect=checked) as launched,
          patch("voice_control.listen",side_effect=[heard,"stop listening"]),
          patch("voice_control.respond",side_effect=AssertionError("Unexpected chat")) as remote):
        app.companion.begin(model=companion.groq.SPEC)
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            root.update()
            if app.companion.session is None and windows():
                break
            time.sleep(.03)
        print("Skyfall state:",root.state(),"Notepad title matched:",bool(windows()),
              "Cloud/chat calls:",remote.call_count, "File opens:",launched.call_count,flush=True)
        print(app.log.get("1.0","end"),flush=True)
        assert root.state()=="iconic" and not remote.called and launched.call_count==1
        assert app.companion.session is None
        assert windows() and not before
    app.close()


if __name__=="__main__":
    run()
