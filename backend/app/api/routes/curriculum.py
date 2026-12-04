from __future__ import annotations

from bson import ObjectId
from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.agents.curriculum_agent import CurriculumPlanningAgent
from app.api.deps import get_current_user, student_only
from app.core.errors import ForbiddenError, NotFoundError, ValidationFailed
from app.core.rate_limit import rate_limit
from app.database import collections as C
from app.database.mongo import get_db
from app.reinforcement_learning.actions import ACTION_BY_KEY
from app.schemas.requests import CurriculumGenerate, CurriculumUpdate
from app.services import profile_service
from app.services.access import get_authorised_student, get_subject, require_enrolled_student, teaches
from app.services.llm_service import get_llm
from app.services.notifications import notify_many
from app.utils.common import oid, serialize, utcnow

router = APIRouter(prefix="/api/curriculum", tags=["Curriculum"])


def _notify_teachers(db: Database, subject: dict, student: dict, roadmap: dict) -> None:
    notify_many(db, subject.get("teacher_ids", []), "Roadmap awaiting review",
                f"{student['full_name']}'s {subject['name']} roadmap (v{roadmap['version']}) needs approval.",
                kind="action", link=f"/teacher/students/{student['_id']}")


@router.post("/generate", status_code=201, dependencies=[Depends(rate_limit("ai"))])
def generate(body: CurriculumGenerate, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    subject = get_subject(db, body.subject_id, active_only=True)
    require_enrolled_student(user, subject)
    profile = profile_service.recompute_profile(db, user["_id"], subject)
    rm = CurriculumPlanningAgent(get_llm()).plan(db, student_id=user["_id"], subject=subject, profile=profile,
                                                duration_weeks=body.duration_weeks, mode="requested by student")
    _notify_teachers(db, subject, user, rm)
    return serialize(rm)


@router.get("/current")
def current(subject_id: str, student_id: str | None = None, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    subject = get_subject(db, subject_id)
    if user["role"] == "student":
        require_enrolled_student(user, subject)
        sid = user["_id"]
    else:
        if not student_id:
            raise ValidationFailed("student_id is required")
        sid = get_authorised_student(db, user, student_id)["_id"]
        if not teaches(user, subject):
            raise ForbiddenError("You do not teach this subject")
    rm = db[C.LEARNING_ROADMAPS].find_one({"student_id": sid, "subject_id": subject["_id"], "is_current": True})
    versions = db[C.LEARNING_ROADMAPS].count_documents({"student_id": sid, "subject_id": subject["_id"]})
    return {"roadmap": serialize(rm) if rm else None, "versions": versions, "activity_types": list(ACTION_BY_KEY.values())}


@router.get("/versions")
def versions(subject_id: str, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    subject = get_subject(db, subject_id)
    require_enrolled_student(user, subject)
    rows = db[C.LEARNING_ROADMAPS].find({"student_id": user["_id"], "subject_id": subject["_id"]},
                                        {"weeks": 0}).sort("version", DESCENDING)
    return serialize(list(rows))


@router.put("/update")
def update(body: CurriculumUpdate, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    rm = db[C.LEARNING_ROADMAPS].find_one({"_id": oid(body.roadmap_id, "Roadmap"), "is_current": True})
    if not rm:
        raise NotFoundError("Roadmap not found (or no longer current)")
    subject = get_subject(db, rm["subject_id"])
    student = get_authorised_student(db, user, rm["student_id"])
    is_teacher = user["role"] in ("teacher", "admin") and teaches(user, subject)
    if user["role"] != "student" and not is_teacher:
        raise ForbiddenError("You do not teach this subject")

    if body.request_regeneration:
        profile = profile_service.recompute_profile(db, student["_id"], subject)
        note = "; ".join(i.note for i in body.item_updates if i.note) if body.item_updates else ""
        new = CurriculumPlanningAgent(get_llm()).plan(db, student_id=student["_id"], subject=subject, profile=profile,
                                                     duration_weeks=rm.get("duration_weeks"),
                                                     mode="regeneration requested by " + user["role"], teacher_note=note)
        _notify_teachers(db, subject, student, new)
        return serialize(new)

    weeks = rm["weeks"]
    if body.weeks is not None:
        if not is_teacher:
            raise ForbiddenError("Only teachers can restructure a roadmap")
        topic_ids = {t["id"] for t in subject["topics"]}
        names = {t["id"]: t["name"] for t in subject["topics"]}
        new_weeks = []
        for wi, w in enumerate(body.weeks):
            items = []
            for it in w.get("items", []):
                if it.get("topic_id") not in topic_ids or it.get("activity_type") not in ACTION_BY_KEY:
                    raise ValidationFailed("Each item needs a valid topic_id and activity_type")
                items.append({"item_id": str(it.get("item_id") or ObjectId()),
                              "topic_id": it["topic_id"], "topic_name": names[it["topic_id"]], "activity_type": it["activity_type"],
                              "activity_label": ACTION_BY_KEY[it["activity_type"]]["label"], "title": str(it.get("title", ""))[:200],
                              "description": str(it.get("description", ""))[:1000], "est_minutes": int(it.get("est_minutes", 30)),
                              "status": it.get("status", "pending") if it.get("status") in ("pending", "in_progress", "completed", "skipped") else "pending",
                              "note": str(it.get("note", ""))[:500]})
            new_weeks.append({"week": wi + 1, "focus": str(w.get("focus", ""))[:200], "objectives": w.get("objectives", [])[:10],
                              "items": items, "total_minutes": sum(i["est_minutes"] for i in items)})
        weeks = new_weeks
    by_id = {it["item_id"]: it for w in weeks for it in w["items"]}
    for upd in body.item_updates:
        it = by_id.get(upd.item_id)
        if not it:
            raise ValidationFailed(f"Unknown roadmap item {upd.item_id}")
        if upd.status:
            it["status"] = upd.status
            if upd.status == "completed":
                it["completed_at"] = utcnow()
        if upd.note is not None:
            it["note"] = upd.note
    db[C.LEARNING_ROADMAPS].update_one({"_id": rm["_id"]}, {"$set": {"weeks": weeks, "updated_at": utcnow(),
                                                                     "last_edited_by": user["role"]}})
    return serialize(db[C.LEARNING_ROADMAPS].find_one({"_id": rm["_id"]}))
