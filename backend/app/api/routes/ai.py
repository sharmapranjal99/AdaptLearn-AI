from __future__ import annotations

from fastapi import APIRouter, Depends
from pymongo.database import Database

from app.agents import orchestrator
from app.agents.explanation_agent import ExplanationAgent
from app.agents.profiling_agent import StudentProfilingAgent
from app.api.deps import get_current_user, student_only
from app.core.errors import ForbiddenError
from app.core.rate_limit import rate_limit
from app.database import collections as C
from app.database.mongo import get_db
from app.models.domain import difficulty_for_score
from app.schemas.requests import AskRequest, ExplainRequest, ProfileAnalysisRequest
from app.services import profile_service
from app.services.access import find_topic, get_authorised_student, get_subject, require_enrolled_student, teaches
from app.services.llm_service import get_llm
from app.utils.common import oid, serialize

router = APIRouter(prefix="/api/ai", tags=["AI Agents"], dependencies=[Depends(rate_limit("ai"))])


@router.post("/explain")
def explain(body: ExplainRequest, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    subject = get_subject(db, body.subject_id, active_only=True)
    require_enrolled_student(user, subject)
    topic = find_topic(subject, body.topic_id)
    profile = profile_service.ensure_profile(db, user["_id"], subject)
    level = body.level
    if level == "auto":
        level = difficulty_for_score(profile_service.topic_estimate(profile, topic["id"]))
    state = orchestrator.run("explanation", {"db": db, "subject": subject, "topic": topic, "level": level,
                                             "focus": body.focus or "", "profile": profile})
    out = state["explanation"]
    out["workflow_trace"] = state.get("trace", [])
    return serialize(out)


@router.post("/ask")
def ask(body: AskRequest, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    subject = get_subject(db, body.subject_id, active_only=True)
    require_enrolled_student(user, subject)
    topic = find_topic(subject, body.topic_id) if body.topic_id else None
    data = ExplanationAgent(get_llm()).ask(db, student_id=user["_id"], subject=subject, question=body.question, topic=topic,
                                           session_id=oid(body.session_id, "Session") if body.session_id else None)
    return serialize(data)


@router.get("/sessions")
def sessions(subject_id: str, user: dict = Depends(student_only), db: Database = Depends(get_db)):
    subject = get_subject(db, subject_id)
    require_enrolled_student(user, subject)
    rows = db[C.CHAT_SESSIONS].find({"student_id": user["_id"], "subject_id": subject["_id"]}).sort("updated_at", -1).limit(10)
    return serialize(list(rows))


@router.post("/profile-analysis")
def profile_analysis(body: ProfileAnalysisRequest, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    subject = get_subject(db, body.subject_id)
    if user["role"] == "student":
        require_enrolled_student(user, subject)
        student_id = user["_id"]
    else:
        if not body.student_id:
            raise ForbiddenError("student_id is required")
        student_id = get_authorised_student(db, user, body.student_id)["_id"]
        if not teaches(user, subject):
            raise ForbiddenError("You do not teach this subject")
    agent = StudentProfilingAgent(get_llm())
    profile = agent.build_profile(db, student_id, subject)
    return serialize(agent.analyze(db, student_id, subject, profile))
