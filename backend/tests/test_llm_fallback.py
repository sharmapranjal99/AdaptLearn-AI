"""Free-tier resilience of the central LLM service: per-model daily quotas trigger an immediate
fallback to the next model; per-minute limits back off; all-models-exhausted gives a clear 503."""
from __future__ import annotations

import groq
import httpx
import pytest

from app.core.errors import LLMUnavailableError
from app.services import llm_service as ls

TPD = ("Rate limit reached for model `{m}` on tokens per day (TPD): Limit 200000, Used 199990, Requested 2000. "
       "Please try again in 7m40.94s.")


def _rate_limit(msg: str) -> groq.RateLimitError:
    resp = httpx.Response(429, request=httpx.Request("POST", "https://api.groq.com/x"), headers={"retry-after": "0"})
    return groq.RateLimitError(msg, response=resp, body=None)


class _Msg:
    def __init__(self, content):
        self.content = content


class _Resp:
    def __init__(self, content):
        self.choices = [type("C", (), {"message": _Msg(content)})()]
        self.usage = None


class FakeGroq:
    """TEST DOUBLE for the Groq client: models listed in `exhausted` answer with a daily-quota 429."""

    def __init__(self, exhausted=(), minute_limited_once=()):
        self.exhausted, self.minute = set(exhausted), set(minute_limited_once)
        self.calls = []
        self.chat = type("Chat", (), {"completions": self})()

    def create(self, **kw):
        m = kw["model"]
        self.calls.append((m, kw.get("reasoning_effort")))
        if m in self.exhausted:
            raise _rate_limit(TPD.format(m=m))
        if m in self.minute:
            self.minute.discard(m)
            raise _rate_limit("Rate limit reached on tokens per minute (TPM). Please try again in 0.1s.")
        return _Resp('{"ok": true}')


@pytest.fixture
def svc(monkeypatch):
    ls._exhausted_until.clear()
    s = ls.GroqLLMService()
    monkeypatch.setattr(s.settings, "groq_api_key", "test-key")
    monkeypatch.setattr(s.settings, "groq_model", "openai/gpt-oss-120b")
    monkeypatch.setattr(s.settings, "groq_fallback_models", "openai/gpt-oss-20b,qwen/qwen3.8-27b")
    monkeypatch.setattr(s.settings, "groq_backoff_base_seconds", 0.0)
    monkeypatch.setattr(s, "_log_usage", lambda *a, **k: None)
    yield s
    ls._exhausted_until.clear()


def test_daily_quota_falls_back_immediately(svc):
    svc._client = FakeGroq(exhausted={"openai/gpt-oss-120b"})
    assert svc._chat("t", [{"role": "user", "content": "hi"}], json_mode=True, temperature=0, max_tokens=50) == '{"ok": true}'
    assert [m for m, _ in svc._client.calls] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    # the exhausted model is skipped on later calls (no wasted request)
    svc._chat("t", [{"role": "user", "content": "hi"}], json_mode=True, temperature=0, max_tokens=50)
    assert [m for m, _ in svc._client.calls][-1] == "openai/gpt-oss-20b" and len(svc._client.calls) == 3


def test_reasoning_effort_only_sent_to_gpt_oss(svc):
    svc._client = FakeGroq(exhausted={"openai/gpt-oss-120b", "openai/gpt-oss-20b"})
    svc._chat("t", [{"role": "user", "content": "hi"}], json_mode=True, temperature=0, max_tokens=50)
    assert svc._client.calls[-1] == ("qwen/qwen3.8-27b", None)
    assert svc._client.calls[0][1] == "low"


def test_minute_limit_retries_same_model(svc):
    svc._client = FakeGroq(minute_limited_once={"openai/gpt-oss-120b"})
    svc._chat("t", [{"role": "user", "content": "hi"}], json_mode=True, temperature=0, max_tokens=50)
    assert [m for m, _ in svc._client.calls] == ["openai/gpt-oss-120b", "openai/gpt-oss-120b"]


def test_all_models_exhausted_gives_clear_error(svc):
    svc._client = FakeGroq(exhausted={"openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"})
    with pytest.raises(LLMUnavailableError) as e:
        svc._chat("t", [{"role": "user", "content": "hi"}], json_mode=True, temperature=0, max_tokens=50)
    assert "daily AI quota" in e.value.message and len(svc._client.calls) == 3


def test_question_set_keeps_valid_items_and_drops_malformed():
    from app.schemas.llm_outputs import QuestionSet
    good = {"topic_id": "t", "type": "conceptual", "difficulty": "beginner", "prompt": "Explain the median and outliers.",
            "model_answer": "Middle value; robust.", "rubric": [{"criterion": "idea", "points": 2}]}
    bad = {"topic_id": "t", "type": "conceptual", "difficulty": "beginner", "prompt": "Explain the mean please."}  # no rubric
    qs = QuestionSet.model_validate({"questions": [good, bad, good | {"prompt": "Explain the mode and when to use it."}]})
    assert len(qs.questions) == 2
    with pytest.raises(Exception):
        QuestionSet.model_validate({"questions": [bad]})  # nothing valid -> still an error


def test_provider_json_failure_is_repaired_not_fatal(svc):
    class FlakyJson(FakeGroq):
        def create(self, **kw):
            self.calls.append((kw["model"], kw.get("reasoning_effort")))
            if len(self.calls) == 1:
                resp = httpx.Response(400, request=httpx.Request("POST", "https://api.groq.com/x"))
                raise groq.BadRequestError("Error code: 400 - json_validate_failed: Failed to generate JSON", response=resp, body=None)
            return _Resp('{"ok": true}')

    from pydantic import BaseModel

    class Ok(BaseModel):
        ok: bool

    svc._client = FlakyJson()
    assert svc.complete_json(agent="t", system="s", user="u", schema=Ok).ok is True
    assert len(svc._client.calls) == 2
