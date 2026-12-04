"""Previous academic performance records.

Students may add SELF-REPORTED records for their own enrolled subjects. Teachers may add
VERIFIED records only for students enrolled in a subject they teach. Records feed the
profile only as low-weight priors (topic-specific records weigh more than whole-subject
grades; verified more than self-reported) and never as measured mastery.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.deps import get_current_user
from app.core.errors import ForbiddenError, NotFoundError, ValidationFailed
from app.database import collections as C
from app.database.mongo import get_db
from app.schemas.requests import AcademicRecordCreate
from app.services import profile_service
from app.services.access import get_authorised_student, get_subject, is_enrolled, require_enrolled_student, teaches
from app.utils.common import oid, serialize, utcnow

router = APIRouter(prefix="/api/academic-records", tags=["Academic records"])


def _scope(db: Database, user: dict, student_id: str | None, subject_id: str | None) -> tuple[dict, dict | None]:
    if user["role"] == "student":
        student = user
    else:
        if not student_id:
            raise ValidationFailed("student_id is required")
        student = get_authorised_student(db, user, student_id)
    subject = None
    if subject_id:
        subject = get_subject(db, subject_id)
        if user["role"] == "student":
            require_enrolled_student(user, subject)
        elif not teaches(user, subject):
            raise ForbiddenError("You do not teach this subject")
    return student, subject


@router.get("")
def list_records(student_id: str | None = None, subject_id: str | None = None, user: dict = Depends(get_current_user),
                 db: Database = Depends(get_db)):
    student, subject = _scope(db, user, student_id, subject_id)
    q: dict = {"student_id": student["_id"]}
    if subject:
        q["subject_id"] = subject["_id"]
    elif user["role"] == "teacher":  # teachers only see records for subjects they teach
        q["subject_id"] = {"$in": [s["_id"] for s in db[C.SUBJECTS].find({"teacher_ids": user["_id"]}, {"_id": 1})]}
    rows = list(db[C.ACADEMIC_RECORDS].find(q).sort("created_at", DESCENDING))
    names = {s["_id"]: s["name"] for s in db[C.SUBJECTS].find({"_id": {"$in": list({r["subject_id"] for r in rows})}}, {"name": 1})}
    out = []
    for r in rows:
        item = serialize(r)
        item["subject_name"] = names.get(r["subject_id"])
        out.append(item)
    return out


@router.post("", status_code=201)
def create_record(body: AcademicRecordCreate, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    if user["role"] == "admin":
        raise ForbiddenError("Academic records are added by the student (self-reported) or their teacher (verified)")
    student, subject = _scope(db, user, body.student_id, body.subject_id)
    if not is_enrolled(student, subject):
        raise ValidationFailed("The student is not enrolled in this subject")
    valid_topics = {t["id"] for t in subject["topics"]}
    bad = [t for t in body.topic_ids if t not in valid_topics]
    if bad:
        raise ValidationFailed(f"Unknown topic(s): {', '.join(bad)}")
    verified = user["role"] == "teacher"
    doc = {
        "student_id": student["_id"], "subject_id": subject["_id"], "kind": body.kind, "title": body.title.strip(),
        "topic_ids": body.topic_ids, "score_percent": body.score_percent, "term": body.term, "notes": body.notes,
        "verified": verified, "source": "teacher" if verified else "self_reported", "recorded_by": user["_id"],
        "recorded_by_name": user["full_name"], "created_at": utcnow(),
    }
    doc["_id"] = db[C.ACADEMIC_RECORDS].insert_one(doc).inserted_id
    profile_service.recompute_profile(db, student["_id"], subject)
    return serialize(doc)


@router.delete("/{record_id}")
def delete_record(record_id: str, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    rec = db[C.ACADEMIC_RECORDS].find_one({"_id": oid(record_id, "Record")})
    if not rec:
        raise NotFoundError("Record not found")
    subject = get_subject(db, rec["subject_id"])
    if user["role"] == "student":
        if rec["student_id"] != user["_id"] or rec["verified"]:
            raise ForbiddenError("Students can delete only their own self-reported records")
    elif user["role"] == "teacher":
        get_authorised_student(db, user, rec["student_id"])
        if not teaches(user, subject):
            raise ForbiddenError("You do not teach this subject")
    db[C.ACADEMIC_RECORDS].delete_one({"_id": rec["_id"]})
    profile_service.recompute_profile(db, rec["student_id"], subject)
    return {"deleted": True}
