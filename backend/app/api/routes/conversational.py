"""AI Conversational Assessment API (also used for in-learning "explain it back" checks)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.deps import get_current_user, student_only
from app.core.errors import ForbiddenError, NotFoundError
from app.core.rate_limit import rate_limit
from app.database import collections as C
from app.database.mongo import get_db
from app.schemas.requests import ConversationReply, ConversationStart
from app.services import conversational_service as conv
from app.services.access import get_authorised_student, get_subject, require_enrolled_student, teacher_subject_ids
from app.utils.common import oid, serialize

router = APIRouter(prefix="/api/conversational", tags=["Conversational assessment"])


def _out(s: dict) -> dict:
    return serialize(conv.public_session(s))


@router.post("/sessions", status_code=201, dependencies=[Depends(rate_limit("ai"))])
def start(body: ConversationStart, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    subject = get_subject(db, body.subject_id, active_only=True)
    require_enrolled_student(user, subject)
    return _out(conv.start(db, user, subject, body.topic_ids, body.difficulties, body.mode))


@router.get("/sessions")
def list_sessions(subject_id: str | None = None, student_id: str | None = None, user: dict = Depends(get_current_user),
                  db: Database = Depends(get_db)):
    q: dict = {}
    if user["role"] == "student":
        q["student_id"] = user["_id"]
    else:
        if not student_id:
            raise ForbiddenError("student_id is required")
        q["student_id"] = get_authorised_student(db, user, student_id)["_id"]
        q["subject_id"] = {"$in": teacher_subject_ids(db, user)}
    if subject_id:
        q["subject_id"] = oid(subject_id, "Subject") if user["role"] == "student" else {
            "$in": [s for s in q["subject_id"]["$in"] if str(s) == subject_id]}
    rows = db[C.CONVERSATIONAL_ASSESSMENTS].find(q, {"turns": 0, "pending_question": 0}).sort("created_at", DESCENDING).limit(50)
    return serialize(list(rows))


@router.get("/sessions/{session_id}")
def get_session(session_id: str, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    s = db[C.CONVERSATIONAL_ASSESSMENTS].find_one({"_id": oid(session_id, "Conversation")})
    if not s:
        raise NotFoundError("Conversation not found")
    if user["role"] == "student":
        if s["student_id"] != user["_id"]:
            raise NotFoundError("Conversation not found")
    else:
        get_authorised_student(db, user, s["student_id"])
        if user["role"] == "teacher" and s["subject_id"] not in teacher_subject_ids(db, user):
            raise ForbiddenError("You do not teach this subject")
    return _out(s)


@router.post("/sessions/{session_id}/reply", dependencies=[Depends(rate_limit("ai"))])
def reply(session_id: str, body: ConversationReply, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    s = db[C.CONVERSATIONAL_ASSESSMENTS].find_one({"_id": oid(session_id, "Conversation"), "student_id": user["_id"]})
    if not s:
        raise NotFoundError("Conversation not found")
    subject = get_subject(db, s["subject_id"])
    return _out(conv.reply(db, user, subject, s["_id"], body.message, body.confidence))


@router.post("/sessions/{session_id}/finish", dependencies=[Depends(rate_limit("ai"))])
def finish(session_id: str, abandon: bool = False, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    """Finish now (summary from evidence so far) or abandon (skip). Already-graded answers remain valid evidence."""
    s = db[C.CONVERSATIONAL_ASSESSMENTS].find_one({"_id": oid(session_id, "Conversation"), "student_id": user["_id"]})
    if not s:
        raise NotFoundError("Conversation not found")
    subject = get_subject(db, s["subject_id"])
    return _out(conv.finish(db, user, subject, s["_id"], abandoned=abandon))
