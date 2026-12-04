"""Reinforcement-learning endpoints + learning-activity delivery.

POST /api/rl/recommend   -> policy selects an activity for the student's current state
POST /api/activities/{id}/content -> Curriculum agent delivers the selected activity
POST /api/rl/feedback    -> student submits the activity; Evaluation agent grades it,
                            Adaptation agent computes the reward and updates the policy
"""
from __future__ import annotations

from bson import ObjectId
from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.agents import orchestrator
from app.agents.evaluation_agent import AssessmentEvaluationAgent
from app.api.deps import get_current_user, student_only
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationFailed
from app.core.rate_limit import rate_limit
from app.database import collections as C
from app.database.mongo import get_db
from app.reinforcement_learning import service as rl
from app.reinforcement_learning.actions import ACTION_BY_KEY, ACTIONS
from app.schemas.requests import BaselineSubmit, RecommendRequest, RLFeedbackRequest
from app.services import profile_service
from app.services import questions as qsvc
from app.services.access import find_topic, get_authorised_student, get_subject, require_enrolled_student
from app.services.llm_service import get_llm
from app.utils.common import oid, serialize, utcnow

router = APIRouter(prefix="/api/rl", tags=["Reinforcement Learning"])
activities = APIRouter(prefix="/api/activities", tags=["Learning Activities"])


def _interaction_out(i: dict) -> dict:
    out = serialize({k: v for k, v in i.items() if k != "context_vector"})
    out["action_label"] = ACTION_BY_KEY[i["action"]]["label"]
    out["action_description"] = ACTION_BY_KEY[i["action"]]["description"]
    return out


@router.get("/actions")
def actions():
    return ACTIONS


@router.post("/recommend")
def recommend(body: RecommendRequest, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    subject = get_subject(db, body.subject_id, active_only=True)
    require_enrolled_student(user, subject)
    profile_service.ensure_profile(db, user["_id"], subject)
    return _interaction_out(rl.recommend(db, user["_id"], subject, body.topic_id))


@router.post("/feedback", dependencies=[Depends(rate_limit("ai"))])
def feedback(body: RLFeedbackRequest, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    interaction = db[C.RL_INTERACTIONS].find_one({"_id": oid(body.interaction_id, "Interaction"), "student_id": user["_id"]})
    if not interaction:
        raise NotFoundError("Recommendation not found")
    if interaction["status"] != "recommended":
        raise ConflictError("Feedback for this recommendation has already been recorded")
    activity = db[C.LEARNING_ACTIVITIES].find_one({"_id": interaction["activity_id"]})
    if not activity or activity["status"] != "ready" or not activity.get("question_ids"):
        raise ValidationFailed("Start the activity (load its content) before submitting")
    subject = get_subject(db, interaction["subject_id"])
    questions = qsvc.load_questions(db, activity["question_ids"])
    valid = {str(q["_id"]) for q in questions}
    answers = {a.question_id: a.model_dump() for a in body.answers if a.question_id in valid}
    pre = {interaction["topic_id"]: interaction.get("pre_score")}
    state = orchestrator.run("learning_loop", {
        "db": db, "student_id": user["_id"], "subject": subject, "kind": f"{activity['action']} activity check",
        "questions": questions, "answers": answers, "previous_scores": pre, "interaction": interaction, "activity": activity,
    })
    result = state["result"].to_dict()
    db[C.LEARNING_ACTIVITIES].update_one({"_id": activity["_id"]}, {"$set": {
        "status": "completed", "completed_at": utcnow(), "result": result, "time_spent_seconds": body.time_spent_seconds,
        "reward": state["interaction"]["reward"]}})
    return serialize({
        "interaction": _interaction_out(state["interaction"]),
        "result": result,
        "questions": [qsvc.revealed_question(q) for q in questions],
        "curriculum_adjusted": bool(state.get("roadmap")),
        "replan_reason": state.get("replan_reason"),
        "next_recommendation": _interaction_out(state["next_recommendation"]) if state.get("next_recommendation") else None,
        "workflow_trace": state.get("trace", []),
        "warnings": [e["message"] for e in state.get("errors", [])],
    })


@router.get("/history")
def history(student_id: str | None = None, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    if user["role"] == "student":
        sid = user["_id"]
    else:
        if not student_id:
            raise ForbiddenError("student_id is required")
        sid = get_authorised_student(db, user, student_id)["_id"]
    return serialize(rl.history(db, sid))


@router.get("/policy-stats")
def policy_stats(scope: str = "auto", user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    """Students see their own activity effectiveness plus the global policy summary; staff see global stats."""
    glob = rl.policy_stats(db, None)
    if user["role"] == "student":
        return {"global": glob, "mine": rl.policy_stats(db, user["_id"])}
    return {"global": glob}


# ---------------------------------------------------------------- activities
@activities.get("")
def list_activities(user: dict = Depends(student_only), db: Database = Depends(get_db)):
    rows = db[C.LEARNING_ACTIVITIES].find({"student_id": user["_id"]}, {"content": 0, "question_ids": 0, "result.items": 0}).sort("created_at", DESCENDING).limit(100)
    out = []
    for r in rows:
        item = serialize(r)
        item["action_label"] = ACTION_BY_KEY[r["action"]]["label"]
        out.append(item)
    return out


@activities.get("/{activity_id}")
def get_activity(activity_id: str, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    a = db[C.LEARNING_ACTIVITIES].find_one({"_id": oid(activity_id, "Activity"), "student_id": user["_id"]})
    if not a:
        raise NotFoundError("Activity not found")
    interaction = db[C.RL_INTERACTIONS].find_one({"_id": a["interaction_id"]})
    out = serialize({k: v for k, v in a.items() if k != "question_ids"})
    if a["status"] == "completed" and a.get("question_ids"):
        out["questions"] = serialize([qsvc.revealed_question(q) for q in qsvc.load_questions(db, a["question_ids"])])
    out["interaction"] = _interaction_out(interaction) if interaction else None
    return out


@activities.post("/{activity_id}/content", dependencies=[Depends(rate_limit("ai"))])
def deliver(activity_id: str, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    a = db[C.LEARNING_ACTIVITIES].find_one({"_id": oid(activity_id, "Activity"), "student_id": user["_id"]})
    if not a:
        raise NotFoundError("Activity not found")
    if a["status"] in ("ready", "completed") and a.get("content"):
        return serialize({k: v for k, v in a.items() if k != "question_ids"})
    subject = get_subject(db, a["subject_id"])
    topic = find_topic(subject, a["topic_id"])
    profile = profile_service.ensure_profile(db, user["_id"], subject)
    state = orchestrator.run("delivery", {"db": db, "student_id": user["_id"], "subject": subject, "topic": topic,
                                          "activity": a, "profile": profile})
    d = state.get("delivery")
    if not d:
        msg = (state.get("errors") or [{"message": "Activity could not be generated"}])[-1]["message"]
        raise ValidationFailed(msg)
    db[C.LEARNING_ACTIVITIES].update_one({"_id": a["_id"]}, {"$set": {
        "content": d["content"], "question_ids": d["question_ids"], "status": "ready", "started_at": utcnow(),
        "workflow_trace": state.get("trace", [])}})
    a = db[C.LEARNING_ACTIVITIES].find_one({"_id": a["_id"]})
    return serialize({k: v for k, v in a.items() if k != "question_ids"})


# ---------------------------------------------------------------- optional baseline check
@activities.post("/{activity_id}/baseline", dependencies=[Depends(rate_limit("ai"))])
def baseline_questions(activity_id: str, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    """Two short open-ended questions that establish a measured pre-score when none exists.
    Optional: the student may skip it (learning gain is then reported as unavailable)."""
    a = db[C.LEARNING_ACTIVITIES].find_one({"_id": oid(activity_id, "Activity"), "student_id": user["_id"]})
    if not a:
        raise NotFoundError("Activity not found")
    it = db[C.RL_INTERACTIONS].find_one({"_id": a["interaction_id"]})
    if it.get("pre_score") is not None:
        return {"needed": False, "pre_score": it["pre_score"], "questions": []}
    if it["status"] != "recommended":
        raise ConflictError("This activity is already completed")
    if a.get("baseline_question_ids"):
        qs = qsvc.load_questions(db, a["baseline_question_ids"])
    else:
        subject = get_subject(db, a["subject_id"])
        topic = find_topic(subject, a["topic_id"])
        profile = profile_service.ensure_profile(db, user["_id"], subject)
        state = orchestrator.run("assignment", {
            "db": db, "student_id": user["_id"], "subject": subject, "topics": [topic], "difficulty": "auto",
            "count": 2, "types": ["conceptual", "scenario"] + (["problem_solving"] if topic.get("has_practical", True) else []),
            "profile": profile, "purpose": "very short, friendly baseline check of what the student already knows "
                                           "(answer in a few sentences; 'not sure yet' is fine)",
        })
        qs = state.get("generated") or []
        if not qs:
            raise ValidationFailed("Could not create a baseline check; you can skip it and continue.")
        db[C.LEARNING_ACTIVITIES].update_one({"_id": a["_id"]}, {"$set": {"baseline_question_ids": [q["_id"] for q in qs],
                                                                          "baseline_status": "offered"}})
    return {"needed": True, "questions": serialize([qsvc.public_question(q) for q in qs])}


@activities.post("/{activity_id}/baseline/submit", dependencies=[Depends(rate_limit("ai"))])
def baseline_submit(activity_id: str, body: BaselineSubmit, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    a = db[C.LEARNING_ACTIVITIES].find_one({"_id": oid(activity_id, "Activity"), "student_id": user["_id"]})
    if not a or not a.get("baseline_question_ids"):
        raise NotFoundError("No baseline check was started for this activity")
    it = db[C.RL_INTERACTIONS].find_one({"_id": a["interaction_id"]})
    if it.get("pre_score") is not None:
        raise ConflictError("A baseline already exists for this activity")
    subject = get_subject(db, a["subject_id"])
    questions = qsvc.load_questions(db, a["baseline_question_ids"])
    valid = {str(q["_id"]) for q in questions}
    answers = {x.question_id: x.model_dump() for x in body.answers if x.question_id in valid}
    agent = AssessmentEvaluationAgent(get_llm())
    result = agent.evaluate(questions, answers)
    if result.attempted == 0:
        raise ValidationFailed("Answer at least one question, or skip the baseline check")
    event_id = ObjectId()
    AssessmentEvaluationAgent.record_answers(db, user["_id"], subject["_id"], event_id, "baseline", result, source="baseline_check")
    pre = result.topic_scores.get(a["topic_id"], {}).get("score", result.overall_score)
    rl.set_baseline(db, it["_id"], pre, "baseline_check")
    profile_service.recompute_profile(db, user["_id"], subject)
    db[C.LEARNING_ACTIVITIES].update_one({"_id": a["_id"]}, {"$set": {"baseline_status": "measured", "baseline_result": result.to_dict()}})
    return {"pre_score": pre, "result": serialize(result.to_dict()),
            "questions": serialize([qsvc.revealed_question(q) for q in questions])}


@activities.post("/{activity_id}/baseline/skip")
def baseline_skip(activity_id: str, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    res = db[C.LEARNING_ACTIVITIES].update_one(
        {"_id": oid(activity_id, "Activity"), "student_id": user["_id"], "baseline_status": {"$in": ["missing", "offered"]}},
        {"$set": {"baseline_status": "skipped"}})
    return {"skipped": bool(res.modified_count),
            "note": "Learning gain for this activity will be reported as unavailable and recommendations will not be "
                    "updated from it; your answers will still update your knowledge profile."}
