"""Per-session cloud health shared by Talk and the streaming desktop runner."""
import asyncio
import json
import re
from queue import Queue, Empty
from threading import Lock, Thread
import understand
from contextlib import aclosing
from time import monotonic

import httpx
from freefall.providers import groq
from freefall.providers.openai_compatible import OpenAICompatibleProvider
from freefall.providers.openrouter import OpenRouterProvider

TEXT_HOST = "unmountable-ferociously-kyrie.ngrok-free.dev"


def generate_text(messages, schema):
    prompt = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
    if schema:
        prompt += '\nReturn only JSON with string fields "kind", "request", "say".'
    prompt += "\nassistant:"
    response = httpx.post(f"https://{TEXT_HOST}/generate",
                          headers={"ngrok-skip-browser-warning": "true"},
                          json={"prompt": prompt, "max_tokens": 96},
                          timeout=httpx.Timeout(13, connect=2))
    response.raise_for_status()
    body = response.json()
    raw = body.get("response") if isinstance(body, dict) else None
    if not isinstance(raw, str):
        raise ValueError("Missing text")
    raw = raw.strip().removeprefix(prompt.strip()).strip()
    if not raw:
        raise ValueError("Empty generation")
    if schema:
        raw = raw.removeprefix("```json").removesuffix("```").strip()
        raw = re.sub(r'([{,]\s*)(kind|request|say)\s*:', r'\1"\2":', raw)
        if not understand.parse_intent(raw):
            raise ValueError("Invalid intent")
    return raw


class HybridProvider:
    cloud_budget = 20.0
    first_token_timeout = 8.0
    idle_timeout = 15.0
    supports_images = True
    supports_audio_in = False
    name = "skyfall:hybrid"
    vendor = "skyfall"
    coordinate_space = "norm1000"

    hedge_delay = 0.25

    def __init__(self, nvidia_key, router_key, notify, *, text_backup=False):
        self.text_backup = text_backup
        self.backup_lock = Lock()
        self.backup_retry = 0
        self.notify = notify
        self.routes = []
        self.retry_at = {}
        if nvidia_key:
            for spec in (groq.MINIMAX_FLASH, groq.GLM_FLASH, groq.INKLING, groq.NVIDIA):
                provider = OpenAICompatibleProvider(
                    spec.split(":", 1)[1], nvidia_key, groq.NVIDIA_URL, vendor="nvidia",
                    reasoning_effort="none" if spec == groq.NVIDIA else "",
                )
                self.routes.append((spec, nvidia_key, provider))
        if router_key:
            router = OpenRouterProvider(groq.ROUTER.split(":", 1)[1], router_key, groq.ROUTER_URL)
            self.routes.append((groq.ROUTER, router_key, router))
        self.local = groq.GroqProvider(None).local
        self.timing = self.local.timing

    def available(self, preferred):
        for route in sorted(self.routes, key=lambda item: item[0] != preferred):
            if monotonic() >= self.retry_at.get(route[0], 0):
                yield route

    def failed(self, spec, error):
        status = getattr(error, "status", None)
        delay = 30
        if status in (401, 403, 404):
            delay = float("inf")
        elif status == 429:
            delay = max(1, getattr(error, "retry_after", None) or 60)
        until = monotonic() + delay
        self.retry_at[spec] = until
        # Respect account-wide limits. A missing model only affects that model.
        if spec.startswith("nvidia:") and status in (401, 429):
            for other, _, _ in self.routes:
                if other.startswith("nvidia:"):
                    self.retry_at[other] = max(until, self.retry_at.get(other, 0))
        label = spec.split(":", 1)[1]
        reason = f"HTTP {status}" if status else "unavailable"
        self.notify(f"{label} {reason}. Trying the next model.")

    def chat(self, messages, schema, cancel, local_chat):
        if (self.text_backup and schema in (None, understand.SCHEMA)
                and all(not m.get("images") and isinstance(m.get("content"), str) for m in messages)
                and monotonic() >= self.backup_retry and not self.backup_lock.locked()):
            return self.race_text(messages, schema, cancel, local_chat)
        preferred = groq.INKLING
        deadline = monotonic() + self.cloud_budget
        for spec, key, _ in self.available(preferred):
            if cancel.is_set():
                raise InterruptedError()
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            try:
                return groq.vision(key, messages, schema, spec, timeout=min(self.first_token_timeout, remaining))
            except groq.ProviderError as exc:
                self.failed(spec, exc)
        if cancel.is_set():
            raise InterruptedError()
        self.notify("Using local Gemma.")
        return local_chat(groq.LOCAL, messages, schema)

    def race_text(self, messages, schema, cancel, local_chat):
        # Workers only produce text. Only the caller can dispatch an action.
        results = Queue()
        deadline = monotonic() + self.cloud_budget
        routes = self.available(groq.INKLING)
        trigger = monotonic() + self.hedge_delay
        backup = "waiting"
        active = None

        def run(source, fn, *args, **kwargs):
            try:
                value = fn(*args, **kwargs)
                if not value or (schema and not understand.parse_intent(value)):
                    raise ValueError("Invalid reply")
                results.put((source, value, None))
            except Exception as exc:
                results.put((source, None, exc))

        def alternate():
            try:
                return generate_text(messages, schema)
            except Exception:
                self.backup_retry = monotonic() + 30
                raise
            finally:
                self.backup_lock.release()

        while not cancel.is_set():
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            if active is None:
                route = next(routes, None)
                if route:
                    active, key, _ = route
                    Thread(target=run, args=(active, groq.vision, key, messages, schema, active),
                           kwargs={"timeout": min(self.first_token_timeout, remaining)}, daemon=True).start()
                else:
                    trigger = 0
            if backup == "waiting" and monotonic() >= trigger:
                backup = "done"
                if self.backup_lock.acquire(blocking=False):
                    backup = "running"
                    Thread(target=run, args=("backup", alternate), daemon=True).start()
            if active is None:
                if backup != "running":
                    break
                active = "local"
                Thread(target=run, args=(active, local_chat, groq.LOCAL, messages, schema), daemon=True).start()
            try:
                source, value, error = results.get(timeout=0.025)
            except Empty:
                continue
            if cancel.is_set():
                raise InterruptedError()
            if value:
                if source == "backup":
                    self.notify("Using ngrok text fallback.")
                return value
            if source == "backup":
                backup = "done"
            elif source == "local":
                if backup != "running":
                    raise error
                active = "failed"
            else:
                self.failed(source, error)
                active = None
                trigger = 0
            if active == "failed" and backup == "done":
                raise groq.ProviderError("No valid text reply.")
        if cancel.is_set():
            raise InterruptedError()
        if active in ("local", "failed"):
            raise groq.ProviderError("Text response timed out.")
        self.notify("Using local Gemma.")
        return local_chat(groq.LOCAL, messages, schema)

    async def stream(self, messages, **kwargs):
        preferred = groq.MINIMAX_FLASH if kwargs.get("images") else groq.GLM_FLASH
        deadline = monotonic() + self.cloud_budget
        for spec, _, provider in self.available(preferred):
            if monotonic() >= deadline:
                break
            started = False
            try:
                first_deadline = min(deadline, monotonic() + self.first_token_timeout)
                async with aclosing(provider.stream(messages, **kwargs)) as stream:
                    while True:
                        timeout = self.idle_timeout if started else first_deadline - monotonic()
                        async with asyncio.timeout(timeout):
                            delta = await anext(stream, None)
                        if delta is None:
                            break
                        if not delta:
                            continue
                        started = True
                        self.timing = provider.timing
                        yield delta
                if started:
                    return
                self.failed(spec, None)
            except (groq.ProviderError, httpx.HTTPError, ValueError, TimeoutError) as exc:
                self.failed(spec, exc)
                if started:
                    raise groq.ProviderError("Stream interrupted. Stopped to avoid repeating actions.") from None
        self.notify("Using local Gemma.")
        async for delta in self.local.stream(messages, **kwargs):
            self.timing = self.local.timing
            yield delta
