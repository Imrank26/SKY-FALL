"""Groq vision with a fixed loopback fallback. Never replay a partial command stream."""
import json
import sys
import time

import httpx
from jsonschema import validate, ValidationError

from .base import ProviderError, parse_retry_after
from .pointer_reply import adapt
from .openai_compatible import OpenAICompatibleProvider

MODEL = "qwen/qwen3.8-27b"
SPEC = "groq:" + MODEL
LOCAL = "ollama:gemma4:e2b"
URL = "https://api.groq.com/openai/v1"


ROUTER = "openrouter:google/gemma-4-31b-it:free"
ROUTER_URL = "https://openrouter.ai/api/v1"
NVIDIA = "nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b"
INKLING = "nvidia:thinkingmachines/inkling-2-mini"
GLM_FLASH = "nvidia:z-ai/glm-5.3-flash"
MINIMAX_FLASH = "nvidia:minimaxai/minimax-m3.1-flash"
NVIDIA_URL = "https://integrate.api.nvidia.com/v1"


def vision(key, messages, schema=None, spec=SPEC, *, timeout=18):
    nvidia = spec.startswith("nvidia:")
    router = spec.startswith("openrouter:")
    service = "NVIDIA" if nvidia else "OpenRouter" if router else "Groq"
    url = NVIDIA_URL if nvidia else ROUTER_URL if router else URL
    prompt = [dict(m) for m in messages]
    last = prompt[-1]
    images = last.pop("images", [])
    if images:
        parts = [{"type":"text", "text":last["content"]}]
        for image in images:
            mime = "png" if image.startswith("iVBOR") else "jpeg"
            parts.append({"type":"image_url", "image_url":{"url":f"data:image/{mime};base64,{image}"}})
        last["content"] = parts
    body = dict(model=MODEL, messages=prompt, reasoning_effort="none", temperature=0.1,
                max_completion_tokens=450)
    if router or nvidia:
        body["model"] = spec.split(":",1)[1]
        if router or spec != NVIDIA:
            body.pop("reasoning_effort")
        else:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        body["max_tokens"] = body.pop("max_completion_tokens")
    if schema:
        prompt[0]["content"] += "\nReturn only JSON matching this schema: " + json.dumps(schema)
        if not router and not nvidia:
            body["response_format"] = {"type":"json_object"}
    try:
        with httpx.Client(trust_env=False, timeout=timeout) as client:
            response = client.post(url+"/chat/completions", json=body,
                                   headers={"Authorization":"Bearer "+key})
        response.raise_for_status()
        choice = response.json()["choices"][0]
        text = choice["message"]["content"].strip()
        if not text or choice.get("finish_reason") != "stop":
            raise ValueError()
        if schema:
            text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            text = adapt(text, schema)
            validate(json.loads(text), schema)
        return text
    except (httpx.HTTPError, ValidationError, KeyError, IndexError, ValueError, TypeError, AttributeError) as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        if status == 429:
            delay = parse_retry_after(exc.response.headers.get("Retry-After"))
            raise ProviderError(f"{service} rate limit reached (429)", status=429, retry_after=delay) from None
        if router and status == 404:
            raise ProviderError(f"OpenRouter HTTP 404 for {body['model']}. Check endpoint availability or select another vision model", status=404) from None
        raise ProviderError(f"{service} HTTP {status}" if status else f"{service} unavailable or invalid reply",
                            status=status) from None


class GroqProvider(OpenAICompatibleProvider):
    def __init__(self, key):
        super().__init__(MODEL, key, URL, vendor="groq", reasoning_effort="none")
        self.local = OpenAICompatibleProvider(LOCAL.split(":",1)[1], None,
                    "http://127.0.0.1:11434/v1", vendor="ollama", think_off=True)
        self.offline = not key
        self.cloud = None
        self.retry_at = None
        self.on_route = None

    async def stream(self, messages, **kwargs):
        if self.retry_at is not None and time.monotonic() >= self.retry_at:
            self.offline = False
            self.retry_at = None
            if self.on_route:
                self.on_route("Trying the cloud model again.")
        if not self.offline:
            started = False
            delay = 30
            try:
                upstream = self.cloud or super()
                async for delta in upstream.stream(messages, **kwargs):
                    if self.cloud:
                        self.timing = self.cloud.timing
                    started = True
                    yield delta
                if started:
                    return
            except (ProviderError, httpx.HTTPError, ValueError, TimeoutError) as exc:
                if started:
                    raise ProviderError("Cloud stream interrupted. Stopped to avoid repeating actions.") from None
                if isinstance(exc, ProviderError):
                    if exc.status in (401, 403):
                        delay = None
                    elif exc.status == 429:
                        delay = max(1, exc.retry_after or 60)
            self.offline = True
            if self.cloud and delay is not None:
                self.retry_at = time.monotonic() + delay
            if self.on_route:
                self.on_route("Cloud unavailable. Using local Gemma.")
        print("Using local Ollama fallback (gemma4:e2b).", file=sys.stderr)
        async for delta in self.local.stream(messages, **kwargs):
            self.timing = self.local.timing
            yield delta


def create(model, config):
    if model != MODEL:
        raise ValueError("Unsupported Groq model. Choose "+SPEC)
    return GroqProvider(config.api_key("groq"))
