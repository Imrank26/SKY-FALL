"""Per-user OpenRouter credentials for the Windows desktop client."""
import tkinter as tk
from tkinter import simpledialog, ttk

import win32cred
from pywintypes import error as CredentialError

TARGET = "Skyfall/OpenRouter"
GROQ_TARGET = "Skyfall/Groq"
NVIDIA_TARGET = "Skyfall/Nvidia"


def load(target=TARGET):
    try:
        entry = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC, 0)
    except CredentialError as exc:
        if exc.winerror == 1168:  # ERROR_NOT_FOUND
            return ""
        raise
    blob = entry["CredentialBlob"]
    return blob if isinstance(blob, str) else blob.decode("utf-16-le")


def save(key, target=TARGET):
    win32cred.CredWrite(dict(Type=win32cred.CRED_TYPE_GENERIC, TargetName=target,
                            UserName="Skyfall", CredentialBlob=key,
                            Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)


def forget(target=TARGET):
    try:
        win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)
    except CredentialError as exc:
        if exc.winerror != 1168:
            raise


class KeyDialog(simpledialog.Dialog):
    def body(self, frame):
        ttk.Label(frame, text=f"Enter your {self.title()} API key").pack(anchor="w")
        self.entry = ttk.Entry(frame, width=47, show="*")
        self.entry.pack(fill="x", pady=8)
        self.remember = tk.BooleanVar(self, value=True)
        ttk.Checkbutton(frame, text="Remember on this PC using Windows Credential Manager",
                        variable=self.remember).pack(anchor="w")
        ttk.Label(frame, text="Leave blank for local Gemma. Custom models may cost money.").pack(pady=5)
        return self.entry

    def apply(self):
        self.result = self.entry.get().strip(), self.remember.get()

