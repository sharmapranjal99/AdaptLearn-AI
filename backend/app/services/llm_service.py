"""Centralised Groq LLM service. Every agent calls this - no duplicated API code.

Features
- Reads GROQ_API_KEY / GROQ_MODEL from settings (never exposed to the frontend).
- JSON-mode structured output validated against a Pydantic model.
- Bounded exponential backoff on rate limits / transient failures (honours Retry-After).
- One "repair" attempt if the model returns invalid JSON / fails schema validation.
- Logs every call (agent, model, tokens, latency, outcome) to `ai_usage_logs`.
- Raises LLMUnavailableError instead of fabricating responses when Groq fails.
"""
from __future__ import annotations

import json
import logging
import random
import re
import time
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.core.errors import LLMUnavailableError
from app.database import collections as C
from app.database.mongo import get_database
from app.utils.common import utcnow

log = logging.getLogger("app.llm")

T = TypeVar("T", bound=BaseModel)


class LLMClient(Protocol):
    def complete_json(
        self, *, agent: str, system: str, user: str, schema: type[T], temperature: float = 0.3, max_tokens: int = 4096
    ) -> T: ...

    def complete_text(self, *, agent: str, system: str, user: str, temperature: float = 0.3, max_tokens: int = 2048) -> str: ...


def _compact_schema(node: Any) -> Any:
    """Drop Pydantic's verbose 'title' keys from the JSON schema sent in prompts. They carry no
    constraint information but cost hundreds of tokens per call (Groq accounts have per-minute token limits)."""
    if isinstance(node, dict):
        return {k: _compact_schema(v) for k, v in node.items() if k != "title" or not isinstance(v, str)}
    if isinstance(node, list):
        return [_compact_schema(v) for v in node]
    return node


def _extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


class _InvalidModelOutput(Exception):
    """The provider rejected the model's own output as invalid JSON (retryable via the repair loop)."""


_exhausted_until: dict[str, float] = {}  # model -> monotonic time its daily quota should have freed up
_DAILY_RE = re.compile(r"per day \((?:TPD|RPD)\).*?try again in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", re.S)


def _daily_limit_wait(message: str) -> float | None:
    """Seconds until a Groq per-DAY quota frees up, or None if this 429 is a per-minute limit."""
    if "per day" not in message:
        return None
    m = _DAILY_RE.search(message)
    if not m:
        return 600.0
    h, mi, se = (float(x) if x else 0.0 for x in m.groups())
    return max(30.0, h * 3600 + mi * 60 + se)


class GroqLLMService:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._client = None

    # -- client ---------------------------------------------------------------
    def _get_client(self):
        if not self.settings.groq_configured:
            raise LLMUnavailableError(
                "AI features are unavailable: GROQ_API_KEY is not configured on the server. "
                "Add it to backend/.env and restart the backend."
            )
        if self._client is None:
            from groq import Groq

            # We implement our own retry loop, so disable the SDK's internal retries.
            self._client = Groq(
                api_key=self.settings.groq_api_key, timeout=self.settings.groq_timeout_seconds, max_retries=0
            )
        return self._client

    # -- logging --------------------------------------------------------------
    def _log_usage(self, agent: str, ok: bool, latency_ms: int, usage: Any = None, error: str | None = None, attempts: int = 1,
                   model: str | None = None):
        try:
            get_database()[C.AI_USAGE_LOGS].insert_one(
                {
                    "agent": agent,
                    "model": model or self.settings.groq_model,
                    "success": ok,
                    "latency_ms": latency_ms,
                    "attempts": attempts,
                    "prompt_tokens": getattr(usage, "prompt_tokens", None),
                    "completion_tokens": getattr(usage, "completion_tokens", None),
                    "total_tokens": getattr(usage, "total_tokens", None),
                    "error": (error or "")[:500] or None,
                    "created_at": utcnow(),
                }
            )
        except Exception as exc:  # noqa: BLE001 - logging must never break a request
            log.warning("Could not record AI usage: %s", exc)

    # -- model chain (free tier: each Groq model has its OWN daily token quota) -------------
    def _models(self) -> list[str]:
        s = self.settings
        chain = [s.groq_model] + [m.strip() for m in (s.groq_fallback_models or "").split(",") if m.strip()]
        now = time.monotonic()
        return [m for m in dict.fromkeys(chain) if _exhausted_until.get(m, 0) <= now]

    def _kwargs(self, model: str, messages, json_mode, temperature, max_tokens) -> dict[str, Any]:
        kw: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if json_mode:
            kw["response_format"] = {"type": "json_object"}
        effort = (self.settings.groq_reasoning_effort or "").strip()
        if effort and model.startswith("openai/gpt-oss"):  # only gpt-oss models accept low/medium/high
            kw["reasoning_effort"] = effort
        return kw

    # -- core call with retries -----------------------------------------------
    def _chat(self, agent: str, messages: list[dict], *, json_mode: bool, temperature: float, max_tokens: int):
        import groq

        client = self._get_client()
        s = self.settings
        attempt = 0
        started = time.monotonic()
        while True:
            models = self._models()
            if not models:
                wait = max(0, min(_exhausted_until.values()) - time.monotonic())
                self._log_usage(agent, False, int((time.monotonic() - started) * 1000), error="daily quota exhausted on all models",
                                attempts=attempt)
                raise LLMUnavailableError(
                    f"The free daily AI quota has been used up on all configured models. It frees up gradually; "
                    f"please try again in about {max(1, round(wait / 60))} minute(s).")
            model = models[0]
            attempt += 1
            try:
                resp = client.chat.completions.create(**self._kwargs(model, messages, json_mode, temperature, max_tokens))
                content = resp.choices[0].message.content or ""
                self._log_usage(agent, True, int((time.monotonic() - started) * 1000), resp.usage, attempts=attempt, model=model)
                return content
            except groq.RateLimitError as exc:
                daily = _daily_limit_wait(str(exc))
                if daily is not None:
                    # Daily quota for this model is gone: waiting won't help - switch model immediately.
                    _exhausted_until[model] = time.monotonic() + daily
                    log.warning("Groq daily quota exhausted for %s (frees in ~%.0fs); falling back", model, daily)
                    continue
                if attempt > s.groq_max_retries:
                    self._log_usage(agent, False, int((time.monotonic() - started) * 1000), error=str(exc), attempts=attempt, model=model)
                    raise LLMUnavailableError("The AI service is rate-limited right now. Please retry in a minute.") from exc
                self._backoff(attempt, exc)
            except (groq.APITimeoutError, groq.APIConnectionError, groq.InternalServerError) as exc:
                if attempt > s.groq_max_retries:
                    self._log_usage(agent, False, int((time.monotonic() - started) * 1000), error=str(exc), attempts=attempt, model=model)
                    raise LLMUnavailableError("The AI service is temporarily unreachable. Please try again shortly.") from exc
                self._backoff(attempt, exc)
            except groq.AuthenticationError as exc:
                self._log_usage(agent, False, int((time.monotonic() - started) * 1000), error="authentication failed", model=model)
                raise LLMUnavailableError("The Groq API key was rejected. Check GROQ_API_KEY in backend/.env.") from exc
            except groq.APIStatusError as exc:
                self._log_usage(agent, False, int((time.monotonic() - started) * 1000), error=str(exc), model=model)
                if exc.status_code == 400 and "json_validate_failed" in str(exc):
                    raise _InvalidModelOutput(str(exc)[:1500]) from exc
                msg = "The AI service rejected the request"
                if exc.status_code == 404:
                    msg += f" (model '{model}' not found - check GROQ_MODEL / GROQ_FALLBACK_MODELS)"
                raise LLMUnavailableError(msg + ".") from exc

    def _backoff(self, attempt: int, exc: Exception) -> None:
        """Per-minute limits / transient errors: bounded exponential backoff that honours Retry-After."""
        s = self.settings
        delay = min(s.groq_backoff_max_seconds, s.groq_backoff_base_seconds * 2 ** (attempt - 1))
        resp_obj = getattr(exc, "response", None)
        if resp_obj is not None:
            try:
                delay = min(s.groq_backoff_max_seconds, max(delay, float(resp_obj.headers.get("retry-after"))))
            except (TypeError, ValueError):
                pass
        delay += random.uniform(0, 0.25 * delay)
        log.warning("Groq transient error (%s), retry %d in %.1fs", type(exc).__name__, attempt, delay)
        time.sleep(delay)

    # -- public API ------------------------------------------------------------
    def complete_json(self, *, agent: str, system: str, user: str, schema: type[T], temperature: float = 0.3, max_tokens: int = 8192) -> T:
        schema_hint = json.dumps(_compact_schema(schema.model_json_schema()), separators=(",", ":"))[:6000]
        sys_prompt = (
            f"{system}\n\nRespond ONLY with a single valid JSON object (no markdown fences) that conforms to this JSON schema:\n{schema_hint}"
        )
        messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]
        last_err = ""
        for repair in range(2):
            try:
                raw = self._chat(agent, messages, json_mode=True, temperature=temperature, max_tokens=max_tokens)
            except _InvalidModelOutput as exc:
                last_err = "Your previous response was not valid JSON (it may have been cut off). Keep it concise."
                log.warning("Agent %s: model failed to produce valid JSON (attempt %d)", agent, repair + 1)
                messages = messages + [{"role": "user", "content": last_err}]
                continue
            try:
                return schema.model_validate(_extract_json(raw))
            except (json.JSONDecodeError, ValidationError) as exc:
                last_err = str(exc)[:1500]
                log.warning("Agent %s returned invalid structured output (attempt %d): %s", agent, repair + 1, last_err[:200])
                messages = messages + [
                    {"role": "assistant", "content": raw[:6000]},
                    {"role": "user", "content": f"That JSON was invalid: {last_err}\nReturn corrected JSON only."},
                ]
        raise LLMUnavailableError(
            "The AI returned an invalid response twice. Please retry.", details={"agent": agent, "validation_error": last_err[:300]}
        )

    def complete_text(self, *, agent: str, system: str, user: str, temperature: float = 0.3, max_tokens: int = 4096) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        return self._chat(agent, messages, json_mode=False, temperature=temperature, max_tokens=max_tokens)


_llm: LLMClient | None = None


def get_llm() -> LLMClient:
    global _llm
    if _llm is None:
        _llm = GroqLLMService()
    return _llm


def set_llm(client: LLMClient | None) -> None:
    """Dependency injection hook (tests inject a scripted fake)."""
    global _llm
    _llm = client
