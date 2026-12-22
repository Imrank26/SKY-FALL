"""Explicit local tasks. No model-generated shell commands."""
from pathlib import Path
import os
import re
import subprocess
import uuid

from PIL import Image, ImageDraw

APPS = {"paint":"mspaint.exe", "microsoft paint":"mspaint.exe", "notepad":"notepad.exe",
        "calculator":"calc.exe", "file explorer":"explorer.exe"}
FOLDERS = {"desktop":0, "documents":5, "pictures":39, "music":13, "videos":14}


# Strip only recognized introductions. Never search arbitrary speech for an
# embedded command, which could be negated or quoted.
INTRO = re.compile(
    r"^(?:(?:hello|hey|hi|so|yeah|yes|well|actually|alright|right|skyfall|skyfold|please|okay|ok|now|let'?s|"
    r"we can|we could|can you hear me|can you|could you|would you|"
    r"help me(?: to)?|try(?: to)?|go ahead and|"
    r"what i (?:want|need)(?: from you)? is(?: (?:for )?you)?(?: to)?|i (?:want|need) you(?: to)?|i'd like you to)"
    r"[\s,.!?]+)+", re.I
)
HOUSE = re.compile(
    r"(?:(?:open|launch|start) (?:(?:a|the|my) )?(?:ms |microsoft )?paint"
    r"(?: app)?[, .]+(?:and )?(?:then )?)?"
    r"(?:start )?(?:make|making|draw|drawing|paint|painting|create|creating) "
    r"(?:me )?(?:a |an )?(?:painting of a )?house(?: painting)?(?: in paint)?", re.I
)


def normalize(text):
    """Remove speech fillers and incomplete repeated openings, never a second instruction."""
    text = INTRO.sub("", text.strip()).rstrip(".!? ")
    text = re.sub(r"[.!?]+\s+(?:(?:hello|hey|hi)[, ]+)?i want you (?:to )?open$", "", text, flags=re.I)
    return re.sub(r"^(open|start|launch)\s*[,;:]\s*", r"\1 ", text, flags=re.I)


_CONFIRM = re.compile(r"(?:(?:yes|yeah|yep|ok|okay|alright|sure|please|now|and|so|well)\b[\s,.!]*)*"
                      r"(?:yes|yeah|yep|sure|go ahead(?: and do it)?|(?:go )?(?:and )?(?:start )?(?:doing|do) it|proceed|correct)"
                      r"(?:[\s,.!]*(?:please|yes|yeah|do it|go ahead))*[\s.!]*", re.I)


def confirms(text):
    """A spoken yes. Checked on the raw words: normalize() drops them as filler."""
    return bool(_CONFIRM.fullmatch(text.strip()))


MINIMIZE = re.compile(
    r"^(?:minimi[sz]e|hide|turn off) (?:this window|the skyfall window|skyfall)"
    r"(?:[, ]+(?:and(?: then)?|then) (.+))?$", re.I
)


def parse(text):
    text = normalize(text)
    if HOUSE.fullmatch(text):
        return "house", None
    m = re.fullmatch(r"(?:open|launch|start) (?:the )?(.+)",text,re.I)
    if m:
        name = m[1].strip('"')
        app = re.sub(r"^(?:my|a|ms) ", "", name.lower())
        if app in APPS:
            return "app", APPS[app]
        folder = re.sub(r"^(?:my |folder )| folder$", "", name, flags=re.I).strip('"')
        if folder.lower() in (*FOLDERS,"downloads","home") or re.match(r"^[a-zA-Z]:[\\/]",folder):
            if any(part.lower().startswith(".env") for part in Path(folder).parts):
                raise ValueError("Excluded path.")
            return "folder",folder
    if re.fullmatch(r"mute (?:a |the |my )?video",text,re.I):
        return "video",None
    match = re.fullmatch(r"trim (?:a |the |my )?video from (\d+) (?:seconds? )?to (\d+)(?: seconds?)?",text,re.I)
    if match:
        a,b = map(int, match.groups())
        if b<=a:
            raise ValueError("End time must be after start time.")
        return "video",(a,b)
    return None


def house(path):
    img=Image.new("RGB",(1800,1200),"#a9e0eb")
    d=ImageDraw.Draw(img)
    def circle(x,y,r,c):
        d.ellipse((x-r,y-r,x+r,y+r),fill=c)
    for y in range(800):
        d.line((0,y,1800,y),fill=(119+y//7,193+y//17,232-y//34))
    circle(1410,210,122,"#ffe4a1")
    for x,y in [(200,240),(990,123),(1500,400)]:
        for i,r in enumerate([53,80,62,39]):
            circle(x+i*60,y-r//2,r,"#fff8e4")
    for x,y,r,c in [(0,1560,1060,"#76b5a5"),(1700,1740,1280,"#559990"),(820,2320,1600,"#a6ca74")]:
        circle(x,y,r,c)
    d.polygon([(815,865),(989,865),(1360,1200),(581,1200)],"#f3ce90")
    for x,y in [(223,820),(1540,870),(1670,765),(350,925)]:
        d.rectangle((x-23,y-320,x+23,y),"#754339")
        for i in range(3):
            d.polygon([(x-140+i*17,y-130-i*106),(x,y-415-i*95),(x+140-i*17,y-130-i*106)],["#185854","#247367","#3f9373"][i])
    d.rectangle((489,529,1311,889),"#ffdeb0")
    d.rectangle((1160,302,1240,468),"#943d32")
    d.rectangle((1143,281,1257,317),"#562f39")
    d.polygon([(420,560),(595,337),(1205,337),(1380,560)],"#ab4435")
    for y in range(369,553,40):
        w=int((y-337)*.78)
        d.line((600-w,y,1200+w,y),"#dc6c46",9)
    d.rectangle((432,554,1368,578),"#613441")
    d.polygon([(683,558),(900,288),(1117,558)],"#fff0c9")
    d.line([(645,572),(900,266),(1155,572)],"#74393a",40,joint="curve")
    circle(900,455,64,"#f3af65")
    circle(900,455,49,"#28526a")
    d.rounded_rectangle((811,625,989,889),radius=80,fill="#235561")
    d.rectangle((811,746,989,889),"#235561")
    circle(954,785,10,"#fbc15e")
    for x in (645,1155):
        d.rectangle((x-91,630,x+91,797),"#ad583e")
        d.rectangle((x-76,645,x+76,782),"#ffba55")
        d.line((x,640,x,785),"#fff3c4",12)
        d.line((x-76,712,x+76,712),"#fff3c4",12)
        d.rectangle((x-102,790,x+102,812),"#653642")
    for x in [440,530,620,700,1100,1190,1280,1370]:
        circle(x,889,69,"#347862")
        for i in range(5):
            circle(x-40+19*i,884-(i*37)%52,10,["#ff945e","#ffe799"][i%2])
    for i in range(92):
        x,y=(i*251)%1800,970+(i*47)%230
        if x<560 or x>1370:
            circle(x,y,8,"#fff3b4")
    img.resize((1200,800),Image.Resampling.LANCZOS).save(path)


def launch(action, cancel=None):
    kind,arg=action
    if kind=="house":
        out=Path.home()/"Skyfall Art"
        out.mkdir(exist_ok=True)
        path=out/("Cottage-"+uuid.uuid4().hex[:10]+".png")
        house(path)
        if cancel is not None and cancel.is_set():
            raise InterruptedError()
        subprocess.Popen(["mspaint.exe",str(path)])
        if cancel is not None:
            from paint_strokes import draw
            if draw(path, cancel):
                return "I drew details on the cottage in Paint. Save it to keep the mouse strokes."
            return "The cottage is saved in Skyfall Art. I couldn't confirm the extra mouse strokes in Paint."
        return "Created a house illustration and launched Paint. Saved in Skyfall Art."
    if kind=="app":
        subprocess.Popen([arg])
        return "Launched "+arg
    if kind=="folder":
        from win32com.shell import shell
        key=arg.lower()
        if key in FOLDERS:
            folder=Path(shell.SHGetFolderPath(0,FOLDERS[key],0,0))
        elif key in ("downloads","home"):
            folder=Path.home()/("Downloads" if key=="downloads" else "")
        else:
            folder=Path(arg)
        if not folder.is_dir():
            raise ValueError("Folder not found.")
        os.startfile(str(folder))
        return "Opened "+folder.name
    raise ValueError("Unsupported local action")


def video_command(source, interval):
    src=Path(source)
    if any(p.lower().startswith(".env") for p in src.parts) or src.suffix.lower() not in (".mp4",".mov",".mkv",".avi",".webm"):
        raise ValueError("Choose a supported video file.")
    out=src.with_name(src.stem+"-skyfall-"+uuid.uuid4().hex[:8]+".mp4")
    args=["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-n"]
    if interval:
        args+=["-ss",str(interval[0])]
    args+=["-i",str(src),"-map","0:v:0"]
    args+=(["-t",str(interval[1]-interval[0]),"-map","0:a:0?","-c:a","aac"] if interval else ["-an"])
    return args+["-c:v","libx264","-pix_fmt","yuv420p","-movflags","+faststart",str(out)]
