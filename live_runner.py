"""Warm in-process Freefall live runner with visual completion verification."""
from __future__ import annotations

import asyncio
import os
import re
import threading
import time
from typing import Callable


def _apply_key_env(model: str, cloud_key: str) -> None:
    if not cloud_key:
        return
    if model.startswith("nvidia:"):
        os.environ["NVIDIA_API_KEY"] = cloud_key
    elif model.startswith("groq:"):
        os.environ["GROQ_API_KEY"] = cloud_key


class PatientDecider:
    """Asks a read-only check once more when the model's reply could not be read."""

    def __init__(self, inner):
        self.inner = inner
        self.name = inner.name

    async def decide(self, questions, **kwargs):
        try:
            return await self.inner.decide(questions, **kwargs)
        except ValueError:
            return await self.inner.decide(questions, **kwargs)


class DrawingDecider:
    """A drawing cannot be complete until a mouse stroke was actually dispatched."""

    def __init__(self, inner, timings):
        self.inner = inner
        self.name = inner.name
        self.timings = timings

    def drew(self):
        held = moved = False
        for timing in self.timings():
            if timing.extra.get("verdict") not in ("allow", "confirm") or timing.extra.get("error") or timing.extra.get("skipped"):
                continue
            words = timing.command.lower().split()
            if words and words[0] == "drag":
                return True
            if words[:2] == ["hold", "mouse"]:
                held, moved = True, False
            elif held and words[:1] == ["move"]:
                moved = True
            elif held and words[:2] == ["release", "mouse"]:
                if moved:
                    return True
                held = False
        return False

    async def decide(self, questions, **kwargs):
        if len(questions) == 1 and questions[0].name == "step_done" and not self.drew():
            from freefall.decide.base import Answer
            return [Answer("step_done", "predicate", probability=0.0, backend="drawing-stroke")]
        return await self.inner.decide(questions, **kwargs)


class WarmLiveRunner:
    """Keeps Freefall imports, screen capture, and provider HTTP pool warm during Talk."""

    def __init__(self, model: str, cloud_key: str = ""):
        self.model = model
        self.cloud_key = cloud_key
        self.hybrid = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5)
        self._warmed = False
        self._warm_lock: asyncio.Lock | None = None
        self._provider = None
        self._verifier = None
        self._capturer = None
        self._ring = None
        self._exec_backend = None
        self._win_ctx = None
        self._killswitch = None
        self._active_run = None
        self._closed = False
        self.asked = False  # the last task ended with a question for the user
        self.remaining = ()

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()
        self._loop.close()

    async def _ensure_warm(self) -> None:
        if self._warm_lock is None:
            self._warm_lock = asyncio.Lock()
        async with self._warm_lock:
            if self._warmed or self._closed:
                return
            os.environ["SKYFALL_GLIDE"] = "1"
            os.environ["SKYFALL_MOUSE_FIRST"] = "1"
            if self.hybrid is None:
                _apply_key_env(self.model, self.cloud_key)

            from freefall.act.backend import make_input_backend
            from freefall.capture.backends import make_backend
            from freefall.capture.capturer import Capturer
            from freefall.capture.displays import pick_display
            from freefall.capture.gate import ChangeGate
            from freefall.capture.ring import FrameRing
            from freefall.clock import SessionClock
            from freefall.config import Config
            from freefall.decide.local import LocalDecider
            from freefall.decide.structured import StructuredDecider
            from freefall.providers import get_provider
            from freefall.providers._http import client as http_client
            from windows_context import WindowsContext

            cfg = Config()
            cfg.fps = 6.0
            cfg.confirmations = False
            if self.hybrid is not None:
                self._provider = self.hybrid
            elif self.model.startswith("openrouter:"):
                from freefall.providers.openrouter import hybrid
                self._provider = hybrid(self.model.split(":", 1)[1], self.cloud_key)
            else:
                self._provider = get_provider(self.model, cfg)
            if self.model.startswith("ollama:"):
                # Match Talk's local-only chat endpoint, including with CLI overrides.
                self._provider.base_url = "http://127.0.0.1:11434/v1"
                import httpx
                async with httpx.AsyncClient(trust_env=False, timeout=8) as local:
                    info = await local.post("http://127.0.0.1:11434/api/show", json={"model": self.model[7:]})
                    if info.status_code == 404:
                        raise ValueError("Choose an installed Ollama vision model in More options.")
                    info.raise_for_status()
                    metadata = info.json()
                    if metadata.get("remote_host") or metadata.get("remote_model") or "cloud" in self.model.lower():
                        raise ValueError("Choose a local Ollama model for desktop control.")
                    if metadata.get("capabilities") and "vision" not in metadata["capabilities"]:
                        raise ValueError("This Ollama model cannot read the screen. Choose a vision model.")
            base_url = getattr(self._provider, "base_url", None)
            if base_url:
                c = http_client(base_url)
                if base_url.startswith("https://") and not self.model.startswith("openrouter:"):
                    try:
                        await c.get(base_url + "/models", timeout=2.0)
                    except Exception:
                        pass
            if self._closed:
                return
            self._verifier = PatientDecider(StructuredDecider(self._provider)) if getattr(self._provider, "supports_images", False) else LocalDecider()
            self._exec_backend = make_input_backend(True)
            display = pick_display(cfg.display)
            backend = make_backend("auto", cfg.exclude_bundle_ids)
            self._ring = FrameRing(cfg.ring_size)
            self._capturer = Capturer(
                backend,
                display,
                SessionClock(),
                self._ring,
                fps=6.0,
                max_edge=cfg.max_edge,
                jpeg_quality=cfg.jpeg_quality,
                gate=ChangeGate(cfg.change_threshold, cfg.heartbeat_s),
            )
            if self._win_ctx is None:
                self._win_ctx = WindowsContext()
            try:
                self._win_ctx._ensure_proc()
                self._capturer.start()
            except Exception:
                self._win_ctx.close()
                self._win_ctx = None
                self._capturer = None
                raise
            self._warmed = True

    def run_task(self, task: str, cancel_event: threading.Event | None = None,
                 on_status: Callable[[str], None] | None = None) -> tuple[bool, str]:
        if self._closed or self._loop is None:
            return False, "Session stopped."
        fut = asyncio.run_coroutine_threadsafe(self._run_task(task, cancel_event, on_status), self._loop)
        return fut.result()

    async def _run_task(self, task: str, cancel_event: threading.Event | None,
                        on_status: Callable[[str], None] | None) -> tuple[bool, str]:
        from task_plan import TaskPlan

        plan = TaskPlan.parse(task)
        self.asked = False
        self.remaining = ()
        for index, step in enumerate(plan.steps):
            if on_status and len(plan.steps) > 1:
                on_status(("Working", plan.progress(index)))
            ok, message = await self._run_step(step, cancel_event, on_status)
            if not ok:
                self.remaining = plan.steps[index:]
                if len(plan.steps) > 1:
                    message = f"Stopped at step {index + 1} of {len(plan.steps)}. {message}"
                return False, message
        if len(plan.steps) > 1:
            message = f"Completed all {len(plan.steps)} steps. {message}"
        return True, message

    async def _run_step(self, task, cancel_event, on_status):
        import intents

        self.asked = False
        if self._closed or (cancel_event is not None and cancel_event.is_set()):
            return False, "Task cancelled."
        try:
            if re.fullmatch(r"(?:open|launch|start) (?:ms |microsoft )?paint", task, re.I):
                return await self._open_paint(cancel_event)
            status, ok, message, tried = await self._attempt(task, cancel_event, on_status)
            cancelled = self._closed or (cancel_event is not None and cancel_event.is_set())
            # A stalled task may already have typed text or drawn a stroke.
            replay_sensitive = any(line.startswith(("type ", "drag ", "hold ", "press ")) for line in tried)
            if status == "stuck" and not cancelled and not replay_sensitive and not intents.risky(task):
                if on_status:
                    on_status(("Retrying", "That didn't work. Trying another way…"))
                note = ("An earlier attempt had no effect: " + "; ".join(tried[-3:]) + ". Do not repeat it. Reach the goal "
                        "another way: a keyboard shortcut, a menu, Windows Search, or a different listed control. "
                        "If you need the user, ask with say and stop.")
                status, ok, message, _ = await self._attempt(task, cancel_event, on_status, note)
        except Exception as exc:
            # A failed task should return a result and leave Talk available for the next request.
            return False, f"Task error: {exc}"
        self.asked = status == "asked"
        return ok, message

    async def _open_paint(self, cancel_event):
        import desktop_tasks
        import win32gui
        import win32process
        from windows_context import _proc_name

        for attempt in range(81):
            if self._closed or (cancel_event is not None and cancel_event.is_set()):
                return False, "Task cancelled."
            hwnd = win32gui.GetForegroundWindow()
            if hwnd and win32gui.GetWindowText(hwnd).lower().endswith(" - paint"):
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                if _proc_name(pid).lower() == "mspaint.exe":
                    return True, "Paint is ready."
            if attempt == 0:
                desktop_tasks.launch(("app", "mspaint.exe"), cancel_event)
            await asyncio.sleep(.1)
        return False, "Paint didn't come to the front. I stopped before drawing."

    async def _attempt(self, task: str, cancel_event: threading.Event | None,
                       on_status: Callable[[str], None] | None,
                       note: str = "") -> tuple[str, bool, str, list[str]]:
        from paint_strokes import draw_shape, shape_request
        if shape_request(task):
            if self._win_ctx is None:
                from windows_context import WindowsContext
                self._win_ctx = WindowsContext()
            outcome = await asyncio.to_thread(draw_shape, task, self._win_ctx, cancel_event, on_status)
            if outcome is not None:
                ok, message = outcome
                return "done" if ok else "unverified", ok, message, []
        if on_status:
            on_status(("Working", "Checking the current window and planning the next action."))
        await self._ensure_warm()
        if hasattr(self._provider, "on_route"):
            self._provider.on_route = (lambda text: on_status(("Model", text))) if on_status else None
        if self._closed or (cancel_event is not None and cancel_event.is_set()):
            return "cancelled", False, "Task cancelled.", []
        from freefall.act.executor import Executor
        from freefall.act.interrupt import UserInputMonitor
        from freefall.brain import Brain, BrainConfig
        from freefall.brain.loop import REFUSED_STUCK
        from freefall.capture.displays import cursor_position
        from freefall.cli import watch_user_input
        from freefall.clock import SessionClock
        from freefall.decide.local import LocalDecider
        from freefall.safety import KillSwitch, SafetyGate
        from freefall.tasks import TaskStore
        from freefall.telemetry import Telemetry
        from pathlib import Path
        from understand import report
        from windows_context import front_title, resolve_window_goal

        goal = resolve_window_goal(task)
        goal_done_fn = None
        if self._win_ctx is not None:
            if goal is not None:
                act, _hwnd, title, goal_done_fn = goal
                if early_msg := goal_done_fn():
                    return "done", True, early_msg, []
                self._win_ctx.set_task(
                    task,
                    f"Target window rule: ONLY {act} '{title}'. Once '{title}' is {act}d, stop immediately — NEVER touch any other window.",
                )
            else:
                self._win_ctx.set_task(task, "")
            self._win_ctx.retry_note = note
        tried: list[str] = []

        # FrameRing compares capture timestamps directly with action dispatch times.
        clock = self._capturer.clock if self._capturer is not None else SessionClock()
        tele = Telemetry(Path(__file__).parent / "runs", clock)
        killswitch = KillSwitch()
        self._killswitch = killswitch
        executor = Executor(self._exec_backend, clock, killswitch, live=True)
        gate = SafetyGate(LocalDecider(), live=True, confirmations=False)
        tasks = TaskStore(":memory:", session=tele.session_id)

        def log_line(msg: str) -> None:
            if msg.startswith("cmd ") and len(line := msg.split(None, 2)) == 3:
                if line[2].split()[0] in ("click", "double", "press", "type", "scroll", "drag", "hold"):
                    tried.append(line[2])
            if not on_status:
                return
            if msg.startswith("cmd "):
                parts = msg.split(None, 2)
                if len(parts) >= 3:
                    on_status((parts[2][:22], parts[2]))
            elif msg.startswith("say: "):
                on_status(("Working", "Skyfall  ·  " + msg[5:].strip('"')))
            elif msg.startswith("early step_done") or msg.startswith("step_done"):
                on_status(("Checking", msg[:40]))
            elif msg.startswith(("done refused", "not done yet")):
                on_status(("Retrying", msg[:45]))
            elif msg.startswith("KILL SWITCH"):
                on_status(("Stopped", msg))

        verifier = self._verifier
        paint_task = front_title().lower().endswith(" - paint") or re.search(r"\b(?:ms |microsoft )?paint\b", task, re.I)
        drawing_task = shape_request(task) or re.search(r"\b(?:draw|drawing|sketch|create|make)\b", task, re.I)
        if paint_task and drawing_task:
            verifier = DrawingDecider(verifier, lambda: brain.timings)
        brain = Brain(
            provider=self._provider,
            decider=verifier,
            ring=self._ring,
            executor=executor,
            gate=gate,
            clock=clock,
            telemetry=tele,
            tasks=tasks,
            killswitch=killswitch,
            printer=log_line,
            cursor=cursor_position,
            hints_fn=self._win_ctx.hints if self._win_ctx else None,
            goal_done_fn=goal_done_fn,
            refuse_fn=self._win_ctx.refuse if self._win_ctx else None,
            is_field_fn=self._win_ctx.is_field if self._win_ctx else None,
            config=BrainConfig(
                # Match typed Live control's turn budget and allow slow application loads.
                max_turns=15,
                max_tokens=900,
                dry_run=False,
                verify_done=True,
                done_threshold=0.8,
                uncertain_from=0.4,
                verification_timeout_s=45.0 if self.hybrid or self.model.startswith(("ollama:", "openrouter:")) else 8.0,
                # Avoid queuing two competing image requests on the local CPU.
                early_done_threshold=None if self.hybrid or self.model.startswith("ollama:") else 0.8,
                show_events=False,
            ),
        )
        raw_input = watch_user_input(brain, executor, self._loop)
        last_real_input = [0.0]

        def on_user_input(kind, keycode=None, at=None):
            if kind == "mouse_move":
                return
            last_real_input[0] = time.monotonic() if at is None else at
            raw_input(kind, keycode, at)

        monitor = UserInputMonitor(
            killswitch,
            on_user_input=on_user_input,
            on_kill=lambda: killswitch.trigger("Esc x2, stopping"),
        ).start()
        brain.user_idle = lambda: (time.monotonic() - last_real_input[0]) if last_real_input[0] else 99.0
        if monitor.error:
            monitor.stop()
            self._killswitch = None
            tasks.close()
            tele.close()
            return "error", False, f"Cannot start live input monitor: {monitor.error}", tried

        stop_watch = threading.Event()

        def watch_cancel() -> None:
            while not stop_watch.wait(0.05):
                if cancel_event is not None and cancel_event.is_set():
                    killswitch.trigger("cancelled")
                    break

        watcher = threading.Thread(target=watch_cancel, daemon=True)
        self._active_run = asyncio.current_task()
        watcher.start()
        try:
            if cancel_event is not None and cancel_event.is_set():
                return "stopped", False, "Stopped.", tried
            res = await brain.run(task)
        except asyncio.CancelledError:
            if not killswitch.stopped:
                raise
            return "stopped", False, "Stopped.", tried
        except Exception as exc:
            return "error", False, f"Task error: {exc}", tried
        finally:
            stop_watch.set()
            self._active_run = None
            monitor.stop()
            self._killswitch = None
            tasks.close()
            tele.close()

        if res.status == "stuck" and (res.error or "").startswith(REFUSED_STUCK):
            return "refused", False, "The last three attempts were blocked. I stopped without retrying.", tried
        ok, message = report(
            res.status, task, res.summary, res.error or "", brain.said, tried, front_title(),
            self._win_ctx.name_at if self._win_ctx else (lambda x, y: ""),
        )
        return res.status, ok, message, tried

    def cancel(self) -> None:
        ks = self._killswitch
        if ks is not None:
            ks.trigger("cancelled")
            # A model stream can be waiting for its first token. Interrupt that
            # await and let Brain.run unwind its input and acting-lock contexts.
            run = self._active_run
            if run is not None and not run.done():
                self._loop.call_soon_threadsafe(run.cancel)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.cancel()
        if self._loop is None:
            return

        async def _shutdown() -> None:
            if self._capturer is not None:
                self._capturer.stop()
            if self._win_ctx is not None:
                self._win_ctx.close()
            from freefall.providers._http import aclose_all
            await aclose_all()

        try:
            asyncio.run_coroutine_threadsafe(_shutdown(), self._loop).result(timeout=3)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=2)
