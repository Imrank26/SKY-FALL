"""Replay a compact provider reply on a disposable Windows button."""
import ctypes
import time
from unittest.mock import patch
import httpx
import win32gui
import win32api
from companion import Session, groq
from windows_smoke import fixture
from voice_control import respond


def run():
    ctypes.windll.user32.SetProcessDPIAware()
    proc,(hwnd,_,title)=fixture()
    original=win32api.GetCursorPos()
    try:
        win32gui.SetWindowPos(hwnd,-1,240,240,400,300,0)
        time.sleep(.5)
        x,y=win32gui.ClientToScreen(hwnd,(60,11))
        def frame():
            return dict(left=x-143,top=y-75,width=200,height=200),"mock"
        def review(timeout):
            pos=win32api.GetCursorPos()
            if pos!=(x,y) or win32gui.GetAncestor(win32gui.WindowFromPoint(pos),2)!=hwnd:
                raise AssertionError("Wrong target")
            return True
        session=Session()
        session.reply.get=review
        session.cloud_key="dummy"
        with patch("voice_control.named_point",return_value=None), patch.object(httpx.Client,"post") as post:
            post.return_value=httpx.Response(200,request=httpx.Request("POST",groq.URL),
                json={"choices":[{"finish_reason":"stop","message":{"content":"click [713, 375]"}}]})
            answer=respond(session,groq.SPEC,[],"click the test button",session.route,frame)
            print(answer,flush=True)
            assert answer=="Clicked." and post.call_count==1
        time.sleep(.35)
        assert win32gui.GetWindowText(hwnd)==title+" done"
        print("Verified real button activation.")
    finally:
        win32api.SetCursorPos(original)
        proc.terminate()


if __name__=="__main__":
    run()
