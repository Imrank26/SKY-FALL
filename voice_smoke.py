import base64
import ctypes
import io
import subprocess
import time
from pathlib import Path

import win32api
import win32gui
from PIL import ImageGrab
from companion import Session, chat
from voice_control import respond, recognize
from windows_smoke import fixture

ctypes.windll.user32.SetProcessDPIAware()
wav = Path(".win/voice-check.wav").resolve()
subprocess.run(["powershell.exe","-NoProfile","-Command", """
Add-Type -AssemblyName System.Speech
$s=New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SetOutputToWaveFile((Join-Path $pwd '.win/voice-check.wav'))
$s.Speak('Click the test button.')
$s.Dispose()
"""],check=True)
import wave, numpy as np
with wave.open(str(wav)) as f:
    a=np.frombuffer(f.readframes(f.getnframes()),dtype="<i2")/32768.
    heard=recognize(np.interp(np.arange(0,len(a),f.getframerate()/16000),np.arange(len(a)),a).astype("float32"))
print("Whisper", heard, flush=True)
assert "test button" in heard.lower()
proc, (hwnd,pid,title) = fixture()
origin=win32api.GetCursorPos()
try:
    win32gui.SetWindowPos(hwnd,-1,200,200,360,250,0)
    time.sleep(.6)
    def capture():
        l,t,r,b=win32gui.GetWindowRect(hwnd)
        buf=io.BytesIO()
        ImageGrab.grab((l,t,r,b)).save(buf,"PNG")
        return dict(left=l,top=t,width=r-l,height=b-t),base64.b64encode(buf.getvalue()).decode()
    s=Session()
    def review(timeout):
        print(list(s.events.queue),flush=True)
        pos=win32api.GetCursorPos()
        print("Pointer",pos,flush=True)
        assert (
            win32gui.GetAncestor(win32gui.WindowFromPoint(pos),2)==hwnd and
            0<=win32gui.ScreenToClient(hwnd,pos)[0]<120 and 0<=win32gui.ScreenToClient(hwnd,pos)[1]<23)
        assert s.events.queue[-1][1].splitlines()[2].startswith("CLICK")
        return True
    s.reply.get=review
    print(respond(s,"ollama:gemma4:e2b",[],heard,chat,capture))
    time.sleep(.3)
    assert win32gui.GetWindowText(hwnd)==title+" done"
    print("Voice click passed")
    answer=respond(s,"ollama:gemma4:e2b",[],"Read the text on the visible button.",chat,capture)
    print(answer)
    assert "test" in answer.lower()
finally:
    proc.terminate()
    win32api.SetCursorPos(origin)




