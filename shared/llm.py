"""LLM client: Gemini first, Groq as the fallback."""
import asyncio
import json
import logging
import re
from typing import Protocol

import httpx

from shared import telemetry
from shared.config import Settings

log = logging.getLogger("llm")

RETRYABLE = {408, 429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    async def text(self, prompt: str, *, system: str = "", json_mode: bool = False) -> str: ...


class LLMClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None, backoff: float = 4.0):
        self.settings = settings
        self.http = http or httpx.AsyncClient(timeout=180)
        self.backoff = backoff
        self.providers = []
        if settings.gemini_api_key:
            self.providers.append(("gemini", self._gemini))
        if settings.groq_api_key:
            self.providers.append(("groq", self._groq))

    async def text(self, prompt: str, *, system: str = "", json_mode: bool = False) -> str:
        if not self.providers:
            raise LLMError("No LLM key set. Add GEMINI_API_KEY or GROQ_API_KEY to .env.")
        failures = []
        for name, call in self.providers:
            for attempt in range(4):
                try:
                    with telemetry.span("llm.call", name), telemetry.timed("llm.latency", provider=name):
                        answer = await call(prompt, system, json_mode)
                    telemetry.count("llm.requests", provider=name, result="success")
                    return answer
                except httpx.HTTPStatusError as exc:
                    status = exc.response.status_code
                    failures.append(f"{name}: HTTP {status}")
                    if status not in RETRYABLE:
                        telemetry.count("llm.requests", provider=name, result="error")
                        break
                except (httpx.TransportError, LLMError) as exc:
                    failures.append(f"{name}: {type(exc).__name__}: {exc}")
                telemetry.count("llm.requests", provider=name, result="error")
                if attempt < 3:
                    await asyncio.sleep(self.backoff * 2**attempt)
            log.warning("%s unavailable, last error: %s", name, failures[-1])
        raise LLMError("All LLM providers failed: " + "; ".join(dict.fromkeys(failures)))

    async def _gemini(self, prompt: str, system: str, json_mode: bool) -> str:
        body: dict = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.2}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        res = await self.http.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.settings.gemini_model}:generateContent",
            headers={"x-goog-api-key": self.settings.gemini_api_key},  # a header, so it never lands in a logged URL
            json=body,
        )
        res.raise_for_status()
        body = res.json()
        usage = body.get("usageMetadata") or {}
        self._count_tokens("gemini", usage.get("promptTokenCount"), usage.get("candidatesTokenCount"))
        candidate = (body.get("candidates") or [{}])[0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        return self._complete(text, candidate.get("finishReason"), ok="STOP")

    async def _groq(self, prompt: str, system: str, json_mode: bool) -> str:
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        body: dict = {"model": self.settings.groq_model, "messages": messages, "temperature": 0.2}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        res = await self.http.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
            json=body,
        )
        res.raise_for_status()
        body = res.json()
        usage = body.get("usage") or {}
        self._count_tokens("groq", usage.get("prompt_tokens"), usage.get("completion_tokens"))
        choice = body["choices"][0]
        return self._complete(choice["message"].get("content") or "", choice.get("finish_reason"), ok="stop")

    @staticmethod
    def _count_tokens(provider: str, read: int | None, written: int | None) -> None:
        telemetry.count("llm.tokens_used", read or 0, provider=provider, kind="input")
        telemetry.count("llm.tokens_used", written or 0, provider=provider, kind="output")

    @staticmethod
    def _complete(text: str, reason: str | None, ok: str) -> str:
        # Half a component is worse than none, so a cut-off answer is an error.
        if not text.strip():
            raise LLMError(f"empty answer ({reason})")
        if reason and reason != ok:
            raise LLMError(f"answer cut off ({reason})")
        return text


def parse_json(text: str) -> dict:
    """Read a JSON object from an answer, with or without a code fence."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise LLMError("expected a JSON object")
    try:
        return json.loads(text[start : end + 1])
    except ValueError as exc:
        raise LLMError(f"invalid JSON: {exc}") from exc


def parse_code(text: str) -> str:
    """Read a source file from an answer, with or without a code fence."""
    fenced = re.search(r"```[a-zA-Z]*\s*\n(.*?)```", text, re.DOTALL)
    return (fenced.group(1) if fenced else text).strip() + "\n"
