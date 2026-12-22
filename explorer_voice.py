"""Local Windows Explorer navigation. No cloud requests or file-content indexing."""
from collections import deque
import json
import os
from pathlib import Path
import re
import subprocess
import time

import pythoncom
import pywintypes
import win32api
import win32gui
from win32com.client import dynamic
from win32com.shell import shell, shellcon

import desktop_tasks

BRIDGE = Path(__file__).parent / ".win" / "SkyBridge.exe"
ORDINAL = {"first":1,"one":1,"second":2,"two":2,"third":3,"three":3,"fourth":4,"four":4,
           "fifth":5,"five":5,"six":6,"sixth":6,"seven":7,"seventh":7,"eight":8,"eighth":8}
SAFE = set(".txt .md .pdf .docx .xlsx .pptx .csv .png .jpg .jpeg .bmp .gif .webp .mp4 .mov .mkv .wav .mp3 .avi .webm .flac .m4a".split())
SKIP = {"appdata","node_modules","windows","program files","program files (x86)","programdata",
        "system volume information","venv","__pycache__"}
OPEN = re.compile(r"^(open|find(?: and open)?|look for|show me|go (?:to|into|inside)|enter folder|navigate to|double[- ]click(?: on)?)\s+(.+)$",re.I)
LIST = re.compile(r"(?:list|show|read|what(?:'s| is| are)?)(?: me)?(?: the| all| my)? (files|folders|items|contents|inside|in here)(?: (?:here|in here|inside|in this folder|this folder))?$",re.I)


def places():
    result = {"home":Path.home()}
    for name, ident in desktop_tasks.FOLDERS.items():
        try:
            result[name] = Path(shell.SHGetFolderPath(0,ident,0,0))
        except pythoncom.com_error:
            pass
    try:
        result["downloads"]=Path(shell.SHGetKnownFolderPath(shellcon.FOLDERID_Downloads,0,None))
    except (AttributeError,pythoncom.com_error):
        result["downloads"]=Path.home()/"Downloads"
    return result


def forbidden(text):
    return bool(re.search(r"\.env|\bdot\s+env\b|\bdot e n v\b",str(text),re.I))


def eligible(path):
    if forbidden(path) or not path.is_absolute() or path.drive.startswith("\\\\"):
        return False
    if any(":" in part or part==".." for part in path.parts[1:]):
        return False
    return not any(p.is_symlink() or p.is_junction() for p in (path,*path.parents))


def words(name):
    return re.sub(r"[\W_]+","",name.casefold())


def clean(name):
    name=re.sub(r"^(?:(?:the|my|a|file|folder|directory|called|named(?: as)?) )+","",name,flags=re.I)
    name=re.sub(r" (?:folder|file|directory)$","",name,flags=re.I).strip(' "')
    return re.sub(r"\s+dot\s+(?=[a-z0-9]{1,6}$)",".",name,flags=re.I)


def directory_items(folder):
    try:
        with os.scandir(folder) as entries:
            for item in entries:
                if item.name.startswith((".","$")) or forbidden(item.name):
                    continue
                try:
                    if not item.is_symlink() and not item.is_junction():
                        yield Path(item.path)
                except OSError:
                    continue
    except OSError:
        return


def selected(window, path):
    items=window.Document.SelectedItems()
    return items.Count==1 and Path(items.Item(0).Path)==path


def hit(hwnd,path):
    run=subprocess.run([str(BRIDGE),"item",str(hwnd)],input=json.dumps([path.name,path.stem])+"\n",
        text=True,encoding="utf8",capture_output=True,timeout=3,creationflags=subprocess.CREATE_NO_WINDOW)
    return json.loads(run.stdout) if run.returncode==0 else None


def pointer_open(session,path):
    """Return False only before pointer movement. Never retry after user intervention."""
    from voice_control import glide
    if path.parent==path:
        return False
    shell.SHOpenFolderAndSelectItems(shell.SHILCreateFromPath(str(path),0)[0],[],0)
    windows=dynamic.Dispatch("Shell.Application").Windows()
    for _ in range(14):
        if session.cancel.wait(.12):
            raise InterruptedError()
        hwnd=win32gui.GetForegroundWindow()
        if not hwnd or win32gui.GetClassName(hwnd)!="CabinetWClass":
            continue
        for i in range(windows.Count):
            window=windows.Item(i)
            if window is None or int(window.HWND)!=hwnd or not selected(window,path):
                continue
            coords=hit(hwnd,path)
            if not coords:
                return False
            pos=tuple(coords)
            def valid():
                return (not session.cancel.is_set() and win32gui.GetForegroundWindow()==hwnd
                        and win32gui.GetAncestor(win32gui.WindowFromPoint(pos),2)==hwnd
                        and selected(window,path))
            if not valid() or not glide(session,pos) or not valid() or hit(hwnd,path)!=coords:
                raise InterruptedError()
            if (not valid() or win32api.GetCursorPos()!=pos or
                    any(win32api.GetAsyncKeyState(k)<0 for k in (1,2,16,17,18,27))):
                raise InterruptedError()
            double=shell.SHGetSettings(shellcon.SSF_DOUBLECLICKINWEBVIEW)["fDoubleClickInWebView"]
            # Text documents go to Notepad explicitly to avoid the first-run
            # Open With dialog. A single click selects in double-click mode.
            count = int(double) if path.suffix.lower()==".txt" and path.is_file() else (2 if double else 1)
            for click in range(count):
                if click and (session.cancel.wait(.065) or not valid() or win32api.GetCursorPos()!=pos):
                    raise InterruptedError()
                win32api.mouse_event(2,0,0)
                win32api.mouse_event(4,0,0)
            return count == (2 if double else 1)
    return False


def open_path(session,path):
    if not eligible(path) or not path.exists():
        raise ValueError("That path isn't available.")
    folder=path.is_dir()
    if not folder and path.suffix.casefold() not in SAFE:
        session.events.put(("Review",f"Opening this file may run code. Open it with Windows?\n\n{path}"))
        if not session.reply.get(timeout=90):
            return False
    if session.cancel.is_set():
        raise InterruptedError()
    pythoncom.CoInitialize()
    try:
        try:
            if pointer_open(session,path):
                return True
        except InterruptedError:
            raise
        except (pythoncom.com_error, pywintypes.error, OSError, AttributeError, TypeError, ValueError, subprocess.TimeoutExpired):
            pass
    finally:
        pythoncom.CoUninitialize()
    if session.cancel.is_set() or not eligible(path):
        raise InterruptedError()
    if not folder and path.suffix.lower()==".txt":
        subprocess.Popen([str(Path(os.environ["SystemRoot"])/"System32"/"notepad.exe"),str(path)])
    else:
        os.startfile(str(path))
    return True


class Navigator:
    def __init__(self, session, roots=None):
        self.session=session
        self.roots=places() if roots is None else roots
        self.current=None
        self.history=[]
        self.choices=[]
        self.page=0
        self.expires=0

    def listing(self):
        options=self.choices[self.page:self.page+5]
        self.expires=time.monotonic()+90
        lines=[]
        for i,p in enumerate(options,1):
            duplicate=sum(q.name.casefold()==p.name.casefold() for q in self.choices)>1
            label=p.name+(" in "+str(p.parent) if duplicate else "")
            lines.append(f"{i}. {label}")
        tail=" Say next page for more." if self.page+5<len(self.choices) else ""
        return "Choose by number. "+"; ".join(lines)+tail

    def choose(self,paths,always_list=False,back=False):
        unique=list(dict.fromkeys(paths))
        self.choices=[]
        if not unique:
            return "No matches here. Try a more specific name or a full path."
        if len(unique)>1 or always_list:
            self.choices=unique
            self.page=0
            return self.listing()
        path=unique[0]
        if not open_path(self.session,path):
            return "Cancelled."
        directory=path if path.is_dir() else path.parent
        if back:
            self.history.pop()
        elif self.current and directory!=self.current:
            self.history.append(self.current)
        self.current=directory
        return "Opened "+(path.name or str(path))+"."

    def search(self,query,scope,kind):
        # Direct children of the active location first. Broader lookup is bounded.
        start=[scope] if scope else list(dict.fromkeys(self.roots.values()))
        if not scope and self.current:
            start.insert(0,self.current)
        todo=deque((p,0) for p in start if eligible(p))
        seen=set()
        exact,partial=[],[]
        needle=words(query)
        if not needle:
            return []
        deadline=time.monotonic()+4
        count=0
        while todo and time.monotonic()<deadline and count<30000:
            folder,depth=todo.popleft()
            if folder in seen:
                continue
            seen.add(folder)
            for p in directory_items(folder):
                if self.session.cancel.is_set():
                    raise InterruptedError()
                count+=1
                if count>30000 or time.monotonic()>=deadline:
                    break
                isdir=p.is_dir()
                if isdir and depth<6 and p.name.lower() not in SKIP:
                    todo.append((p,depth+1))
                if (kind=="folder" and not isdir) or (kind=="file" and isdir):
                    continue
                name=words(p.name)
                if needle==name or (not isdir and needle==words(p.stem)):
                    exact.append(p)
                elif len(needle)>=3 and needle in name and len(partial)<100:
                    partial.append(p)
            if exact and (folder==scope or folder==self.current):
                break
        return exact or partial

    def handle(self,heard,files_only=False):
        try:
            return self._handle(heard,files_only)
        except InterruptedError:
            return "Navigation stopped."
        except (ValueError,OSError,pythoncom.com_error,pywintypes.error):
            return "I couldn't open that location. Check the path and Windows permissions."

    def _handle(self,heard,files_only):
        text=desktop_tasks.normalize(heard)
        low=text.casefold()
        if forbidden(text):
            return "That path is excluded."
        if low in ("cancel","never mind","stop"):
            self.choices=[]
            return None
        if self.choices and time.monotonic()<self.expires and low in ("open it","go inside it","go inside","open that"):
            if len(self.choices)==1:
                return self.choose(self.choices)
            return self.listing()
        if self.choices and time.monotonic()<self.expires:
            if low in ("next","next page","more","previous page"):
                self.page=max(0,min((len(self.choices)-1)//5*5,self.page+(-5 if low=="previous page" else 5)))
                return self.listing()
            pick=re.fullmatch(r"(?:(?:open|choose|select|the|number|option) )*(\w+)(?: one)?",low)
            if pick:
                n=ORDINAL.get(pick[1],int(pick[1]) if pick[1].isdecimal() else 0)
                if n:
                    if n>5 or self.page+n>len(self.choices):
                        return "Choose a number on this page."
                    return self.choose([self.choices[self.page+n-1]])
        if low in ("go back","back","previous folder"):
            return self.choose([self.history[-1]],back=True) if self.history else "No previous folder."
        if low in ("go up","up one level","parent folder","go up one level"):
            return self.choose([self.current.parent]) if self.current else "Open a folder first."
        if low in ("where am i","current folder"):
            return str(self.current) if self.current else "Open a folder first."
        listing=LIST.fullmatch(text)
        if listing:
            if not self.current:
                return "Open a folder first."
            kind=listing[1].lower()
            items=[p for p in directory_items(self.current) if
                   (kind not in ("folders","files") or p.is_dir()==(kind=="folders"))]
            return self.choose(sorted(items,key=lambda p:p.name.casefold()),always_list=True)
        match=OPEN.fullmatch(text)
        if not match:
            return None
        if match[1].lower().startswith("double") and not files_only and not self.current:
            return None
        raw=match[2]
        if re.search(r"\band (?:then )?(?:open|go (?:inside|into)|enter)\s+\S",raw,re.I):
            first,second=re.split(r"\band (?:then )?(?:open|go (?:inside|into)|enter)\s+",raw,maxsplit=1,flags=re.I)
            first=clean(first.strip(" ,"))
            raw=second+" in "+first
        if re.search(r"\b(?:don't|cancel|instead|do not|never mind)\b",raw,re.I):
            return "Cancelled."
        if re.search(r"\band\b",raw,re.I) and not files_only:
            return None
        kind="folder" if re.search(r"\b(folder|directory)\b",raw,re.I) or ((files_only or self.current) and low.startswith(("go ","enter folder"))) else (
            "file" if re.search(r"\bfile\b",raw,re.I) else "")
        name=clean(raw)
        if self.current and name.lower() in ("it","there","that","this folder"):
            return "Say list files or list folders, then choose a number."
        drive=re.fullmatch(r"drive ([a-z])|([a-z])(?: drive|:)",name,re.I)
        if drive:
            return self.choose([Path((drive[1] or drive[2])+":/")])
        if re.match(r"^[a-z]:[\\/]",name,re.I):
            return self.choose([Path(name)])
        if name.lower() in self.roots:
            return self.choose([self.roots[name.lower()]])
        if not kind and name.lower() in desktop_tasks.APPS:
            return None
        if (not files_only and not self.current and not kind and
                not re.search(r"\b(?:in|from|inside|under|on)\b|\b(?:dot|pdf|docx?|xlsx?|txt|csv|png|jpg|jpeg|mp4|mkv|mov|zip)\b", raw, re.I)):
            return None
        scope=None
        drive_scope=re.search(r" (?:on|in|from|inside|under) (?:the )?(?:drive )?([a-z])(?: drive|:)?$",name,re.I)
        if drive_scope:
            scope=Path(drive_scope[1]+":/")
            name=clean(name[:drive_scope.start()])
        for key,folder in self.roots.items():
            suffix=re.search(r" (?:in|from|under|inside) (?:my |the )?"+re.escape(key)+"$",name,re.I)
            if suffix:
                name=clean(name[:suffix.start()])
                scope=folder
                break
        # "Open report in project alpha" and "open project alpha and then open report".
        nested=re.fullmatch(r"(.+?) (?:in|from|inside|under) (.+)",name,re.I)
        if nested:
            parent=clean(nested[2])
            candidates=[p for p in self.search(parent,scope,"folder") if words(p.name)==words(parent)]
            if len(candidates)>1:
                return self.choose(candidates,always_list=True)
            if candidates:
                scope=candidates[0]
                name=clean(nested[1])
                if match[1].lower().startswith("go "):
                    kind=""
        latest=re.fullmatch(r"(?:latest|newest|most recent)(?: (\w+))?",name,re.I)
        if latest:
            folder=scope or self.current
            if not folder:
                return "Open the containing folder first."
            ext=(latest[1] or "").lower()
            matches=[p for p in directory_items(folder) if p.is_file() and
                     (not ext or p.suffix.lower()=="."+ext)]
            if not matches:
                return "No matching files here."
            return self.choose([max(matches,key=lambda p:p.stat().st_mtime)])
        self.session.events.put(("Finding","Looking for "+name))
        hits=self.search(name,scope,kind)
        if not hits and not files_only and not kind and not scope and match[1].lower()=="open":
            return None
        if match[1].lower() in ("find","look for","show me"):
            return self.choose(hits,always_list=True)
        return self.choose(hits,always_list=bool(hits and words(name) not in (words(hits[0].name),words(hits[0].stem))))
