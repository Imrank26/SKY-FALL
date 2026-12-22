"""Windows desktop entry point. Demo never initializes a capture or input device."""
import asyncio
import json
import os
from tkinter import simpledialog, filedialog
import desktop_tasks
import intents
import talk_log
from sky_cursor import COLORS, STYLES, SkyCursor
import router_keys
from freefall.providers.groq import SPEC, LOCAL, ROUTER, NVIDIA
from freefall.providers.groq import INKLING, GLM_FLASH, MINIMAX_FLASH
import ctypes
from pathlib import Path
import subprocess as sp
import sys
import tkinter as tk
from tkinter import ttk, messagebox

ROOT = Path(__file__).resolve().parent
PY = str(Path(sys.executable).with_name("python.exe"))
NVIDIA_FREE = "openrouter:nvidia/nemotron-3.5-super-vl:free"
PREF_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "Skyfall"
MODEL_PREF = PREF_DIR / "hybrid-model.txt"
HYBRID = "Hybrid · NVIDIA + free OpenRouter + local Gemma"
CURSOR_PREF = PREF_DIR / "cursor.txt"
OPTIONS = PREF_DIR / "options.json"
TALK_OK = PREF_DIR / "talk_ok.txt"
async def demo():
    from freefall.act.backend import make_input_backend
    from freefall.act.executor import Executor
    from freefall.clock import SessionClock
    from freefall.commands import parse_line
    from freefall.providers.fake import DEMO_SCRIPT
    from freefall.types import Frame, DisplayGeometry

    executor = Executor(make_input_backend(False), SessionClock())
    frame = Frame(b"", 1280, 720, 0, display=DisplayGeometry(1, 0, 0, 1280, 720, 1))
    for line in DEMO_SCRIPT.splitlines():
        cmd = parse_line(line, width=1280, height=720)
        result = await executor.execute(cmd, frame)
        if result.error or result.injected:
            raise RuntimeError(result.error or "Unexpected live input")
        print(line, flush=True)
        await asyncio.sleep(.25)


def command(model, task, fps, live, auto_live=False):
    if not task.strip() or ":" not in model or not model.split(":", 1)[1].strip():
        raise ValueError("Enter a task and a provider:model name.")
    effective_fps = 6 if (live and auto_live) else fps
    args = [PY, "-X", "utf8", "-u", "-m", "freefall", "run", "--provider=" + model,
            "--text=" + task, "--decider", "local", "--fps", str(effective_fps),
            "--live" if live else "--dry-run"]
    if live and auto_live:
        args.extend(["--yes-live", "--no-confirm", "--max-turns", "15"])
    return args


class Desktop:
    job = None
    consent_file = TALK_OK
    options_file = OPTIONS

    def __init__(self, root):
        self.root = root
        menu = tk.Menu(root)
        settings = tk.Menu(menu, tearoff=False)
        settings.add_command(label="Set NVIDIA key for Hybrid", command=self.set_hybrid_key)
        settings.add_command(label="Forget NVIDIA key", command=self.forget_nvidia_key)
        settings.add_command(label="Forget OpenRouter key", command=self.forget_router_key)
        settings.add_command(label="Forget Groq key", command=self.forget_groq_key)
        try:
            style, color = CURSOR_PREF.read_text(encoding="utf-8").split()
        except (OSError, ValueError):
            style, color = "Arrow", "Mint"
        self.cursor = SkyCursor(root, style, color)
        self.cursor_style = tk.StringVar(root, self.cursor.style)
        self.cursor_color = tk.StringVar(root, self.cursor.color)
        looks = tk.Menu(menu, tearoff=False)
        for value in STYLES:
            looks.add_radiobutton(label=value, value=value, variable=self.cursor_style, command=self.set_cursor)
        looks.add_separator()
        for value in COLORS:
            looks.add_radiobutton(label=value, value=value, variable=self.cursor_color, command=self.set_cursor)
        menu.add_cascade(label="Cursor", menu=looks)
        settings.add_separator()
        settings.add_command(label="Ask again before Talk", command=self.forget_talk_ok)
        menu.add_cascade(label="Settings", menu=settings)
        root.configure(menu=menu)
        root.title("Skyfall")
        bg, fg, mint, box, dim = "#101821", "#eef4fa", "#83ebcf", "#1b2937", "#93a6ba"
        root.configure(bg=bg, padx=24, pady=18)
        root.minsize(460, 0)
        root.option_add("*Font", "{Segoe UI} 11")

        def button(parent, title, callback, primary=False):
            b = tk.Button(parent, text=title, command=callback, relief="flat",
                          bg=mint if primary else "#283849", fg=bg if primary else fg,
                          padx=14, pady=5, cursor="hand2")
            b.pack(side="left", padx=(0, 8))
            return b

        def small(parent, title):
            tk.Label(parent, text=title, fg=dim, bg=bg, font=("Segoe UI", 9)).pack(anchor="w", pady=(10, 2))

        self.status = tk.Label(root, text="Ready", fg=mint, bg=bg, font=("Segoe UI", 10, "bold"))
        self.status.pack(anchor="w")
        self.talk_button = tk.Button(root, text="Start talking", relief="flat", bg=mint, fg=bg, cursor="hand2",
                                     activebackground="#a9f5df", font=("Segoe UI", 18, "bold"), pady=14,
                                     command=lambda: self.companion.switch())
        self.talk_button.pack(fill="x", pady=(8, 2))
        self.main_options = tk.Frame(root, bg=bg)
        self.main_options.pack(fill="x")

        small(root, "Or type what you want, then press Enter")
        entry = tk.Frame(root, bg=bg)
        entry.pack(fill="x")
        go = tk.Button(entry, text="Do it", command=self.run_typed, relief="flat", bg="#283849", fg=fg,
                       padx=18, cursor="hand2")
        go.pack(side="right", fill="y", padx=(8, 0))
        self.task = tk.Text(entry, height=2, width=40, bg=box, fg=fg, insertbackground=mint,
                            relief="flat", padx=10, pady=8, wrap="word")
        self.task.pack(side="left", expand=True, fill="x")
        self.task.bind("<Return>", lambda e: (self.run_typed(), "break")[1])
        self.task.focus_set()

        self.log = tk.Text(root, bg="#0b1119", fg=fg, font=("Segoe UI", 10), height=7, width=46,
                           relief="flat", padx=12, pady=10, wrap="word")
        self.log.pack(fill="both", expand=True, pady=(12, 0))

        self.more_button = tk.Button(root, text="More options  \u25be", command=self.toggle_more, relief="flat",
                                     bg=bg, fg=dim, activebackground=bg, activeforeground=fg, bd=0,
                                     cursor="hand2", font=("Segoe UI", 10))
        self.more_button.pack(anchor="w", pady=(10, 0))
        self.advanced = tk.Frame(root, bg=bg)

        small(self.advanced, "AI model and screen capture speed")
        row = tk.Frame(self.advanced, bg=bg)
        row.pack(fill="x")
        models = [HYBRID, LOCAL, MINIMAX_FLASH, GLM_FLASH, INKLING, NVIDIA, NVIDIA_FREE, ROUTER, SPEC, "openai:gpt-4.1",
                  "gemini:gemini-2.5-flash", "anthropic:claude-sonnet-4-5"]
        self.model = ttk.Combobox(row, values=models)
        self.groq_key = os.getenv("GROQ_API_KEY", "").strip()
        self.router_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        self.nvidia_key = os.getenv("NVIDIA_API_KEY", "").strip()
        if not self.nvidia_key:
            try:
                self.nvidia_key = router_keys.load(router_keys.NVIDIA_TARGET)
            except (router_keys.CredentialError, UnicodeError):
                pass
        if not self.router_key:
            try:
                self.router_key = router_keys.load()
            except (router_keys.CredentialError, UnicodeError):
                pass
        if not self.groq_key:
            try:
                self.groq_key = router_keys.load(router_keys.GROQ_TARGET)
            except (router_keys.CredentialError, UnicodeError):
                pass
        saved_model = ""
        try:
            saved_model = MODEL_PREF.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        if saved_model == "Hybrid · Free OpenRouter + local Gemma":
            self.model.set(HYBRID)
        elif saved_model == "nvidia:nvidia/nemotron-nano-12b-v2-vl":
            saved_model = NVIDIA
            self.model.set(saved_model)
            self._save_model_pref()
        elif saved_model:
            self.model.set(saved_model)
        else:
            self.model.current(0)
        self.model.bind("<<ComboboxSelected>>", lambda _e: self._save_model_pref())
        self.model.pack(side="left", expand=True, fill="x")
        self.rate = ttk.Combobox(row, values=["2 fps", "4 fps", "6 fps"], state="readonly", width=10)
        self.rate.current(0)
        self.rate.pack(side="right", padx=(12, 0))
        small(self.advanced, "Other ways to run the typed request")
        actions = tk.Frame(self.advanced, bg=bg)
        actions.pack(fill="x")
        self.buttons = [go] + [button(actions, title, lambda k=k: self.start(k))
                               for k, title in [("Preview", "Practice run"), ("Live", "With console"),
                                                ("Voice", "Dictate"), ("Demo", "Demo")]]
        self.show("Press Start talking, then try saying:\n"
                  "   \u201cOpen Chrome\u201d\n"
                  "   \u201cPlay a Justin Bieber song\u201d\n"
                  "   \u201cScroll down\u201d\n"
                  "   \u201cMinimize this window\u201d\n"
                  "Press Esc twice to stop.")
        from companion import Companion
        self.companion = Companion(self, button)
        self.load_options()
        root.protocol("WM_DELETE_WINDOW", self.close)

    def forget_talk_ok(self):
        try:
            self.consent_file.unlink(missing_ok=True)
        except OSError:
            messagebox.showerror("Talk", "Windows could not reset the setting.")
            return
        self.show("Skyfall will ask again the next time you click Talk.")

    def set_cursor(self):
        self.cursor.style, self.cursor.color = self.cursor_style.get(), self.cursor_color.get()
        try:
            PREF_DIR.mkdir(parents=True, exist_ok=True)
            CURSOR_PREF.write_text(f"{self.cursor.style} {self.cursor.color}", encoding="utf-8")
        except OSError:
            pass
        if not self.companion.session and not (self.job and self.job.poll() is None):
            self.cursor.show("Ready", "This is how I'll look", seconds=3)

    def toggle_more(self):
        if self.advanced.winfo_manager():
            self.advanced.pack_forget()
            self.log.configure(height=7)
            self.more_button.configure(text="More options  \u25be")
        else:
            self.log.configure(height=2)  # keep the whole window on a small screen
            self.advanced.pack(fill="x")
            self.more_button.configure(text="Fewer options  \u25b4")

    def load_options(self):
        """The checkboxes keep their setting between launches."""
        choices = {"hands_free": self.companion.auto_mouse, "instant": self.companion.instant,
                   "wake": self.companion.wake}
        try:
            saved = json.loads(self.options_file.read_text(encoding="utf-8"))
            for name, var in choices.items():
                if isinstance(saved.get(name), bool):
                    var.set(saved[name])
        except (OSError, ValueError, AttributeError):
            pass

        def save(*_):
            try:
                self.options_file.parent.mkdir(parents=True, exist_ok=True)
                self.options_file.write_text(json.dumps({n: v.get() for n, v in choices.items()}), encoding="utf-8")
            except OSError:
                pass

        for var in choices.values():
            var.trace_add("write", save)

    def agreed(self, key, question):
        """Ask once per destination, then remember the OK."""
        try:
            known = self.consent_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            known = []
        if key in known:
            return True
        if not messagebox.askokcancel("Skyfall", question):
            return False
        try:
            self.consent_file.parent.mkdir(parents=True, exist_ok=True)
            self.consent_file.write_text("\n".join([*known, key]), encoding="utf-8")
        except OSError:
            pass
        return True

    def run_typed(self):
        """Do it: the typed request runs the same way a spoken one does."""
        task = self.task.get("1.0", "end-1c").strip()
        if not task:
            self.show("Type what you want first, for example: open Chrome")
            return
        if self.companion.session or (self.job and self.job.poll() is None):
            return
        if not self.companion.auto_mouse.get():
            self.start("Live")
            return
        if intents.risky(task) and not messagebox.askyesno(
                "Skyfall", "This can delete, send, pay or shut down.\n\n" + task + "\n\nRun it?", default="no"):
            return
        self.start("Live", auto_live=True, typed=True)

    def show(self, text):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    def close(self):
        if self.job and self.job.poll() is None:
            if self.kind == "Live":
                messagebox.showinfo("Live control", "Stop with Esc twice or cancel in the console first.")
                return
            self.job.terminate()
        self.companion.stop()
        self.cursor.hide()
        self.root.destroy()

    def forget_router_key(self):
        if not messagebox.askyesno("Forget OpenRouter key", "Remove the saved key for this Windows account? "
                "Existing tasks can finish using their current key."):
            return
        try:
            router_keys.forget()
        except router_keys.CredentialError:
            messagebox.showerror("OpenRouter", "Windows could not remove the saved key.")
            return
        self.router_key = ""
        self.show("Saved OpenRouter key removed. This does not revoke it at OpenRouter.")

    def forget_groq_key(self):
        if not messagebox.askyesno("Forget Groq key", "Remove the saved Groq key for this Windows account?"):
            return
        try:
            router_keys.forget(router_keys.GROQ_TARGET)
        except router_keys.CredentialError:
            messagebox.showerror("Groq", "Windows could not remove the saved key.")
            return
        self.groq_key = ""
        self.show("Saved Groq key removed.")

    def set_hybrid_key(self):
        result = router_keys.KeyDialog(self.root, "NVIDIA").result
        if not result or not result[0]:
            return
        self.nvidia_key, remember = result
        if remember:
            try:
                router_keys.save(self.nvidia_key, router_keys.NVIDIA_TARGET)
            except router_keys.CredentialError:
                messagebox.showwarning("NVIDIA", "The key is available for this session only.")
        self.model.set(HYBRID)
        self._save_model_pref()

    def forget_nvidia_key(self):
        if not messagebox.askyesno("Forget NVIDIA key", "Remove the saved NVIDIA key for this Windows account?"):
            return
        try:
            router_keys.forget(router_keys.NVIDIA_TARGET)
        except router_keys.CredentialError:
            messagebox.showerror("NVIDIA", "Windows could not remove the saved key.")
            return
        self.nvidia_key = ""
        self.show("Saved NVIDIA key removed.")

    def _save_model_pref(self):
        model = self.model.get().strip()
        if not model:
            return
        try:
            PREF_DIR.mkdir(parents=True, exist_ok=True)
            MODEL_PREF.write_text(model, encoding="utf-8")
        except OSError:
            pass

    @property
    def hybrid_enabled(self):
        return self.model.get() == HYBRID

    def selected_model(self):
        model = self.model.get().strip()
        self._save_model_pref()
        if model == HYBRID:
            model = NVIDIA if self.nvidia_key or not self.router_key else ROUTER
        if model.startswith("nvidia:") and not self.nvidia_key:
            try:
                self.nvidia_key = router_keys.load(router_keys.NVIDIA_TARGET)
            except (router_keys.CredentialError, UnicodeError):
                messagebox.showwarning("NVIDIA", "Windows could not read the saved key.")
            if self.nvidia_key:
                return model
            result = router_keys.KeyDialog(self.root, "NVIDIA").result
            if result is None:
                return None
            self.nvidia_key, remember = result
            if self.nvidia_key and remember:
                try:
                    router_keys.save(self.nvidia_key, router_keys.NVIDIA_TARGET)
                except router_keys.CredentialError:
                    messagebox.showwarning("NVIDIA", "Windows could not save the key. "
                                           "It will work for this session only.")
            if not self.nvidia_key:
                self.model.set(LOCAL)
                return LOCAL
        if model.startswith("openrouter:") and not self.router_key:
            try:
                self.router_key = router_keys.load()
            except (router_keys.CredentialError, UnicodeError):
                messagebox.showwarning("OpenRouter", "Windows could not read the saved key.")
            if self.router_key:
                return model
            result = router_keys.KeyDialog(self.root, "OpenRouter").result
            if result is None:
                return None
            self.router_key, remember = result
            if self.router_key and remember:
                try:
                    router_keys.save(self.router_key)
                except router_keys.CredentialError:
                    messagebox.showwarning("OpenRouter", "Windows could not save the key. "
                                           "It will work for this session only.")
            if not self.router_key:
                self.model.set(LOCAL)
                return LOCAL
        if model.lower().startswith("groq:"):
            if model != SPEC:
                raise ValueError("Choose "+SPEC+" from the model list.")
            if not self.groq_key:
                try:
                    self.groq_key = router_keys.load(router_keys.GROQ_TARGET)
                except (router_keys.CredentialError, UnicodeError):
                    pass
            if not self.groq_key:
                result = router_keys.KeyDialog(self.root, "Groq").result
                if result is None:
                    return None
                self.groq_key, remember = result
                if self.groq_key and remember:
                    try:
                        router_keys.save(self.groq_key, router_keys.GROQ_TARGET)
                    except router_keys.CredentialError:
                        messagebox.showwarning("Groq", "Windows could not save the key. "
                                               "It will work for this session only.")
                if not self.groq_key:
                    self.model.set(LOCAL)
                    return LOCAL
        return model

    def start(self, kind, auto_live=False, typed=False):
        env = None
        task = self.task.get("1.0","end-1c").strip()
        live = kind == "Live"
        self.auto_live = bool(live and auto_live)
        self.output = None
        if kind in ("Live", "Preview") and desktop_tasks.confirms(task):
            self.show("Type what you want done in the box first. A spoken yes belongs to Talk.")
            return
        try:
            minimize = desktop_tasks.MINIMIZE.fullmatch(desktop_tasks.normalize(task)) if live else None
            if minimize and (not minimize[1] or minimize[1].lower().startswith("open ")):
                self.companion.begin(local_command=task, typed=typed)
                return
            if live and self.companion.instant.get():
                steps = intents.plan(task)
                # Window commands stay with the agent here: this panel is the window in front.
                if steps and all(step[0] in ("app", "exe", "url", "folder", "path") for step in steps):
                    failures = []
                    self.show(intents.execute(steps, failures=failures))
                    self.status.configure(text="Local task failed" if failures else "Local task completed")
                    return
            local = desktop_tasks.parse(task) if live else None
            if local and local[0] == "video":
                source = filedialog.askopenfilename(title="Choose source video",
                    filetypes=[("Video","*.mp4 *.mov *.mkv *.avi *.webm")])
                if not source:
                    return
                args = desktop_tasks.video_command(source, local[1])
                self.output = args[-1]
                live = False
                kind = "Video"
            elif local:
                self.show(desktop_tasks.launch(local))
                self.status.configure(text="Local task completed")
                return
            elif kind == "Voice":
                self.companion.begin(dictate=True)
                return
            elif kind == "Demo":
                args = [PY, "-X", "utf8", str(ROOT / "skyfall.py"), "--demo"]
            else:
                model = self.selected_model()
                if not model:
                    return
                destination = model
                if typed and model == NVIDIA and self.hybrid_enabled and self.router_key:
                    destination = "NVIDIA and, on failure, OpenRouter and its model provider"
                if typed and self.auto_live and not self.agreed(
                        "typed|" + destination, f"Typed requests send your screen and the request to {destination} and "
                        "then click and type without asking. Hide private windows first. Continue?"):
                    return
                if typed and self.auto_live and (model.startswith(("ollama:", "openrouter:", "nvidia:")) or model == SPEC):
                    self.companion.begin(task=task, model=model, typed=True)
                    return
                env = dict(os.environ)
                if live:
                    env["SKYFALL_FRESH_TASKS"] = "1"
                if live and (self.auto_live or self.companion.auto_mouse.get()):
                    env["SKYFALL_GLIDE"] = "1"
                    env["SKYFALL_MOUSE_FIRST"] = "1"
                if model.startswith("nvidia:"):
                    env["SKYFALL_NVIDIA_KEY"] = self.nvidia_key
                if model.startswith("openrouter:"):
                    env["SKYFALL_ROUTER_KEY"] = self.router_key
                if model == SPEC:
                    env["GROQ_API_KEY"] = self.groq_key
                args = command(model, self.task.get("1.0", "end-1c"), self.rate.get()[0], live, auto_live=self.auto_live)
                if model.startswith("nvidia:"):
                    args.extend(["--key-env", "nvidia=SKYFALL_NVIDIA_KEY"])
                if model.startswith("openrouter:"):
                    args.extend(["--key-env", "openrouter=SKYFALL_ROUTER_KEY"])
                if not self.auto_live and not messagebox.askokcancel(kind, f"{model} will receive your task and full display images. "
                        "Hosted models send these off this PC. OpenRouter and Groq fall back to local Ollama. Hide sensitive windows first. "
                        "Freefall saves local run logs.\n\n" + ("Live can click and type. Confirm in the console. "
                        "Esc twice stops it." if live else "Preview sends no mouse or keyboard input.")):
                    return
            console_live = live and not self.auto_live
            self.job = sp.Popen(args, cwd=ROOT, env=env, creationflags=sp.CREATE_NEW_CONSOLE if console_live else sp.CREATE_NO_WINDOW,
                                **({} if console_live else dict(stdout=sp.PIPE, stderr=sp.STDOUT, stdin=sp.DEVNULL)))
        except (OSError, ValueError) as exc:
            self.show(str(exc))
            return
        self.companion.toggle.configure(state='disabled')
        self.talk_button.configure(state='disabled')
        self.kind = kind
        for b in self.buttons:
            b.configure(state="disabled")
        self.status.configure(text=kind + "  /  Running")
        self.show({"Voice":"Listening for one phrase…", "Live":"Follow the console prompts. Esc twice stops control.",
                   "Demo":"Simulating a click and typing…"}.get(kind, "Exporting a new video…" if kind=="Video" else "Planning… Press Esc twice to stop."))
        if kind in ("Live", "Preview"):
            self.root.iconify()
            self.cursor.show("Working", "Working…" if live else "Planning…")
        self.check()

    def check(self):
        try:
            data, _ = self.job.communicate(timeout=.01)
        except sp.TimeoutExpired:
            self.root.after(40, self.check)
            return
        text = (data or b"").decode("utf-8-sig", errors="replace").replace("\r\n", "\n").strip()
        ok = self.job.returncode == 0
        self.cursor.hide()
        if self.output and ok:
            text = "Saved video to "+self.output
        if self.kind in ("Live", "Preview") and "result: " in text:
            text = text.split("result: ", 1)[1].split("\n\nPer-action", 1)[0]  # the answer, not the log
        if self.kind == "Preview" and text:
            text = "PRACTICE RUN: nothing was clicked or typed. Use Live control or Talk to act.\n\n" + text
        self.show(text or ("Session ended." if ok else "Session failed. Try Preview to see diagnostics."))
        self.status.configure(text=self.kind + ("  /  Finished" if ok else "  /  Failed"))
        for b in self.buttons:
            b.configure(state="normal")
        self.companion.toggle.configure(state='normal')
        self.talk_button.configure(state='normal')
        if self.auto_live and self.companion.resume_after_live:
            self.companion.resume_after_live = False
            self.auto_live = False
            self.companion.resume_talk()
            return
        self.auto_live = False
        self.root.deiconify()


if __name__ == "__main__":
    if "--demo" in sys.argv:
        asyncio.run(demo())
    else:
        from freefall._win32 import ensure_dpi_aware
        ensure_dpi_aware()
        root = tk.Tk()
        root.report_callback_exception = talk_log.error  # pythonw has no console
        Desktop(root)
        root.mainloop()


