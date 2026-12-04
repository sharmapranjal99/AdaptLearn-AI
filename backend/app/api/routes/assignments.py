from __future__ import annotations

from bson import ObjectId
from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.agents import orchestrator
from app.api.deps import get_current_user, student_only, teacher_or_admin
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationFailed
from app.core.rate_limit import rate_limit
from app.database import collections as C
from app.database.mongo import get_db
from app.schemas.requests import AssignmentGenerate, AssignmentReview, AssignmentSubmit
from app.services import profile_service
from app.services import questions as qsvc
from app.services.access import find_topic, get_subject, is_enrolled, require_enrolled_student, teacher_subject_ids, teaches
from app.services.notifications import notify_many
from app.utils.common import oid, serialize, utcnow

router = APIRouter(prefix="/api/assignments", tags=["Assignments"])


def _visible_to_student(a: dict, user: dict) -> bool:
    if a["status"] == "personal":
        return a.get("student_id") == user["_id"]
    return a["status"] == "published" and a["subject_id"] in user.get("enrolled_subject_ids", [])


def _load_for(db: Database, assignment_id: str, user: dict) -> dict:
    a = db[C.ASSIGNMENTS].find_one({"_id": oid(assignment_id, "Assignment")})
    if not a:
        raise NotFoundError("Assignment not found")
    if user["role"] == "student":
        if not _visible_to_student(a, user):
            raise NotFoundError("Assignment not found")
    elif user["role"] == "teacher":
        if a["status"] == "personal" or not teaches(user, get_subject(db, a["subject_id"])):
            raise ForbiddenError("You do not have access to this assignment")
    return a


@router.post("/generate", status_code=201, dependencies=[Depends(rate_limit("ai"))])
def generate(body: AssignmentGenerate, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    subject = get_subject(db, body.subject_id, active_only=True)
    if user["role"] == "student":
        require_enrolled_student(user, subject)
        profile = profile_service.ensure_profile(db, user["_id"], subject)
        status, student_id = "personal", user["_id"]
    else:
        if not teaches(user, subject):
            raise ForbiddenError("You do not teach this subject")
        profile, status, student_id = None, "draft", None
        if body.difficulty == "auto":
            raise ValidationFailed("Choose an explicit difficulty for class-wide assignments")
    topics = [find_topic(subject, t) for t in dict.fromkeys(body.topic_ids)]
    state = orchestrator.run("assignment", {
        "db": db, "student_id": student_id, "subject": subject, "topics": topics, "difficulty": body.difficulty,
        "count": body.question_count, "types": list(body.question_types), "profile": profile,
        "purpose": "graded assignment" if status == "draft" else "personalised practice assignment",
    })
    qs = state.get("generated") or []
    if not qs:
        raise ValidationFailed("No questions could be generated; please retry.")
    now = utcnow()
    doc = {
        "title": body.title or f"{subject['name']}: {', '.join(t['name'] for t in topics)}"[:150], "subject_id": subject["_id"],
        "subject_name": subject["name"], "topic_ids": [t["id"] for t in topics], "topic_names": [t["name"] for t in topics],
        "difficulty": body.difficulty, "question_types": list(body.question_types), "question_ids": [q["_id"] for q in qs],
        "question_count": len(qs), "time_limit_minutes": body.time_limit_minutes, "status": status, "student_id": student_id,
        "created_by": user["_id"], "created_by_role": user["role"], "review": None, "created_at": now, "updated_at": now,
        "workflow_trace": state.get("trace", []),
    }
    doc["_id"] = db[C.ASSIGNMENTS].insert_one(doc).inserted_id
    return _detail(db, doc, user)


def _detail(db: Database, a: dict, user: dict) -> dict:
    qs = qsvc.load_questions(db, a["question_ids"])
    out = serialize({k: v for k, v in a.items() if k not in ("question_ids", "workflow_trace")})
    sub = None
    if user["role"] == "student":
        sub = db[C.SUBMISSIONS].find_one({"assignment_id": a["_id"], "student_id": user["_id"]})
    reveal = user["role"] != "student" or sub is not None
    out["questions"] = [serialize(qsvc.revealed_question(q) if reveal else qsvc.public_question(q)) for q in qs]
    out["submission"] = serialize(sub) if sub else None
    return out


@router.get("")
def list_assignments(subject_id: str | None = None, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    proj = {"question_ids": 0, "workflow_trace": 0}
    if user["role"] == "student":
        q: dict = {"$or": [{"status": "published", "subject_id": {"$in": user.get("enrolled_subject_ids", [])}},
                           {"status": "personal", "student_id": user["_id"]}]}
        if subject_id:
            q["subject_id"] = oid(subject_id, "Subject")
        rows = list(db[C.ASSIGNMENTS].find(q, proj).sort("created_at", DESCENDING).limit(200))
        subs = {s["assignment_id"]: s for s in db[C.SUBMISSIONS].find({"student_id": user["_id"]}, {"assignment_id": 1, "result.overall_score": 1, "created_at": 1})}
        out = []
        for a in rows:
            s = subs.get(a["_id"])
            item = serialize(a)
            item["submitted"] = s is not None
            item["score"] = (s or {}).get("result", {}).get("overall_score")
            out.append(item)
        return out
    sids = teacher_subject_ids(db, user)
    q = {"subject_id": {"$in": sids}, "status": {"$ne": "personal"}}
    if subject_id:
        q["subject_id"] = oid(subject_id, "Subject")
        if q["subject_id"] not in sids:
            raise ForbiddenError("You do not teach this subject")
    rows = list(db[C.ASSIGNMENTS].find(q, proj).sort("created_at", DESCENDING).limit(200))
    stats = {r["_id"]: r for r in db[C.SUBMISSIONS].aggregate([
        {"$match": {"assignment_id": {"$in": [a["_id"] for a in rows]}}},
        {"$group": {"_id": "$assignment_id", "count": {"$sum": 1}, "avg": {"$avg": "$result.overall_score"}}}])}
    out = []
    for a in rows:
        item = serialize(a)
        st = stats.get(a["_id"], {})
        item["submission_count"] = st.get("count", 0)
        item["average_score"] = round(st["avg"], 1) if st.get("avg") is not None else None
        out.append(item)
    return out


@router.get("/{assignment_id}")
def get_assignment(assignment_id: str, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    return _detail(db, _load_for(db, assignment_id, user), user)


@router.post("/submit", dependencies=[Depends(rate_limit("ai"))])
def submit(body: AssignmentSubmit, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    a = _load_for(db, body.assignment_id, user)
    if db[C.SUBMISSIONS].find_one({"assignment_id": a["_id"], "student_id": user["_id"]}):
        raise ConflictError("You have already submitted this assignment")
    subject = get_subject(db, a["subject_id"])
    if not is_enrolled(user, subject):
        raise ForbiddenError("Enrol in this subject first")
    questions = qsvc.load_questions(db, a["question_ids"])
    valid = {str(q["_id"]) for q in questions}
    answers = {x.question_id: x.model_dump() for x in body.answers if x.question_id in valid}
    profile = profile_service.ensure_profile(db, user["_id"], subject)
    pre = {t: (profile.get("topic_scores") or {}).get(t, {}).get("score") for t in a["topic_ids"]}
    sub_id = ObjectId()
    state = orchestrator.run("assessment", {
        "db": db, "student_id": user["_id"], "subject": subject, "kind": "assignment", "event_id": sub_id,
        "event_type": "submission", "questions": questions, "answers": answers, "previous_scores": pre, "plan_if_missing": False,
    })
    late = bool(a.get("time_limit_minutes") and body.time_spent_seconds and body.time_spent_seconds > a["time_limit_minutes"] * 60 + 60)
    doc = {"_id": sub_id, "assignment_id": a["_id"], "assignment_title": a["title"], "student_id": user["_id"],
           "subject_id": subject["_id"], "result": state["result"].to_dict(), "time_spent_seconds": body.time_spent_seconds,
           "late": late, "created_at": utcnow(), "workflow_trace": state.get("trace", [])}
    db[C.SUBMISSIONS].insert_one(doc)
    out = _detail(db, a, user)
    out["analysis"] = serialize(state.get("analysis"))
    out["warnings"] = [e["message"] for e in state.get("errors", [])]
    return out


@router.put("/{assignment_id}/review")
def review(assignment_id: str, body: AssignmentReview, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    a = _load_for(db, assignment_id, user)
    status = {"publish": "published", "archive": "archived", "return_to_draft": "draft"}[body.action]
    db[C.ASSIGNMENTS].update_one({"_id": a["_id"]}, {"$set": {
        "status": status, "updated_at": utcnow(),
        "review": {"by": user["_id"], "action": body.action, "comment": body.comment, "at": utcnow()}}})
    if status == "published" and a["status"] != "published":
        students = [u["_id"] for u in db[C.USERS].find({"role": "student", "enrolled_subject_ids": a["subject_id"]}, {"_id": 1})]
        notify_many(db, students, "New assignment", f"'{a['title']}' has been published.", kind="info", link="/student/assignments")
    return _detail(db, db[C.ASSIGNMENTS].find_one({"_id": a["_id"]}), user)


@router.get("/{assignment_id}/submissions")
def submissions(assignment_id: str, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    a = _load_for(db, assignment_id, user)
    rows = list(db[C.SUBMISSIONS].find({"assignment_id": a["_id"]}, {"workflow_trace": 0}).sort("created_at", DESCENDING))
    names = {u["_id"]: u["full_name"] for u in db[C.USERS].find({"_id": {"$in": [r["student_id"] for r in rows]}}, {"full_name": 1})}
    out = []
    for r in rows:
        item = serialize(r)
        item["student_name"] = names.get(r["student_id"])
        out.append(item)
    return out
