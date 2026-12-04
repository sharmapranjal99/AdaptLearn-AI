"""Conversational assessment sessions: lifecycle, persistence and evidence accounting.

Collection `conversational_assessments`:
  {student_id, subject_id, mode, status(active|completed|abandoned), topic_ids, difficulties,
   topic_state{topic_id: {difficulty, asked, evaluated, ratios, dimensions_done}},
   turns[{role(ai|student), text, question?, evaluation?, counted, at}],
   pending_question, non_answer_streak, summary?, topic_results?, created_at, completed_at}
"""
from __future__ import annotations

from bson import ObjectId
from pymongo.database import Database

from app.agents import orchestrator
from app.agents.conversational_agent import (MAX_REASKS_PER_QUESTION, MAX_TURNS_WITHOUT_ANSWER, ConversationalAssessmentAgent,
                                            _step)
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.database import collections as C
from app.services import profile_service
from app.services.access import find_topic
from app.services.llm_service import get_llm
from app.utils.common import utcnow


def _agent() -> ConversationalAssessmentAgent:
    return ConversationalAssessmentAgent(get_llm())


def start(db: Database, student: dict, subject: dict, topic_ids: list[str], difficulties: str, mode: str) -> dict:
    profile = profile_service.ensure_profile(db, student["_id"], subject)
    if topic_ids:
        topics = [find_topic(subject, t) for t in dict.fromkeys(topic_ids)]
    else:  # student didn't pick: start with the least-known topics (unknown/estimated first, then weakest)
        est = profile.get("topic_estimates") or {}
        order = {"unknown": 0, "estimated": 1, "measured": 2}
        ranked = sorted(subject["topics"], key=lambda t: (order.get((est.get(t["id"]) or {}).get("status", "unknown"), 0),
                                                          (est.get(t["id"]) or {}).get("estimate") or 0))
        topics = ranked[: (1 if mode == "learning_check" else 3)]
    if mode == "learning_check":
        topics = topics[:1]
    if not topics:
        raise ValidationFailed("This subject has no topics")
    agent = _agent()
    session = {
        "_id": ObjectId(), "student_id": student["_id"], "subject_id": subject["_id"], "subject_name": subject["name"],
        "mode": mode, "status": "active", "topic_ids": [t["id"] for t in topics], "difficulties": difficulties.strip(),
        "topic_state": agent.initial_topic_state(topics, profile), "turns": [], "non_answer_streak": 0,
        "created_at": utcnow(), "updated_at": utcnow(),
    }
    target = agent.plan_next(session)
    out = agent.opening(db, session, subject, target)  # LLM failure -> 503 before anything is persisted
    q = agent.question_record(out.question)
    session["topic_state"][q["topic_id"]]["asked"] += 1
    session["turns"].append({"role": "ai", "text": out.message, "question": q, "at": utcnow()})
    session["pending_question"] = q
    db[C.CONVERSATIONAL_ASSESSMENTS].insert_one(session)
    return session


def _load_active(db: Database, session_id: ObjectId, student_id: ObjectId) -> dict:
    s = db[C.CONVERSATIONAL_ASSESSMENTS].find_one({"_id": session_id, "student_id": student_id})
    if not s:
        raise NotFoundError("Conversation not found")
    if s["status"] != "active":
        raise ConflictError("This conversation has already ended")
    return s


def reply(db: Database, student: dict, subject: dict, session_id: ObjectId, message: str, confidence: int | None) -> dict:
    session = _load_active(db, session_id, student["_id"])
    q = session.get("pending_question")
    if not q:
        raise ConflictError("There is no open question in this conversation")
    agent = _agent()

    # Coverage target if this turn counts as an answer (plan on a copy with the answer counted).
    provisional = {**session, "topic_state": {k: {**v} for k, v in session["topic_state"].items()}}
    provisional["topic_state"][q["topic_id"]]["evaluated"] += 1
    next_target = agent.plan_next(provisional)
    allow_follow_up = next_target is not None and not q.get("is_follow_up")
    # each question may be re-phrased once; after that the teacher moves on (no repetitive questioning)
    streak_ok = session.get("non_answer_streak", 0) + 1 < MAX_TURNS_WITHOUT_ANSWER
    allow_repeat = streak_ok and q.get("reasks", 0) < MAX_REASKS_PER_QUESTION
    skip_target = None
    if streak_ok and not allow_repeat:
        skipped = {**session, "topic_state": {k: {**v, "dimensions_done": list(v["dimensions_done"])}
                                              for k, v in session["topic_state"].items()}}
        skipped["topic_state"][q["topic_id"]]["dimensions_done"].append(q["dimension"])
        skip_target = agent.plan_next(skipped)
    out = agent.respond(db, session, subject, q, message, next_target, allow_follow_up, allow_repeat, skip_target)
    ev = out.evaluation.model_dump()

    now = utcnow()
    session["turns"].append({"role": "student", "text": message[:4000], "confidence": confidence, "at": now})
    ts = session["topic_state"][q["topic_id"]]
    counted = bool(ev["is_answer"])
    ratio = round(ev["awarded_points"] / q["max_points"], 4) if q["max_points"] else 0.0
    if counted:
        agent.record_evidence(db, session, q, ev, message, confidence)
        ts["evaluated"] += 1
        ts["ratios"].append(ratio)
        if q["dimension"] not in ts["dimensions_done"]:
            ts["dimensions_done"].append(q["dimension"])
        ts["difficulty"] = _step(ts["difficulty"], ratio)
        session["non_answer_streak"] = 0
    else:
        session["non_answer_streak"] = session.get("non_answer_streak", 0) + 1

    # Enforce the branch actually taken; the planner owns topic/dimension/difficulty.
    nq = out.next_question
    reasks = 0
    if not counted:
        if nq and allow_repeat:
            # a re-phrase keeps the original follow-up status (it must not use up the follow-up)
            target = {"topic_id": q["topic_id"], "dimension": q["dimension"], "difficulty": q["difficulty"],
                      "follow_up": bool(q.get("is_follow_up"))}
            out.next_question = agent._pin(nq, target)
            reasks = q.get("reasks", 0) + 1
        elif nq and skip_target:
            if q["dimension"] not in ts["dimensions_done"]:
                ts["dimensions_done"].append(q["dimension"])  # covered without evidence; don't ask it again
            out.next_question = agent._pin(nq, skip_target)
        else:
            out.next_question = None
    elif nq is not None and nq.is_follow_up and allow_follow_up and nq.topic_id == q["topic_id"]:
        target = {"topic_id": q["topic_id"], "dimension": q["dimension"], "difficulty": ts["difficulty"], "follow_up": True}
        out.next_question = agent._pin(nq, target)
    elif next_target is not None and nq is not None:
        out.next_question = agent._pin(nq, {**next_target, "difficulty": session["topic_state"][next_target["topic_id"]]["difficulty"]})
    else:
        out.next_question = None  # sufficient evidence collected (or the model chose to close)

    turn = {"role": "ai", "text": out.message, "evaluation": {**ev, "ratio": ratio, "counted": counted,
                                                               "question_id": q["id"]}, "at": utcnow()}
    finished = out.next_question is None
    if not finished:
        nq = agent.question_record(out.next_question)
        nq["reasks"] = reasks
        session["topic_state"][nq["topic_id"]]["asked"] += 1
        turn["question"] = nq
        session["pending_question"] = nq
    else:
        session["pending_question"] = None
    session["turns"].append(turn)
    db[C.CONVERSATIONAL_ASSESSMENTS].update_one({"_id": session["_id"]}, {"$set": {
        "turns": session["turns"], "topic_state": session["topic_state"], "pending_question": session["pending_question"],
        "non_answer_streak": session["non_answer_streak"], "updated_at": utcnow()}})
    if finished:
        return finish(db, student, subject, session["_id"])
    return db[C.CONVERSATIONAL_ASSESSMENTS].find_one({"_id": session["_id"]})


def finish(db: Database, student: dict, subject: dict, session_id: ObjectId, abandoned: bool = False) -> dict:
    session = db[C.CONVERSATIONAL_ASSESSMENTS].find_one({"_id": session_id, "student_id": student["_id"]})
    if not session:
        raise NotFoundError("Conversation not found")
    if session["status"] != "active":
        return session  # idempotent
    state = orchestrator.run("conversation_finish", {
        "db": db, "student_id": student["_id"], "subject": subject, "conversation": session, "abandoned": abandoned,
    })
    db[C.CONVERSATIONAL_ASSESSMENTS].update_one({"_id": session_id}, {"$set": {
        "status": "abandoned" if abandoned else "completed", "completed_at": utcnow(), "pending_question": None,
        "summary": state.get("conversation_summary"), "topic_results": state.get("topic_results"),
        "workflow_trace": state.get("trace", []), "workflow_errors": state.get("errors", [])}})
    return db[C.CONVERSATIONAL_ASSESSMENTS].find_one({"_id": session_id})


def evaluated_turns(session: dict) -> list[dict]:
    out = []
    pending = {}
    for t in session["turns"]:
        if t["role"] == "ai" and t.get("evaluation") and t["evaluation"].get("counted"):
            q = pending.get(t["evaluation"]["question_id"]) or {}
            out.append({**t["evaluation"], "topic_id": q.get("topic_id"),
                        "topic_name": session["topic_state"].get(q.get("topic_id"), {}).get("name"),
                        "dimension": q.get("dimension"), "difficulty": q.get("difficulty"),
                        "max_points": q.get("max_points"), "question": q.get("question")})
        if t["role"] == "ai" and t.get("question"):
            pending[t["question"]["id"]] = t["question"]
    return out


def public_session(session: dict) -> dict:
    """Strip hidden model answers/rubrics from questions before returning to the student."""
    s = dict(session)
    turns = []
    for t in s.get("turns", []):
        t = dict(t)
        if t.get("question"):
            q = t["question"]
            t["question"] = {k: q[k] for k in ("id", "topic_id", "dimension", "difficulty", "question", "is_follow_up")}
        if t.get("evaluation"):
            e = t["evaluation"]
            t["evaluation"] = {k: e.get(k) for k in ("counted", "ratio", "awarded_points", "misconception", "feedback")}
        turns.append(t)
    s["turns"] = turns
    if s.get("pending_question"):
        q = s["pending_question"]
        s["pending_question"] = {k: q[k] for k in ("id", "topic_id", "dimension", "difficulty", "question", "is_follow_up")}
    _, hi, _ = ConversationalAssessmentAgent.limits(s) if s.get("topic_state") else (0, 1, 1)
    evaluated = sum(v["evaluated"] for v in s.get("topic_state", {}).values())
    s["progress"] = {"evaluated": evaluated, "target": hi, "percent": round(100 * min(evaluated, hi) / hi) if hi else 0}
    return s
