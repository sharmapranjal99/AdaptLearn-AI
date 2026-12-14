from __future__ import annotations

from fastapi import APIRouter, Depends
from pymongo.database import Database

from app.agents.progress_report_agent import ProgressReportAgent, available_periods, resolve_period
from app.api.deps import student_only
from app.core.errors import ValidationFailed
from app.core.rate_limit import rate_limit
from app.database import collections as C
from app.database.mongo import get_db
from app.schemas.requests import ProfileUpdate, ProgressReportRequest
from app.services import dashboard, profile_service
from app.services.access import get_subject, require_enrolled_student
from app.services.llm_service import get_llm
from app.utils.common import serialize

router = APIRouter(prefix="/api/students", tags=["Students"])


def _profile_out(p: dict, subject: dict) -> dict:
    out = serialize(p)
    out["subject_name"] = subject["name"]
    out["topics"] = subject.get("topics", [])
    out.pop("history", None)
    return out


@router.get("/profile")
def get_profile(subject_id: str | None = None, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    """Profile(s) for the current student. With subject_id -> one profile; otherwise all enrolled subjects."""
    if subject_id:
        s = get_subject(db, subject_id)
        require_enrolled_student(user, s)
        return _profile_out(profile_service.ensure_profile(db, user["_id"], s), s)
    subjects = db[C.SUBJECTS].find({"_id": {"$in": user.get("enrolled_subject_ids", [])}})
    return [_profile_out(profile_service.ensure_profile(db, user["_id"], s), s) for s in subjects]


@router.put("/profile")
def update_profile(body: ProfileUpdate, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    s = get_subject(db, body.subject_id)
    require_enrolled_student(user, s)
    fields = body.model_dump(exclude={"subject_id"}, exclude_none=True)
    return _profile_out(profile_service.update_self_reported(db, user["_id"], s, fields), s)


@router.get("/dashboard")
def get_dashboard(user: dict = Depends(student_only), db: Database = Depends(get_db)):
    data = dashboard.student_overview(db, user)
    data["full_name"] = user["full_name"]
    return data


@router.get("/progress")
def get_progress(subject_id: str | None = None, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    sid = None
    if subject_id:
        s = get_subject(db, subject_id)
        require_enrolled_student(user, s)
        sid = s["_id"]
    return dashboard.student_progress(db, user["_id"], sid)


# ---------------- Weekly Progress Report (additive) ----------------
def _report_scope(db: Database, user: dict, subject_id: str | None) -> tuple[list[dict], str]:
    """Subjects the report may cover: one enrolled subject, or all enrolled subjects. Never another student's data."""
    if subject_id:
        s = get_subject(db, subject_id)
        require_enrolled_student(user, s)
        return [s], s["name"]
    subjects = list(db[C.SUBJECTS].find({"_id": {"$in": user.get("enrolled_subject_ids", [])}}))
    return subjects, "All enrolled subjects"


@router.get("/progress-report/periods")
def progress_report_periods(subject_id: str | None = None, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    """Selectable reporting periods (UTC weeks, Monday-Sunday). Reads records only; no AI call."""
    subjects, _ = _report_scope(db, user, subject_id)
    return {"timezone": "UTC", "periods": available_periods(db, user["_id"], [s["_id"] for s in subjects])}


@router.post("/progress-report", dependencies=[Depends(rate_limit("ai"))])
def progress_report(body: ProgressReportRequest, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    """Weekly progress note for the signed-in student (identity from the token, never from the request)."""
    period = resolve_period(body.period, body.week_start)
    subjects, scope = _report_scope(db, user, body.subject_id)
    if not subjects:
        raise ValidationFailed("You are not enrolled in any subject yet")
    return serialize(ProgressReportAgent(get_llm()).generate(db, student_id=user["_id"], subjects=subjects, period=period,
                                                             scope_label=scope))
