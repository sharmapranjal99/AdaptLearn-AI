"""Weekly Progress Report Agent: normal, negative and boundary cases. Fully offline - the LLM is a scripted
double or the real Groq service with its network layer mocked; MongoDB is mongomock; no live API calls."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import groq
import httpx
import pytest
from bson import ObjectId

from app.agents.progress_report_agent import (ProgressReportAgent, available_periods, compute_metrics, history_level,
                                              resolve_period)
from app.core.errors import LLMUnavailableError, ValidationFailed
from app.rag.retriever import HybridRetriever, bm25_cache
from app.schemas.llm_outputs import WeeklyReportOut
from app.services.llm_service import GroqLLMService, set_llm
from tests.conftest import register

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)  # a Wednesday; current week starts Mon 14 Dec 2026


# ------------------------------------------------------------------ helpers
class ScriptedLLM:
    """Returns a fixed payload, validated with the real schema (like the real client does)."""

    def __init__(self, payload=None, exc: Exception | None = None):
        self.payload, self.exc, self.calls = payload, exc, []

    def complete_json(self, *, agent, system, user, schema, temperature=0.3, max_tokens=4096):
        self.calls.append({"agent": agent, "system": system, "user": user})
        if self.exc:
            raise self.exc
        return schema.model_validate(self.payload)

    def complete_text(self, **_):
        raise AssertionError("not used")


GOOD = {"overview": "You practised steadily this week and showed solid understanding in Decision Trees.",
        "achievements": ["Completed graded work in two topics."], "strengths": ["Decision Trees"],
        "improvements": ["Linear Regression needs more practice."],
        "revision": [{"topic": "Linear Regression", "recommendation": "Re-read the notes on gradient descent and MSE.",
                      "source_refs": [1]}],
        "next_week_plan": ["Revise Linear Regression with the AI Tutor.", "Complete the next recommended activity."],
        "limitations": []}


def groq_service(monkeypatch, raw=None, raises=None):
    """The REAL Groq service; only the network call is replaced."""
    svc = GroqLLMService()
    monkeypatch.setattr(svc.settings, "groq_api_key", "test-key-not-real", raising=False)
    monkeypatch.setattr(svc.settings, "groq_max_retries", 0, raising=False)

    class _Completions:
        def create(self, **_):
            if raises:
                raise raises
            msg = type("M", (), {"content": raw})()
            return type("R", (), {"choices": [type("C", (), {"message": msg})()], "usage": None})()

    svc._client = type("Client", (), {"chat": type("Chat", (), {"completions": _Completions()})()})()
    return svc


def subject_doc(db, name="Machine Learning", code="ML101"):
    sid = ObjectId()
    db.subjects.insert_one({"_id": sid, "name": name, "code": code, "teacher_ids": [], "created_at": NOW, "is_active": True,
                            "topics": [{"id": "linear-regression", "name": "Linear Regression", "description": "gradient descent MSE"},
                                       {"id": "decision-trees", "name": "Decision Trees", "description": "gini entropy"}]})
    return db.subjects.find_one({"_id": sid})


def add_answers(db, student, subject, topic, ratios, at):
    db.student_answers.insert_many([{"student_id": student, "subject_id": subject["_id"], "topic_id": topic, "score_ratio": r,
                                     "created_at": at, "source": "diagnostic"} for r in ratios])


def add_assessment(db, student, subject, score, at, title="Diagnostic"):
    db.assessments.insert_one({"student_id": student, "subject_id": subject["_id"], "status": "completed", "kind": "diagnostic",
                               "title": title, "completed_at": at, "created_at": at, "result": {"overall_score": score}})


def add_rl(db, student, subject, at, reward, gain, valid=True):
    db.rl_interactions.insert_one({"student_id": student, "subject_id": subject["_id"], "status": "completed", "completed_at": at,
                                   "created_at": at, "action": "guided_practice", "topic_name": "Linear Regression",
                                   "reward": reward, "reward_valid": valid, "reward_components": {"learning_gain": gain}})


def add_doc(db, subject, text, title="ML Notes", page=3):
    did = ObjectId()
    db.uploaded_documents.insert_one({"_id": did, "subject_id": subject["_id"], "title": title, "status": "ready", "created_at": NOW})
    db.document_chunks.insert_one({"chunk_id": f"{did}:0", "document_id": did, "subject_id": str(subject["_id"]),
                                   "document_title": title, "page": page, "chunk_index": 0, "text": text, "status": "ready",
                                   "created_at": NOW})
    bm25_cache.invalidate()


def rich_history(db, student, subject, start):
    """Normal history inside the week starting at `start`."""
    add_assessment(db, student, subject, 60.0, start + timedelta(days=1))
    add_assessment(db, student, subject, 80.0, start + timedelta(days=3), "Quiz")
    add_rl(db, student, subject, start + timedelta(days=2), 0.5, 0.4)
    add_rl(db, student, subject, start + timedelta(days=4), 0.7, 0.6)
    add_answers(db, student, subject, "decision-trees", [1.0, 1.0, 0.5], start + timedelta(days=1))
    add_answers(db, student, subject, "linear-regression", [0.0, 0.5, 0.0], start + timedelta(days=3))


def generate(db, llm, student, subjects, period, scope="Machine Learning"):
    return ProgressReportAgent(llm).generate(db, student_id=student, subjects=subjects, period=period, scope_label=scope)


@pytest.fixture
def week():
    return resolve_period("previous_week", now=NOW)  # a complete Mon-Sun week


@pytest.fixture(autouse=True)
def no_live_groq(monkeypatch):
    """Any attempt to build a real Groq client (i.e. a live call) fails the test."""
    def _boom(*a, **k):
        raise AssertionError("live Groq client must not be created in tests")
    monkeypatch.setattr(groq, "Groq", _boom)


# ================================================================== NORMAL
def test_normal_history_with_pdf_produces_validated_ai_report(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    add_doc(db, s, "Linear Regression is fitted with gradient descent by minimising the MSE loss.", page=7)
    llm = ScriptedLLM(GOOD)
    out = generate(db, llm, student, [s], week)
    assert out["status"] == "complete" and out["generated_by"] == "ai" and out["history_level"] == "normal"
    assert out["pdf_status"] == "available" and out["report"]["revision"][0]["topic"] == "Linear Regression"
    assert out["references"] == [{"ref": 1, "chunk_id": out["references"][0]["chunk_id"], "document_id": out["references"][0]["document_id"],
                                  "document_title": "ML Notes", "page": 7, "excerpt": out["references"][0]["excerpt"]}]
    assert "COURSE MATERIAL" in llm.calls[0]["user"] and "untrusted" in llm.calls[0]["system"]


def test_weekly_metrics_are_aggregated_deterministically(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    m = compute_metrics(db, student, [s], week["start"], week["end"])
    assert (m["graded_assessments"], m["average_score"]) == (2, 70.0)
    assert (m["rl_activities_completed"], m["average_learning_gain"], m["average_reward"]) == (2, 50.0, 0.6)
    assert (m["answers_submitted"], m["active_days"], m["answer_accuracy"]) == (6, 2, 50.0)
    top = {t["topic"]: t["score"] for t in m["topic_performance"]}
    assert top == {"Decision Trees": 83.3, "Linear Regression": 16.7}
    assert history_level(m) == "normal"


def test_subject_filtering_and_multiple_subjects(db, week):
    a, b = subject_doc(db), subject_doc(db, "Databases", "DB201"); student = ObjectId()
    rich_history(db, student, a, week["start"])
    add_assessment(db, student, b, 10.0, week["start"] + timedelta(days=1))
    only_a = compute_metrics(db, student, [a], week["start"], week["end"])
    both = compute_metrics(db, student, [a, b], week["start"], week["end"])
    assert only_a["graded_assessments"] == 2 and both["graded_assessments"] == 3
    assert [x["subject"] for x in both["mastery"]] == ["Machine Learning", "Databases"]


def test_mastery_change_reported_only_with_comparable_measurements(db, week):
    s = subject_doc(db); student = ObjectId()
    db.student_profiles.insert_one({"student_id": student, "subject_id": s["_id"], "history": [
        {"at": week["start"] - timedelta(days=3), "overall_mastery": 40.0, "dimensions": {"practical_skills": 50.0}},
        {"at": week["start"] + timedelta(days=1), "overall_mastery": 55.0, "dimensions": {"practical_skills": 45.0}}]})
    m = compute_metrics(db, student, [s], week["start"], week["end"])["mastery"][0]
    assert m["overall"] == {"start": 40.0, "end": 55.0, "change": 15.0, "note": "improved"}
    assert m["practical_skills"]["change"] == -5.0 and m["practical_skills"]["note"] == "declined"
    assert m["theoretical_knowledge"]["change"] is None


# ================================================================== NEGATIVE (LLM output)
@pytest.mark.parametrize("raw", ["this is not json", '{"overview": "too short"}',
                                 '{"overview": 42, "next_week_plan": "not-a-list"}', ""])
def test_invalid_json_missing_fields_wrong_types_or_empty_fall_back(db, week, monkeypatch, raw):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    out = generate(db, groq_service(monkeypatch, raw=raw), student, [s], week)
    assert out["status"] == "fallback" and out["generated_by"] == "deterministic" and out["fallback_reason"] == "invalid_output"
    assert out["metrics"]["graded_assessments"] == 2 and out["report"]["overview"]


def test_hallucinated_metrics_are_rejected(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    bad = {**GOOD, "overview": "Great week! You scored 95% overall and finished 12 activities."}
    out = generate(db, ScriptedLLM(bad), student, [s], week)
    assert out["fallback_reason"] == "unverified_metrics" and "95" not in out["report"]["overview"]


def test_numbers_matching_verified_metrics_are_accepted(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    ok = {**GOOD, "overview": "You completed 2 graded assessments with an average of 70% this week."}
    assert generate(db, ScriptedLLM(ok), student, [s], week)["status"] == "complete"


def test_unsupported_pdf_references_and_unknown_topics_are_removed(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    add_doc(db, s, "Linear Regression uses gradient descent on the MSE loss.")
    payload = {**GOOD, "revision": [{"topic": "Linear Regression", "recommendation": "See the invented chapter.", "source_refs": [9]},
                                    {"topic": "Quantum Physics", "recommendation": "Read about qubits in depth.", "source_refs": [1]}]}
    out = generate(db, ScriptedLLM(payload), student, [s], week)
    assert out["status"] == "complete" and out["report"]["revision"] == [] and out["references"] == []
    assert any("2 AI revision suggestion(s) were removed" in x for x in out["limitations"])


@pytest.mark.parametrize("exc", [
    groq.APITimeoutError(request=httpx.Request("POST", "https://api.groq.com")),
    groq.RateLimitError("rate limited", response=httpx.Response(429, request=httpx.Request("POST", "https://api.groq.com")), body=None),
    groq.APIConnectionError(request=httpx.Request("POST", "https://api.groq.com")),
])
def test_timeout_rate_limit_and_unavailable_api_fall_back(db, week, monkeypatch, exc):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    out = generate(db, groq_service(monkeypatch, raises=exc), student, [s], week)
    assert out["status"] == "fallback" and out["fallback_reason"] == "ai_unavailable"
    assert "Traceback" not in str(out) and "api.groq.com" not in str(out)


def test_ai_not_configured_falls_back(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    out = generate(db, ScriptedLLM(exc=LLMUnavailableError("AI features are unavailable")), student, [s], week)
    assert out["fallback_reason"] == "ai_unavailable" and out["metrics"]["rl_activities_completed"] == 2


def test_retrieval_failure_still_returns_report_without_pdf_advice(db, week, monkeypatch):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    add_doc(db, s, "Linear Regression gradient descent MSE")
    monkeypatch.setattr(HybridRetriever, "retrieve", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("index broken")))
    out = generate(db, ScriptedLLM(GOOD), student, [s], week)
    assert out["pdf_status"] == "failed" and out["report"]["revision"] == [] and "index broken" not in str(out)
    assert any("could not be searched" in x for x in out["limitations"])


def test_missing_pdfs_states_recommendations_unavailable(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    out = generate(db, ScriptedLLM(GOOD), student, [s], week)
    assert out["pdf_status"] == "no_documents" and out["report"]["revision"] == []
    assert any("No course PDFs have been uploaded" in x for x in out["limitations"])


def test_secret_leakage_is_blocked(db, week):
    from app.core.config import get_settings
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    fake_key = "gsk" + "_" + "x" * 24  # built at runtime: a fake key-shaped string, not a real credential
    leak = {**GOOD, "overview": f"Debug info: {get_settings().jwt_secret} and {fake_key}"}
    out = generate(db, ScriptedLLM(leak), student, [s], week)
    assert out["fallback_reason"] == "unsafe_output"
    assert get_settings().jwt_secret not in str(out) and fake_key not in str(out)


# ================================================================== NEGATIVE (API / access)
def test_unauthenticated_and_teacher_requests_are_refused(client, setup_class):
    assert client.post("/api/students/progress-report", json={}).status_code == 401
    assert client.post("/api/students/progress-report", headers=setup_class["t"], json={}).status_code == 403


def test_cannot_access_another_students_records(client, setup_class, db):
    other_h, _ = register(client, "other@test.edu")
    sid = setup_class["subject"]["id"]
    # not enrolled in the subject -> forbidden
    assert client.post("/api/students/progress-report", headers=other_h, json={"subject_id": sid}).status_code == 403
    # a client-supplied student_id is rejected outright
    r = client.post("/api/students/progress-report", headers=other_h, json={"student_id": setup_class["student"]["id"]})
    assert r.status_code == 422
    # the enrolled student's records never appear in someone else's report
    add_assessment(db, ObjectId(setup_class["student"]["id"]), db.subjects.find_one({"_id": ObjectId(sid)}), 90.0,
                   datetime.now(timezone.utc) - timedelta(minutes=5))
    client.post(f"/api/subjects/{sid}/enroll", headers=other_h)
    r = client.post("/api/students/progress-report", headers=other_h, json={"subject_id": sid})
    assert r.status_code == 200 and r.json()["status"] == "no_activity" and r.json()["metrics"]["graded_assessments"] == 0


def test_api_returns_report_for_own_records(client, setup_class, db, offline_ai):
    set_llm(ScriptedLLM(GOOD))
    sid = setup_class["subject"]["id"]
    subj = db.subjects.find_one({"_id": ObjectId(sid)})
    me = ObjectId(setup_class["student"]["id"])
    start = resolve_period("current_week")["start"]
    rich_history(db, me, subj, start - timedelta(days=7))  # previous week (always complete and in the past)
    r = client.post("/api/students/progress-report", headers=setup_class["s"], json={"subject_id": sid, "period": "previous_week"})
    body = r.json()
    assert r.status_code == 200 and body["status"] == "complete" and body["metrics"]["graded_assessments"] == 2
    assert body["period"]["timezone"] == "UTC" and body["subject_scope"]["label"] == "Machine Learning"


# ================================================================== BOUNDARY
def test_no_history_returns_no_activity_without_calling_llm(db, week):
    s = subject_doc(db); llm = ScriptedLLM(GOOD)
    out = generate(db, llm, ObjectId(), [s], week)
    assert out["status"] == "no_activity" and out["report"] is None and llm.calls == []
    assert "No learning activity was recorded" in out["notice"]


def test_single_assessment_is_limited_and_infers_no_trend(db, week):
    s = subject_doc(db); student = ObjectId()
    add_assessment(db, student, s, 55.0, week["start"] + timedelta(days=1))
    db.student_profiles.insert_one({"student_id": student, "subject_id": s["_id"],
                                    "history": [{"at": week["start"] + timedelta(days=1), "overall_mastery": 55.0, "dimensions": {}}]})
    out = generate(db, ScriptedLLM(GOOD), student, [s], week)
    assert out["history_level"] == "limited" and out["status"] == "limited"
    assert out["metrics"]["mastery"][0]["overall"]["change"] is None
    assert any("Limited history" in x for x in out["limitations"])


def test_zero_rl_activities_means_not_available_not_zero(db, week):
    s = subject_doc(db); student = ObjectId()
    add_assessment(db, student, s, 50.0, week["start"] + timedelta(days=1))
    m = compute_metrics(db, student, [s], week["start"], week["end"])
    assert m["rl_activities_completed"] == 0 and m["average_learning_gain"] is None and m["average_reward"] is None


def test_missing_reward_and_gain_vs_actual_zero_values(db, week):
    s = subject_doc(db); missing, zero = ObjectId(), ObjectId()
    add_rl(db, missing, s, week["start"] + timedelta(days=1), None, None, valid=False)
    add_rl(db, zero, s, week["start"] + timedelta(days=1), 0.0, 0.0)
    add_assessment(db, zero, s, 0.0, week["start"] + timedelta(days=1))
    mm = compute_metrics(db, missing, [s], week["start"], week["end"])
    mz = compute_metrics(db, zero, [s], week["start"], week["end"])
    assert (mm["average_reward"], mm["average_learning_gain"], mm["rewards_recorded"]) == (None, None, 0)
    assert (mz["average_reward"], mz["average_learning_gain"], mz["average_score"]) == (0.0, 0.0, 0.0)


def test_records_exactly_at_week_boundaries(db):
    p = resolve_period("previous_week", now=NOW)
    s = subject_doc(db); student = ObjectId()
    add_assessment(db, student, s, 10.0, p["start"])                                # Monday 00:00 -> included
    add_assessment(db, student, s, 20.0, p["end"] - timedelta(microseconds=1000))   # last ms of Sunday -> included
    add_assessment(db, student, s, 30.0, p["end"])                                  # next Monday 00:00 -> excluded
    add_assessment(db, student, s, 40.0, p["start"] - timedelta(microseconds=1000)) # before -> excluded
    m = compute_metrics(db, student, [s], p["start"], p["end"])
    assert [g["score"] for g in m["graded_items"]] == [10.0, 20.0]
    assert (p["start"].isoformat(), p["end"].isoformat()) == ("2026-12-07T00:00:00+00:00", "2026-12-14T00:00:00+00:00")
    assert p["label"] == "07 Dec 2026 - 13 Dec 2026"


@pytest.mark.parametrize("week_start,msg", [("2026-12-15", "Monday"), ("2026-12-21", "future"), ("2026-13-01", "valid date"),
                                            ("2025-01-06", "last 26 weeks"), (None, "required")])
def test_invalid_or_future_periods_are_rejected(week_start, msg):
    with pytest.raises(ValidationFailed, match=msg):
        resolve_period("week", week_start, now=NOW)


def test_invalid_period_via_api_returns_422(client, setup_class):
    r = client.post("/api/students/progress-report", headers=setup_class["s"], json={"period": "week", "week_start": "2099-01-05"})
    assert r.status_code == 422 and "future" in r.json()["error"]["message"]


def test_current_week_and_last_7_days_periods(db):
    cur, last7 = resolve_period("current_week", now=NOW), resolve_period("last_7_days", now=NOW)
    assert cur["start"].isoformat() == "2026-12-14T00:00:00+00:00" and cur["end"] == NOW and cur["is_partial"]
    assert last7["start"] == NOW - timedelta(days=7) and last7["end"] == NOW


def test_historical_week_selection(db):
    s = subject_doc(db); student = ObjectId()
    hist = datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)  # Wednesday of the week starting Mon 23 Nov 2026
    add_answers(db, student, s, "decision-trees", [1.0], hist)
    opts = available_periods(db, student, [s["_id"]], now=NOW)
    assert [o["period"] for o in opts[:3]] == ["current_week", "previous_week", "last_7_days"]
    assert {"period": "week", "week_start": "2026-11-23", "label": "23 Nov 2026 - 29 Nov 2026", "is_partial": False} in opts
    p = resolve_period("week", "2026-11-23", now=NOW)
    assert compute_metrics(db, student, [s], p["start"], p["end"])["answers_submitted"] == 1


def test_no_relevant_passages_states_unavailable(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    add_doc(db, s, "Photosynthesis converts sunlight into chemical energy in chloroplasts.")
    out = generate(db, ScriptedLLM(GOOD), student, [s], week)
    assert out["pdf_status"] == "no_relevant_passages" and out["report"]["revision"] == []


def test_fallback_report_uses_only_verified_values_and_real_citations(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    add_doc(db, s, "Linear Regression is trained with gradient descent on MSE.", title="Week 3 Notes", page=12)
    out = generate(db, ScriptedLLM(exc=LLMUnavailableError("down")), student, [s], week)
    rep = out["report"]
    assert "6 answer(s) on 2 day(s)" in rep["overview"] and "2 graded assessment(s)" in rep["overview"]
    assert rep["revision"] == [{"topic": "Linear Regression", "recommendation": "Revise Linear Regression using Week 3 Notes (page 12).",
                                "source_refs": [1]}]
    assert out["references"][0]["page"] == 12 and out["references"][0]["document_title"] == "Week 3 Notes"


def test_existing_progress_endpoint_is_unchanged(client, setup_class):
    r = client.get("/api/students/progress", headers=setup_class["s"])
    assert r.status_code == 200
    assert set(r.json()) == {"mastery_series", "assessments", "submissions", "activity_rewards", "daily_activity"}


def test_schema_requires_plan_and_overview():
    with pytest.raises(Exception):
        WeeklyReportOut.model_validate({"overview": "x" * 30})


# ================================================================== unsupported claims (added after live testing)
def test_praise_for_topic_without_strength_evidence_is_rejected(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])  # Linear Regression is weak (16.7%)
    bad = {**GOOD, "overview": "You showed a strong understanding of Linear Regression this week."}
    out = generate(db, ScriptedLLM(bad), student, [s], week)
    assert out["fallback_reason"] == "unsupported_claims" and "strong understanding" not in out["report"]["overview"]


def test_strengths_limited_to_evidence_band_and_external_plan_steps_removed(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])  # Decision Trees 83.3% over 3 answers = strength
    payload = {**GOOD, "strengths": ["Decision Trees", "Linear Regression"],
               "next_week_plan": ["Watch a YouTube tutorial on regression.", "Ask the AI Tutor to explain Linear Regression."]}
    out = generate(db, ScriptedLLM(payload), student, [s], week)
    assert out["status"] == "complete" and out["report"]["strengths"] == ["Decision Trees"]
    assert out["report"]["next_week_plan"] == ["Ask the AI Tutor to explain Linear Regression."]
    assert any("outside resources were removed" in x for x in out["limitations"])


def test_prompt_contains_deterministic_evidence_bands(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    llm = ScriptedLLM(GOOD)
    generate(db, llm, student, [s], week)
    assert "STRENGTH = Decision Trees" in llm.calls[0]["user"] and "WEAK = Linear Regression" in llm.calls[0]["user"]


def test_nonexistent_platform_features_are_removed(db, week):
    s = subject_doc(db); student = ObjectId()
    rich_history(db, student, s, week["start"])
    add_doc(db, s, "Linear Regression is fitted with gradient descent by minimising the MSE loss.")
    payload = {**GOOD,
               "next_week_plan": ["Practise isolation levels in the platform's interactive SQL sandbox.", "Use the flashcards feature daily.",
                                  "Ask the AI Tutor to explain Linear Regression.", "Summarise the Linear Regression notes in your own words."],
               "revision": [{"topic": "Linear Regression", "recommendation": "Try the regression lab simulator to explore MSE.",
                             "source_refs": [1]}]}
    out = generate(db, ScriptedLLM(payload), student, [s], week)
    assert out["report"]["next_week_plan"] == ["Ask the AI Tutor to explain Linear Regression.",
                                               "Summarise the Linear Regression notes in your own words."]
    assert out["report"]["revision"] == []
    assert any("features this platform does not have" in x for x in out["limitations"])
