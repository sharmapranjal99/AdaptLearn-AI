"""Authorisation rules shared by all routes.

* Students: only their own data, and only subjects they are enrolled in.
* Teachers: only subjects they teach, and only students enrolled in those subjects.
* Admins: everything.
"""
from __future__ import annotations

from bson import ObjectId
from pymongo.database import Database

from app.core.errors import ForbiddenError, NotFoundError
from app.database import collections as C
from app.utils.common import oid


def get_subject(db: Database, subject_id, *, active_only: bool = False) -> dict:
    subject = db[C.SUBJECTS].find_one({"_id": oid(subject_id, "Subject")})
    if not subject or (active_only and not subject.get("is_active", True)):
        raise NotFoundError("Subject not found")
    return subject


def teaches(user: dict, subject: dict) -> bool:
    return user["role"] == "admin" or user["_id"] in subject.get("teacher_ids", [])


def is_enrolled(user: dict, subject: dict) -> bool:
    return subject["_id"] in user.get("enrolled_subject_ids", [])


def require_subject_read(user: dict, subject: dict) -> None:
    if user["role"] == "admin":
        return
    if user["role"] == "teacher" and teaches(user, subject):
        return
    if user["role"] == "student" and is_enrolled(user, subject):
        return
    raise ForbiddenError("You do not have access to this subject")


def require_subject_manage(user: dict, subject: dict) -> None:
    if not teaches(user, subject):
        raise ForbiddenError("Only this subject's teachers or an admin can do that")


def require_enrolled_student(user: dict, subject: dict) -> None:
    if user["role"] != "student" or not is_enrolled(user, subject):
        raise ForbiddenError("Enrol in this subject first")


def teacher_subject_ids(db: Database, user: dict) -> list[ObjectId]:
    if user["role"] == "admin":
        return [s["_id"] for s in db[C.SUBJECTS].find({}, {"_id": 1})]
    return [s["_id"] for s in db[C.SUBJECTS].find({"teacher_ids": user["_id"]}, {"_id": 1})]


def get_authorised_student(db: Database, user: dict, student_id) -> dict:
    """Return a student the caller may view (self, a teacher's enrolled student, or any for admin)."""
    sid = oid(student_id, "Student")
    student = db[C.USERS].find_one({"_id": sid, "role": "student"})
    if not student:
        raise NotFoundError("Student not found")
    if user["role"] == "admin" or (user["role"] == "student" and user["_id"] == sid):
        return student
    if user["role"] == "teacher":
        shared = set(student.get("enrolled_subject_ids", [])) & set(teacher_subject_ids(db, user))
        if shared:
            return student
    raise ForbiddenError("You are not authorised to view this student")


def find_topic(subject: dict, topic_id: str) -> dict:
    topic = next((t for t in subject.get("topics", []) if t["id"] == topic_id), None)
    if not topic:
        raise NotFoundError(f"Topic '{topic_id}' not found in {subject['name']}")
    return topic
