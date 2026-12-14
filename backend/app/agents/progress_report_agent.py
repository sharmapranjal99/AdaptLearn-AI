"""Weekly Progress Report Agent (additive use case).

Builds a weekly progress note for ONE authenticated student:

1. resolve_period()   - validated reporting window, UTC, weeks run Monday 00:00 -> next Monday 00:00 (half-open).
2. compute_metrics()  - deterministic aggregation of the student's own records in that window
                        (assessments, assignment submissions, RL interactions, answers, conversations, profile
                        history). The LLM never produces or edits these numbers.
3. retrieval          - the existing lexical HybridRetriever (BM25+ / TF-IDF over the teacher's uploaded documents),
                        restricted to the subjects in scope, queried with the student's weakest topics.
4. LLM narrative      - the existing Groq client with a Pydantic schema (WeeklyReportOut).
5. post-validation    - rejects invented numbers, unsafe content and invalid PDF references; on any failure a
                        deterministic report built only from verified metrics is returned instead.

Nothing is written to the database (reports are generated on demand); only the LLM client's normal usage log
records the call. With no activity in the period the LLM is not called at all.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from bson import ObjectId
from pymongo.database import Database

from app.agents import prompts as P
from app.core.config import get_settings
from app.core.errors import LLMUnavailableError, ValidationFailed
from app.database import collections as C
from app.rag.retriever import HybridRetriever, RetrievedChunk, format_context
from app.schemas.llm_outputs import WeeklyReportOut
from app.services.llm_service import LLMClient
from app.utils.common import as_utc, utcnow

log = logging.getLogger("app.agents.progress_report")

TIMEZONE = "UTC"  # the existing daily-practice chart groups answers by UTC date ($dateToString default)
MAX_WEEKS_BACK = 26
STRENGTH_MIN_SCORE, STRENGTH_MIN_ANSWERS = 70.0, 2
WEAK_MAX_SCORE = 50.0
LIMITED_MAX_EVENTS, LIMITED_MIN_ANSWERS = 1, 5  # <=1 graded event or <5 answers => limited history
MAX_REPORT_TOPICS, CHUNKS_PER_TOPIC, MAX_CHUNKS = 3, 2, 6
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?(?![A-Za-z0-9])")
PRAISE_RE = re.compile(r"\b(strong|excellent|mastered|mastery of|solid|clear|well[- ](applied|understood)|confident|proficient|good grasp|great|outstanding|impressive|firm)\b", re.IGNORECASE)
EXTERNAL_RE = re.compile(r"\b(youtube|videos?|websites?|online (course|tutorial)s?|tutorials?|google|wikipedia|blogs?|khan academy|coursera|udemy|https?://|www\.)", re.IGNORECASE)
# Features AdaptLearn does NOT have; a plan or revision step that relies on one is removed (the platform's real features
# are AI Tutor, Next Activity (RL), Diagnostic Assessment, AI Conversation Check, Assignments, Knowledge Profile, Roadmap).
NONEXISTENT_FEATURE_RE = re.compile(r"\b(sandbox|playground|simulators?|flash ?cards?|forums?|discussion (board|forum)s?|study groups?|webinars?|live (class|classes|session|sessions)|quiz banks?|question banks?|labs?|interactive (exercises?|tools?|environments?|editors?|platforms?)|code editors?|leaderboards?|badges?|peer review|mentors?|chat ?rooms?)\b", re.IGNORECASE)
SECRET_PATTERNS = re.compile(r"gsk_[A-Za-z0-9]{10,}|mongodb(\+srv)?://|JWT_SECRET|GROQ_API_KEY|MONGODB_URI|BEGIN (RSA )?PRIVATE KEY",
                             re.IGNORECASE)


# ------------------------------------------------------------------ period
def _midnight(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _label(start: datetime, end: datetime) -> str:
    last = (end - timedelta(microseconds=1)).date()
    return f"{start.date():%d %b %Y} - {last:%d %b %Y}"


def resolve_period(period: str, week_start: str | None = None, now: datetime | None = None) -> dict:
    """Returns {key, start, end, label, is_partial}. `end` is exclusive and never later than now."""
    now = as_utc(now) or utcnow()
    cur = _week_start(now.date())
    if period == "current_week":
        start, end, key = _midnight(cur), now, "current_week"
    elif period == "previous_week":
        start = _midnight(cur - timedelta(days=7))
        end, key = start + timedelta(days=7), "previous_week"
    elif period == "last_7_days":
        start, end, key = now - timedelta(days=7), now, "last_7_days"
    elif period == "week":
        if not week_start:
            raise ValidationFailed("week_start (YYYY-MM-DD, a Monday) is required for a historical week")
        try:
            d = date.fromisoformat(week_start)
        except ValueError:
            raise ValidationFailed("week_start must be a valid date in YYYY-MM-DD format") from None
        if d.weekday() != 0:
            raise ValidationFailed("week_start must be a Monday (weeks run Monday to Sunday, UTC)")
        if d > cur:
            raise ValidationFailed("The reporting period cannot be in the future")
        if d < cur - timedelta(weeks=MAX_WEEKS_BACK):
            raise ValidationFailed(f"Reports are available for the last {MAX_WEEKS_BACK} weeks only")
        start = _midnight(d)
        end, key = min(start + timedelta(days=7), now), f"week:{d.isoformat()}"
    else:
        raise ValidationFailed("Unknown reporting period")
    full_end = start + timedelta(days=7) if period != "last_7_days" else end
    return {"key": key, "start": start, "end": end, "label": _label(start, full_end), "timezone": TIMEZONE,
            "is_partial": end < full_end}


def available_periods(db: Database, student_id: ObjectId, subject_ids: list[ObjectId], now: datetime | None = None) -> list[dict]:
    """Fixed options plus up to 12 earlier weeks that contain at least one of the student's graded answers."""
    now = as_utc(now) or utcnow()
    out = []
    for key in ("current_week", "previous_week", "last_7_days"):
        p = resolve_period(key, now=now)
        out.append({"period": key, "week_start": None, "label": p["label"], "is_partial": p["is_partial"]})
    cur = _week_start(now.date())
    oldest = _midnight(cur - timedelta(weeks=MAX_WEEKS_BACK))
    weeks: set[date] = set()
    q = {"student_id": student_id, "subject_id": {"$in": subject_ids}, "created_at": {"$gte": oldest, "$lt": _midnight(cur - timedelta(days=7))}}
    for a in db[C.STUDENT_ANSWERS].find(q, {"created_at": 1}).limit(5000):
        weeks.add(_week_start(as_utc(a["created_at"]).date()))
    for w in sorted(weeks, reverse=True)[:12]:
        p = resolve_period("week", w.isoformat(), now=now)
        out.append({"period": "week", "week_start": w.isoformat(), "label": p["label"], "is_partial": False})
    return out


# ------------------------------------------------------------------ metrics
def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _in(start: datetime, end: datetime) -> dict:
    return {"$gte": start, "$lt": end}


def _comparison(history: list[dict], key: str, start: datetime, end: datetime, dim: bool = False) -> dict:
    """Value before the period vs the last value measured inside it. A change is reported only when both exist."""
    def val(h):
        return (h.get("dimensions") or {}).get(key) if dim else h.get(key)
    before = [h for h in history if as_utc(h["at"]) < start and val(h) is not None]
    inside = [h for h in history if start <= as_utc(h["at"]) < end and val(h) is not None]
    s = val(before[-1]) if before else None
    e = val(inside[-1]) if inside else None
    change = round(e - s, 1) if (s is not None and e is not None) else None
    if e is None:
        note = "not measured in this period"
    elif s is None:
        note = "first measurement - no earlier value to compare"
    else:
        note = "improved" if change > 0 else "declined" if change < 0 else "unchanged"
    return {"start": s, "end": e, "change": change, "note": note}


def compute_metrics(db: Database, student_id: ObjectId, subjects: list[dict], start: datetime, end: datetime) -> dict:
    sids = [s["_id"] for s in subjects]
    base = {"student_id": student_id, "subject_id": {"$in": sids}}
    names = {s["_id"]: s["name"] for s in subjects}
    topic_names = {(s["_id"], t["id"]): t["name"] for s in subjects for t in s.get("topics", [])}

    assessments = [{"title": a.get("title"), "kind": a.get("kind"), "score": (a.get("result") or {}).get("overall_score"),
                    "subject": names.get(a["subject_id"]), "at": a.get("completed_at")}
                   for a in db[C.ASSESSMENTS].find({**base, "status": "completed", "completed_at": _in(start, end)},
                                                   {"title": 1, "kind": 1, "result.overall_score": 1, "completed_at": 1, "subject_id": 1})
                   .sort("completed_at", 1)]
    submissions = [{"title": s.get("assignment_title"), "kind": "assignment", "score": (s.get("result") or {}).get("overall_score"),
                    "subject": names.get(s["subject_id"]), "at": s.get("created_at")}
                   for s in db[C.SUBMISSIONS].find({**base, "created_at": _in(start, end)},
                                                   {"assignment_title": 1, "result.overall_score": 1, "created_at": 1, "subject_id": 1})
                   .sort("created_at", 1)]
    graded = assessments + submissions
    scores = [g["score"] for g in graded if g["score"] is not None]

    rl = list(db[C.RL_INTERACTIONS].find({**base, "status": "completed", "completed_at": _in(start, end)},
                                         {"reward": 1, "reward_valid": 1, "reward_components": 1, "topic_name": 1, "action": 1}))
    gains = [(i.get("reward_components") or {}).get("learning_gain") for i in rl]
    gains = [g for g in gains if g is not None]
    rewards = [i["reward"] for i in rl if i.get("reward") is not None]

    answers = list(db[C.STUDENT_ANSWERS].find({**base, "created_at": _in(start, end)},
                                              {"created_at": 1, "score_ratio": 1, "topic_id": 1, "subject_id": 1}))
    ratios = [a["score_ratio"] for a in answers if a.get("score_ratio") is not None]
    per_day: dict[str, int] = {}
    per_topic: dict[tuple, list[float]] = {}
    for a in answers:
        per_day[as_utc(a["created_at"]).date().isoformat()] = per_day.get(as_utc(a["created_at"]).date().isoformat(), 0) + 1
        if a.get("score_ratio") is not None:
            per_topic.setdefault((a["subject_id"], a.get("topic_id")), []).append(a["score_ratio"])
    topics = sorted(({"subject": names.get(k[0]), "subject_id": str(k[0]), "topic_id": k[1],
                      "topic": topic_names.get(k, k[1] or "Unknown topic"), "answers": len(v), "score": round(100 * sum(v) / len(v), 1)}
                     for k, v in per_topic.items()), key=lambda t: (-t["score"], t["topic"]))
    conversations = db[C.CONVERSATIONAL_ASSESSMENTS].count_documents({**base, "status": "completed", "completed_at": _in(start, end)})

    mastery = []
    for s in subjects:
        p = db[C.STUDENT_PROFILES].find_one({"student_id": student_id, "subject_id": s["_id"]}, {"history": 1}) or {}
        hist = sorted((h for h in p.get("history", []) if h.get("at")), key=lambda h: as_utc(h["at"]))
        mastery.append({"subject": s["name"], "overall": _comparison(hist, "overall_mastery", start, end),
                        **{d: _comparison(hist, d, start, end, dim=True)
                           for d in ("theoretical_knowledge", "conceptual_understanding", "practical_skills")}})

    graded_events = len(graded) + len(rl) + conversations
    return {
        "graded_assessments": len(graded), "assessments_completed": len(assessments), "assignments_submitted": len(submissions),
        "average_score": _avg(scores), "graded_items": [{**g, "at": g["at"]} for g in graded],
        "rl_activities_completed": len(rl), "valid_rl_outcomes": sum(1 for i in rl if i.get("reward_valid")),
        "average_learning_gain": round(100 * sum(gains) / len(gains), 1) if gains else None,  # percent, as on the page
        "average_reward": round(sum(rewards) / len(rewards), 4) if rewards else None,  # UI formats like the existing card
        "rewards_recorded": len(rewards),
        "conversations_completed": conversations,
        "answers_submitted": len(answers), "answer_accuracy": round(100 * sum(ratios) / len(ratios), 1) if ratios else None,
        "active_days": len(per_day), "daily_practice": [{"date": d, "answers": n} for d, n in sorted(per_day.items())],
        "topic_performance": topics, "mastery": mastery, "graded_events": graded_events,
    }


def topic_categories(m: dict) -> dict[str, list[str]]:
    """Deterministic evidence bands; the LLM may only praise topics in `strength`."""
    cats = {"strength": [], "developing": [], "weak": []}
    for t in m["topic_performance"]:
        if t["score"] >= STRENGTH_MIN_SCORE and t["answers"] >= STRENGTH_MIN_ANSWERS:
            cats["strength"].append(t["topic"])
        elif t["score"] < WEAK_MAX_SCORE:
            cats["weak"].append(t["topic"])
        else:
            cats["developing"].append(t["topic"])
    return cats


def history_level(m: dict) -> str:
    if m["graded_events"] == 0 and m["answers_submitted"] == 0:
        return "none"
    if m["graded_events"] <= LIMITED_MAX_EVENTS or m["answers_submitted"] < LIMITED_MIN_ANSWERS:
        return "limited"
    return "normal"


def data_limitations(m: dict, level: str, period: dict) -> list[str]:
    out = []
    if level == "limited":
        out.append("Limited history: only a small amount of graded work was recorded in this period, so these findings are "
                   "provisional and no trend is inferred from a single observation.")
    if any(x["overall"]["start"] is None and x["overall"]["end"] is not None for x in m["mastery"]):
        out.append("Mastery change is unavailable where there is no earlier measurement to compare with.")
    if any(x["overall"]["end"] is None for x in m["mastery"]):
        out.append("Mastery was not re-measured in this period for at least one subject.")
    if m["rl_activities_completed"] and m["rewards_recorded"] < m["rl_activities_completed"]:
        out.append("Average reward uses only activities with a valid reward (an activity without a measured baseline has no reward).")
    if m["rl_activities_completed"] == 0:
        out.append("No RL-recommended activities were completed, so learning gain and reward are not available (not zero).")
    if period["is_partial"]:
        out.append("This period is still in progress; the report covers activity up to now.")
    return out


# ------------------------------------------------------------------ helpers for validation / fallback
def _allowed_numbers(m: dict, period: dict) -> set[float]:
    vals: set[float] = set()

    def add(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            for x in (v, round(v), round(v, 1), round(v, 2), abs(v)):
                vals.add(float(x))
            for q in ("1", "0.1", "0.01"):  # half-up variants, as shown in the browser
                vals.add(float(Decimal(str(v)).quantize(Decimal(q), rounding=ROUND_HALF_UP)))
            if isinstance(v, float) and -1.5 <= v <= 1.5:
                vals.add(round(v * 100, 1)); vals.add(float(round(v * 100)))
        elif isinstance(v, dict):
            for x in v.values():
                add(x)
        elif isinstance(v, list):
            for x in v:
                add(x)

    add({k: v for k, v in m.items() if k not in ("graded_items", "daily_practice")})
    add([g["score"] for g in m["graded_items"]])
    add([d["answers"] for d in m["daily_practice"]])
    for d in (period["start"], period["end"]):
        vals.update({float(d.day), float(d.year)})
    return vals


def _unverified_numbers(texts: list[str], allowed: set[float]) -> list[str]:
    bad = []
    for t in texts:
        for tok in NUMBER_RE.findall(t or ""):
            v = float(tok)
            if not any(abs(v - a) <= 0.05 for a in allowed):
                bad.append(tok)
    return bad


def _contains_secret(texts: list[str]) -> bool:
    s = get_settings()
    secrets = [x for x in (s.groq_api_key, s.jwt_secret, s.mongodb_uri) if x and len(x) >= 8]
    return any(SECRET_PATTERNS.search(t or "") or any(sec in (t or "") for sec in secrets) for t in texts)


def _topic_known(name: str, topics: set[str]) -> bool:
    n = (name or "").strip().lower()
    return any(n == t or n in t or t in n for t in topics if t)


def _refs(chunks: list[RetrievedChunk], used: list[int]) -> list[dict]:
    return [{"ref": n, **chunks[n - 1].citation()} for n in dict.fromkeys(used) if 1 <= n <= len(chunks)]


# ------------------------------------------------------------------ agent
class ProgressReportAgent:
    name = "progress_report_agent"

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def retrieve(self, db: Database, subjects: list[dict], m: dict) -> tuple[list[RetrievedChunk], str]:
        """Passages for the weakest topics, only from the subjects in scope. Returns (chunks, pdf_status)."""
        weakest = sorted(m["topic_performance"], key=lambda t: (t["score"], t["topic"]))[:MAX_REPORT_TOPICS]
        if not weakest:
            return [], "not_applicable"
        by_id = {str(s["_id"]): s for s in subjects}
        if not db[C.UPLOADED_DOCUMENTS].count_documents({"subject_id": {"$in": [s["_id"] for s in subjects]}, "status": "ready"}):
            return [], "no_documents"
        chunks: list[RetrievedChunk] = []
        seen: set[str] = set()
        try:
            retriever = HybridRetriever(db)
            for t in weakest:
                s = by_id.get(t["subject_id"])
                topic = next((x for x in (s or {}).get("topics", []) if x["id"] == t["topic_id"]), None)
                query = f"{t['topic']} {(topic or {}).get('description', '')}".strip()
                for c in retriever.retrieve(t["subject_id"], query, top_k=CHUNKS_PER_TOPIC):
                    if c.chunk_id not in seen and len(chunks) < MAX_CHUNKS:
                        seen.add(c.chunk_id)
                        chunks.append(c)
        except Exception:  # noqa: BLE001 - retrieval must never break the report
            log.exception("Progress report retrieval failed")
            return [], "failed"
        return chunks, ("available" if chunks else "no_relevant_passages")

    # -------------------------------------------------------------- deterministic report
    def fallback_report(self, m: dict, period: dict, chunks: list[RetrievedChunk]) -> dict:
        overview = (f"Between {period['label']} ({TIMEZONE}) you submitted {m['answers_submitted']} answer(s) on "
                    f"{m['active_days']} day(s), completed {m['graded_assessments']} graded assessment(s) or assignment(s) and "
                    f"{m['rl_activities_completed']} RL-recommended activit{'y' if m['rl_activities_completed'] == 1 else 'ies'}.")
        ach = []
        if m["assessments_completed"]:
            ach.append(f"Completed {m['assessments_completed']} assessment(s).")
        if m["assignments_submitted"]:
            ach.append(f"Submitted {m['assignments_submitted']} assignment(s).")
        if m["rl_activities_completed"]:
            ach.append(f"Completed {m['rl_activities_completed']} adaptive learning activit"
                       f"{'y' if m['rl_activities_completed'] == 1 else 'ies'}.")
        if m["conversations_completed"]:
            ach.append(f"Completed {m['conversations_completed']} AI conversation check(s).")
        strengths = [f"{t['topic']}: {t['score']}% across {t['answers']} answers" for t in m["topic_performance"]
                     if t["score"] >= STRENGTH_MIN_SCORE and t["answers"] >= STRENGTH_MIN_ANSWERS]
        weak = [t for t in m["topic_performance"] if t["score"] < WEAK_MAX_SCORE]
        improvements = [f"{t['topic']}: {t['score']}% across {t['answers']} answer(s)" for t in weak]
        revision, used = [], []
        for i, c in enumerate(chunks, 1):
            t = next((w for w in weak if w["topic"].lower() in c.text.lower()), None) or (weak[0] if weak else None)
            if t and all(r["topic"] != t["topic"] for r in revision):
                revision.append({"topic": t["topic"], "recommendation":
                                 f"Revise {t['topic']} using {c.document_title} (page {c.page}).", "source_refs": [i]})
                used.append(i)
        plan = [f"Ask the AI Tutor to explain {w['topic']} and complete a quick understanding check." for w in weak[:2]]
        plan.append("Start the next RL-recommended activity from Next Activity (RL).")
        if m["graded_assessments"] == 0:
            plan.append("Take a short diagnostic so your progress can be measured.")
        return {"overview": overview, "achievements": ach, "strengths": strengths, "improvements": improvements,
                "revision": revision, "next_week_plan": plan[:5], "_used": used}

    # -------------------------------------------------------------- main entry
    def generate(self, db: Database, *, student_id: ObjectId, subjects: list[dict], period: dict, scope_label: str) -> dict:
        m = compute_metrics(db, student_id, subjects, period["start"], period["end"])
        level = history_level(m)
        out = {"period": {k: period[k] for k in ("key", "start", "end", "label", "timezone", "is_partial")},
               "subject_scope": {"subject_id": str(subjects[0]["_id"]) if len(subjects) == 1 else None, "label": scope_label,
                                 "subjects": [s["name"] for s in subjects]},
               "metrics": m, "history_level": level, "references": [], "fallback_reason": None, "notice": None}
        if level == "none":
            out.update(status="no_activity", generated_by="none", pdf_status="not_applicable", report=None,
                       limitations=["No graded activity was recorded for this period, so no progress can be reported."],
                       notice="No learning activity was recorded for this period. Complete a diagnostic, an AI conversation "
                              "check or your next recommended activity, then generate the report again.")
            return out

        limitations = data_limitations(m, level, period)
        chunks, pdf_status = self.retrieve(db, subjects, m)
        if pdf_status != "available":
            limitations.append({
                "no_documents": "No course PDFs have been uploaded for this subject, so PDF-grounded revision "
                                "recommendations are unavailable.",
                "no_relevant_passages": "The uploaded course PDFs did not contain passages relevant to your weakest topics, "
                                        "so PDF-grounded revision recommendations are unavailable.",
                "failed": "Course material could not be searched right now, so PDF-grounded revision recommendations are "
                          "unavailable.",
                "not_applicable": "No topic-level results were recorded, so there is no basis for topic revision recommendations.",
            }[pdf_status])
        out["pdf_status"] = pdf_status

        reason = None
        try:
            ai = self.llm.complete_json(agent=self.name, system=P.PROGRESS_REPORT_SYSTEM, user=self._prompt(m, level, period,
                                        scope_label, chunks), schema=WeeklyReportOut, temperature=0.2, max_tokens=2500)
            report, reason = self._validate(ai, m, period, chunks, subjects, limitations)
        except LLMUnavailableError as exc:  # timeout, rate limit, no key, or output invalid even after the repair attempt
            reason = "invalid_output" if "validation_error" in (exc.details or {}) else "ai_unavailable"
        except Exception:  # noqa: BLE001 - schema/parse/unexpected errors never reach the student
            log.exception("Progress report generation failed")
            reason = "invalid_output"
        if reason:
            report = self.fallback_report(m, period, chunks)
            out.update(status="fallback", generated_by="deterministic", fallback_reason=reason,
                       notice={"ai_unavailable": "The AI service is unavailable right now, so this report was built "
                                                 "directly from your verified learning records.",
                               "invalid_output": "The AI response could not be verified, so this report was built directly "
                                                 "from your verified learning records.",
                               "unverified_metrics": "The AI response contained figures that do not match your records, so "
                                                     "this report was built directly from your verified learning records.",
                               "unsafe_output": "The AI response was withheld for safety, so this report was built directly "
                                                "from your verified learning records.",
                               "unsupported_claims": "The AI response made claims your records do not support, so this report "
                                                     "was built directly from your verified learning records."}[reason])
        else:
            out.update(status="limited" if level == "limited" else "complete", generated_by="ai")
        used = report.pop("_used", [])
        out["references"] = _refs(chunks, used)
        out["report"] = report
        out["limitations"] = list(dict.fromkeys(limitations + report.pop("limitations", [])))
        return out

    def _prompt(self, m: dict, level: str, period: dict, scope_label: str, chunks: list[RetrievedChunk]) -> str:
        def fmt(v, suffix=""):
            return "not measured" if v is None else f"{v}{suffix}"
        lines = [f"- graded assessments/assignments: {m['graded_assessments']} (average score {fmt(m['average_score'], '%')})",
                 f"- RL activities completed: {m['rl_activities_completed']} (average learning gain "
                 f"{fmt(m['average_learning_gain'], '%')}, average reward {fmt(m['average_reward'])})",
                 f"- AI conversation checks completed: {m['conversations_completed']}",
                 f"- answers submitted: {m['answers_submitted']} on {m['active_days']} day(s), accuracy {fmt(m['answer_accuracy'], '%')}"]
        for x in m["mastery"]:
            lines.append(f"- {x['subject']}: overall mastery {x['overall']['note']}; theoretical {x['theoretical_knowledge']['note']}; "
                         f"conceptual {x['conceptual_understanding']['note']}; practical {x['practical_skills']['note']}")
        cats = topic_categories(m)
        topics = "\n".join(f"- {t['topic']} ({t['subject']}): {t['score']}% over {t['answers']} answer(s)"
                           for t in m["topic_performance"]) or "(no topic-level results)"
        topics += ("\nEVIDENCE BANDS (decided by the system): STRENGTH = " + (", ".join(cats["strength"]) or "none")
                   + "; DEVELOPING = " + (", ".join(cats["developing"]) or "none") + "; WEAK = " + (", ".join(cats["weak"]) or "none"))
        return P.PROGRESS_REPORT_USER.format(period_label=period["label"], subject_scope=scope_label, history_level=level,
                                             metrics="\n".join(lines), topics=topics, context=format_context(chunks))

    def _validate(self, ai: WeeklyReportOut, m: dict, period: dict, chunks: list[RetrievedChunk], subjects: list[dict],
                  limitations: list[str]) -> tuple[dict, str | None]:
        data = ai.model_dump()
        texts = ([data["overview"]] + data["achievements"] + data["strengths"] + data["improvements"] + data["next_week_plan"]
                 + data["limitations"] + [r["topic"] + " " + r["recommendation"] for r in data["revision"]])
        if _contains_secret(texts):
            return {}, "unsafe_output"
        claims = [data["overview"]] + data["achievements"] + data["strengths"] + data["improvements"] + data["limitations"]
        bad = _unverified_numbers(claims, _allowed_numbers(m, period))
        plan_bad = [t for t in NUMBER_RE.findall(" ".join(data["next_week_plan"] + [r["recommendation"] for r in data["revision"]]))
                    if float(t) > 10 and not any(abs(float(t) - a) <= 0.05 for a in _allowed_numbers(m, period))]
        if bad or plan_bad:
            log.warning("Progress report rejected: unverified numbers %s", (bad + plan_bad)[:5])
            return {}, "unverified_metrics"
        cats = topic_categories(m)
        strong = [t.lower() for t in cats["strength"]]
        others = [t.lower() for t in cats["developing"] + cats["weak"]]
        for sentence in re.split(r"(?<=[.!?])\s+|\n", " ".join([data["overview"]] + data["achievements"])):
            low = sentence.lower()
            if PRAISE_RE.search(sentence) and any(t in low or t.split()[0] in low for t in others) \
                    and not any(t in low for t in strong):
                log.warning("Progress report rejected: praise for a topic without strength evidence")
                return {}, "unsupported_claims"
        kept = [x for x in data["strengths"] if any(t in x.lower() or t.split()[0] in x.lower() for t in strong)]
        if len(kept) < len(data["strengths"]):
            limitations.append("Strengths are listed only for topics with strong evidence this period (high scores over "
                               "at least two answers).")
        data["strengths"] = kept
        plan = [x for x in data["next_week_plan"] if not EXTERNAL_RE.search(x)]
        if len(plan) < len(data["next_week_plan"]):
            limitations.append("Plan steps that pointed to outside resources were removed; use your course PDFs and the "
                               "platform's learning activities.")
        real = [x for x in plan if not NONEXISTENT_FEATURE_RE.search(x)]
        if len(real) < len(plan):
            limitations.append("Plan steps that referred to features this platform does not have were removed.")
        plan = real
        data["next_week_plan"] = plan or ["Start the next RL-recommended activity from Next Activity (RL)."]
        known = {t["topic"].lower() for t in m["topic_performance"]} | {t["name"].lower() for s in subjects for t in s.get("topics", [])}
        revision, used, dropped = [], [], 0
        for r in data["revision"]:
            refs = [n for n in r["source_refs"] if 1 <= n <= len(chunks)]
            if (not chunks or not refs or not _topic_known(r["topic"], known)
                    or EXTERNAL_RE.search(r["recommendation"]) or NONEXISTENT_FEATURE_RE.search(r["recommendation"])):
                dropped += 1
                continue
            revision.append({**r, "source_refs": refs})
            used.extend(refs)
        if dropped:
            limitations.append(f"{dropped} AI revision suggestion(s) were removed because they did not cite valid course "
                               "material or did not match your topics.")
        data["revision"] = revision
        data["_used"] = used
        return data, None
