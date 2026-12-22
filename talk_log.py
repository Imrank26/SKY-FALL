"""A small local record of what Talk heard and did, for when nothing seems to happen."""
import os
from pathlib import Path
import time
import traceback

PATH = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "Skyfall" / "talk.log"


def write(event, detail=""):
    if "PYTEST_CURRENT_TEST" in os.environ:
        return
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        if PATH.exists() and PATH.stat().st_size > 500_000:
            PATH.unlink()
        with PATH.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}  {event}  {' '.join(str(detail).split())[:300]}\n")
    except OSError:
        pass  # logging must never stop Talk


def error(*exc):
    write("CRASH", " | ".join("".join(traceback.format_exception(*exc)).splitlines()[-6:]))
