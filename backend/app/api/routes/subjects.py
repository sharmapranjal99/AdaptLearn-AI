from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.api.deps import get_current_user, student_only, teacher_or_admin
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationFailed
from app.core.rate_limit import rate_limit
from app.database import collections as C
from app.database.mongo import get_db
from app.schemas.llm_outputs import SubjectDescriptionOut
from app.schemas.requests import SubjectCreate, SubjectDescriptionGenerate, SubjectUpdate
from app.services.access import get_subject, require_subject_manage
from app.services.llm_service import get_llm
from app.services.notifications import notify
from app.utils.common import oid, serialize, slugify, utcnow

router = APIRouter(prefix="/api/subjects", tags=["Subjects"])


def _topics(topics) -> list[dict]:
    out, ids = [], set()
    for t in topics:
        tid = slugify(t.id or t.name)[:60]
        base, n = tid, 2
        while tid in ids:
            tid, n = f"{base}-{n}", n + 1
        ids.add(tid)
        out.append({"id": tid, "name": t.name.strip(), "description": t.description.strip(), "has_practical": t.has_practical})
    return out


def _subject_out(db: Database, s: dict, user: dict) -> dict:
    out = serialize(s)
    out["enrolled"] = s["_id"] in user.get("enrolled_subject_ids", [])
    out["student_count"] = db[C.USERS].count_documents({"role": "student", "enrolled_subject_ids": s["_id"]})
    out["document_count"] = db[C.UPLOADED_DOCUMENTS].count_documents({"subject_id": s["_id"], "status": "ready"})
    teachers = db[C.USERS].find({"_id": {"$in": s.get("teacher_ids", [])}}, {"full_name": 1})
    out["teachers"] = [{"id": str(t["_id"]), "full_name": t["full_name"]} for t in teachers]
    out["can_manage"] = user["role"] == "admin" or s["_id"] and user["_id"] in s.get("teacher_ids", [])
    return out


@router.get("")
def list_subjects(scope: str = "all", user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    """scope: all (active catalogue) | mine (enrolled / taught)."""
    q: dict = {}
    if user["role"] != "admin":
        q["is_active"] = True
    if scope == "mine":
        if user["role"] == "student":
            q["_id"] = {"$in": user.get("enrolled_subject_ids", [])}
        elif user["role"] == "teacher":
            q["teacher_ids"] = user["_id"]
    return [_subject_out(db, s, user) for s in db[C.SUBJECTS].find(q).sort("name", 1)]


@router.get("/{subject_id}")
def get_one(subject_id: str, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    s = get_subject(db, subject_id, active_only=user["role"] != "admin")
    return _subject_out(db, s, user)


@router.post("/generate-description")
def generate_description(
    body: SubjectDescriptionGenerate,
    _user: dict = Depends(teacher_or_admin),
    _rl=Depends(rate_limit("ai")),
):
    """Generate a concise course description from subject name, code, and teacher-selected focus checkboxes."""
    topics_line = f"Planned topics: {', '.join(body.topics)}" if body.topics else "Planned topics: not specified yet"
    semester_line = f"Target student semester: Semester {body.semester}" if body.semester else "Target student semester: general / unspecified"
    out = get_llm().complete_json(
        agent="subject_description",
        system=(
            "You help teachers write clear, student-friendly course descriptions for an adaptive learning platform. "
            f"Write plain-text prose (no markdown, no bullet points, no headings) in at most {body.max_words} words, "
            "tailored to the student's semester level and selected focus areas."
        ),
        user=(
            f"Subject name: {body.name.strip()}\n"
            f"Course code: {body.code.strip().upper()}\n"
            f"{semester_line}\n"
            f"Maximum words: {body.max_words}\n"
            f"Selected focus areas: {', '.join(body.focus_areas)}\n"
            f"{topics_line}"
        ),
        schema=SubjectDescriptionOut,
        temperature=0.4,
        max_tokens=500,
    )
    words = out.description.strip().split()
    description = " ".join(words[: body.max_words]) if len(words) > body.max_words else out.description.strip()
    return {"description": description}


@router.post("", status_code=201)
def create(body: SubjectCreate, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    now = utcnow()
    doc = {"name": body.name.strip(), "code": body.code.upper(), "description": body.description, "topics": _topics(body.topics),
           "teacher_ids": [user["_id"]] if user["role"] == "teacher" else [], "created_by": user["_id"], "is_active": True,
           "created_at": now, "updated_at": now}
    try:
        doc["_id"] = db[C.SUBJECTS].insert_one(doc).inserted_id
    except DuplicateKeyError:
        raise ConflictError(f"Subject code {doc['code']} already exists") from None
    if user["role"] == "teacher":
        db[C.TEACHERS].update_one({"user_id": user["_id"]}, {"$addToSet": {"subject_ids": doc["_id"]}}, upsert=True)
    return _subject_out(db, doc, user)


@router.put("/{subject_id}")
def update(subject_id: str, body: SubjectUpdate, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    s = get_subject(db, subject_id)
    require_subject_manage(user, s)
    upd: dict = {"updated_at": utcnow()}
    if body.name is not None:
        upd["name"] = body.name.strip()
    if body.description is not None:
        upd["description"] = body.description
    if body.is_active is not None:
        upd["is_active"] = body.is_active
    if body.topics is not None:
        upd["topics"] = _topics(body.topics)
    if body.teacher_ids is not None:
        if user["role"] != "admin":
            raise ForbiddenError("Only admins can assign teachers")
        tids = [oid(t, "Teacher") for t in body.teacher_ids]
        if db[C.USERS].count_documents({"_id": {"$in": tids}, "role": "teacher"}) != len(tids):
            raise ValidationFailed("All teacher_ids must reference teacher accounts")
        upd["teacher_ids"] = tids
        for t in tids:
            db[C.TEACHERS].update_one({"user_id": t}, {"$addToSet": {"subject_ids": s["_id"]}}, upsert=True)
    db[C.SUBJECTS].update_one({"_id": s["_id"]}, {"$set": upd})
    return _subject_out(db, db[C.SUBJECTS].find_one({"_id": s["_id"]}), user)


@router.delete("/{subject_id}")
def archive(subject_id: str, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    s = get_subject(db, subject_id)
    require_subject_manage(user, s)
    db[C.SUBJECTS].update_one({"_id": s["_id"]}, {"$set": {"is_active": False, "updated_at": utcnow()}})
    return {"archived": True}


@router.post("/{subject_id}/enroll")
def enroll(subject_id: str, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    s = get_subject(db, subject_id, active_only=True)
    db[C.USERS].update_one({"_id": user["_id"]}, {"$addToSet": {"enrolled_subject_ids": s["_id"]}})
    return {"enrolled": True, "subject_id": str(s["_id"])}


@router.post("/{subject_id}/unenroll")
def unenroll(subject_id: str, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    s = get_subject(db, subject_id)
    db[C.USERS].update_one({"_id": user["_id"]}, {"$pull": {"enrolled_subject_ids": s["_id"]}})
    return {"enrolled": False}


class EnrollStudentRequest(BaseModel):
    email: EmailStr


@router.post("/{subject_id}/students", status_code=201)
def teacher_enroll_student(subject_id: str, body: EnrollStudentRequest, user: dict = Depends(teacher_or_admin),
                           db: Database = Depends(get_db)):
    """A subject's teacher (or an admin) enrols an existing student account by email."""
    s = get_subject(db, subject_id, active_only=True)
    require_subject_manage(user, s)
    student = db[C.USERS].find_one({"email": body.email.lower()})
    if not student or student["role"] != "student":
        raise NotFoundError("No student account with that email. Ask the student to register first.")
    if not student.get("is_active", True):
        raise ValidationFailed("That student account is deactivated")
    already = s["_id"] in student.get("enrolled_subject_ids", [])
    if not already:
        db[C.USERS].update_one({"_id": student["_id"]}, {"$addToSet": {"enrolled_subject_ids": s["_id"]}})
        notify(db, student["_id"], "Enrolled in a subject", f"{user['full_name']} enrolled you in {s['name']}.",
               kind="info", link="/student/start")
    return {"enrolled": True, "already_enrolled": already, "student": {"id": str(student["_id"]), "full_name": student["full_name"],
                                                                        "email": student["email"]}}


@router.delete("/{subject_id}/students/{student_id}")
def teacher_unenroll_student(subject_id: str, student_id: str, user: dict = Depends(teacher_or_admin),
                             db: Database = Depends(get_db)):
    s = get_subject(db, subject_id)
    require_subject_manage(user, s)
    res = db[C.USERS].update_one({"_id": oid(student_id, "Student"), "role": "student"},
                                 {"$pull": {"enrolled_subject_ids": s["_id"]}})
    if not res.matched_count:
        raise NotFoundError("Student not found")
    return {"enrolled": False}


@router.get("/{subject_id}/students")
def subject_roster(subject_id: str, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    s = get_subject(db, subject_id)
    require_subject_manage(user, s)
    rows = db[C.USERS].find({"role": "student", "enrolled_subject_ids": s["_id"]}, {"full_name": 1, "email": 1}).sort("full_name", 1)
    return [{"id": str(r["_id"]), "full_name": r["full_name"], "email": r["email"]} for r in rows]
