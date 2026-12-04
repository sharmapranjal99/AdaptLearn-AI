from __future__ import annotations

from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.agents import orchestrator
from app.api.deps import get_current_user, student_only
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationFailed
from app.core.rate_limit import rate_limit
from app.database import collections as C
from app.database.mongo import get_db
from app.schemas.requests import AssessmentGenerate, AssessmentSubmit
from app.services import profile_service
from app.services import questions as qsvc
from app.services.access import find_topic, get_authorised_student, get_subject, require_enrolled_student
from app.utils.common import oid, serialize, utcnow

router = APIRouter(prefix="/api/assessments", tags=["Assessments"])


@router.post("/generate", status_code=201, dependencies=[Depends(rate_limit("ai"))])
def generate(body: AssessmentGenerate, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    subject = get_subject(db, body.subject_id, active_only=True)
    require_enrolled_student(user, subject)
    topics = [find_topic(subject, t) for t in dict.fromkeys(body.topic_ids)]
    profile = profile_service.ensure_profile(db, user["_id"], subject)
    count = len(topics) * body.questions_per_topic
    state = orchestrator.run("assignment", {
        "db": db, "student_id": user["_id"], "subject": subject, "topics": topics, "difficulty": body.difficulty,
        "count": count, "types": list(body.question_types), "profile": profile,
        "purpose": "initial diagnostic assessment measuring theoretical, conceptual and practical understanding per topic",
    })
    qs = state.get("generated") or []
    if not qs:
        raise ValidationFailed("No questions could be generated; please retry.")
    now = utcnow()
    doc = {"student_id": user["_id"], "subject_id": subject["_id"], "subject_name": subject["name"], "kind": "diagnostic",
           "title": f"Diagnostic: {', '.join(t['name'] for t in topics)}"[:150], "topic_ids": [t["id"] for t in topics],
           "difficulty": body.difficulty, "question_ids": [q["_id"] for q in qs], "status": "in_progress",
           "pre_scores": {t["id"]: (profile.get("topic_scores") or {}).get(t["id"], {}).get("score") for t in topics},
           "created_at": now, "workflow_trace": state.get("trace", [])}
    doc["_id"] = db[C.ASSESSMENTS].insert_one(doc).inserted_id
    out = serialize({k: v for k, v in doc.items() if k not in ("question_ids", "workflow_trace")})
    out["questions"] = [serialize(qsvc.public_question(q)) for q in qs]
    return out


@router.post("/submit", dependencies=[Depends(rate_limit("ai"))])
def submit(body: AssessmentSubmit, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    aid = oid(body.assessment_id, "Assessment")
    claimed = db[C.ASSESSMENTS].find_one_and_update(
        {"_id": aid, "student_id": user["_id"], "status": "in_progress"}, {"$set": {"status": "grading"}})
    if not claimed:
        existing = db[C.ASSESSMENTS].find_one({"_id": aid, "student_id": user["_id"]})
        if not existing:
            raise NotFoundError("Assessment not found")
        raise ConflictError("This assessment has already been submitted")
    try:
        subject = get_subject(db, claimed["subject_id"])
        questions = qsvc.load_questions(db, claimed["question_ids"])
        valid_ids = {str(q["_id"]) for q in questions}
        answers = {a.question_id: a.model_dump() for a in body.answers if a.question_id in valid_ids}
        state = orchestrator.run("assessment", {
            "db": db, "student_id": user["_id"], "subject": subject, "kind": "diagnostic assessment", "event_id": aid,
            "event_type": "assessment", "questions": questions, "answers": answers,
            "previous_scores": claimed.get("pre_scores") or {}, "plan_if_missing": True,
        })
    except Exception:
        db[C.ASSESSMENTS].update_one({"_id": aid}, {"$set": {"status": "in_progress"}})
        raise
    result = state["result"].to_dict()
    db[C.ASSESSMENTS].update_one({"_id": aid}, {"$set": {
        "status": "completed", "completed_at": utcnow(), "time_spent_seconds": body.time_spent_seconds, "result": result,
        "workflow_trace": (claimed.get("workflow_trace") or []) + state.get("trace", []), "workflow_errors": state.get("errors", []),
    }})
    return _report(db, db[C.ASSESSMENTS].find_one({"_id": aid}), extra={
        "profile_updated": True, "roadmap_created": bool(state.get("roadmap")), "analysis": state.get("analysis"),
        "workflow_trace": state.get("trace", []), "warnings": [e["message"] for e in state.get("errors", [])],
    })


def _report(db: Database, a: dict, extra: dict | None = None) -> dict:
    qs = qsvc.load_questions(db, a["question_ids"])
    completed = a["status"] == "completed"
    out = serialize({k: v for k, v in a.items() if k != "question_ids"})
    out["questions"] = [serialize(qsvc.revealed_question(q) if completed else qsvc.public_question(q)) for q in qs]
    if extra:
        out.update(serialize(extra))
    return out


@router.get("/history")
def history(student_id: str | None = None, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    if user["role"] == "student":
        sid = user["_id"]
    else:
        if not student_id:
            raise ForbiddenError("student_id is required")
        sid = get_authorised_student(db, user, student_id)["_id"]
    rows = db[C.ASSESSMENTS].find({"student_id": sid}, {"question_ids": 0, "result.items": 0, "workflow_trace": 0}).sort("created_at", DESCENDING).limit(100)
    return serialize(list(rows))


@router.get("/{assessment_id}")
def get_report(assessment_id: str, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    a = db[C.ASSESSMENTS].find_one({"_id": oid(assessment_id, "Assessment")})
    if not a:
        raise NotFoundError("Assessment not found")
    get_authorised_student(db, user, a["student_id"])
    return _report(db, a)
