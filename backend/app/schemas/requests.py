"""Pydantic request schemas (input validation for every write endpoint)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

DifficultyLit = Literal["beginner", "intermediate", "advanced"]
DifficultyOrAuto = Literal["auto", "beginner", "intermediate", "advanced"]
QTypeLit = Literal["mcq", "conceptual", "scenario", "problem_solving", "coding"]


# ---------- Auth ----------
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=100)
    role: Literal["student", "teacher"] = "student"
    department: str | None = Field(default=None, max_length=100)

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        if not any(c.isdigit() for c in v) or not any(c.isalpha() for c in v):
            raise ValueError("Password must contain letters and numbers")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


# ---------- Subjects ----------
class TopicIn(BaseModel):
    id: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    has_practical: bool = True


class SubjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9\-_]+$")
    description: str = Field(default="", max_length=2000)
    topics: list[TopicIn] = Field(min_length=1, max_length=50)


class SubjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    topics: list[TopicIn] | None = Field(default=None, min_length=1, max_length=50)
    is_active: bool | None = None
    teacher_ids: list[str] | None = None  # admin only


class SubjectDescriptionGenerate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9\-_]+$")
    focus_areas: list[str] = Field(min_length=1, max_length=10)
    topics: list[str] = Field(default_factory=list, max_length=20)
    semester: int | None = Field(default=None, ge=1, le=12)
    max_words: int = Field(default=80, ge=20, le=300)

    @field_validator("focus_areas")
    @classmethod
    def _clean_focus(cls, v: list[str]) -> list[str]:
        cleaned = [item.strip()[:80] for item in v if item and item.strip()]
        if not cleaned:
            raise ValueError("Select at least one subject focus area")
        return cleaned

    @field_validator("topics")
    @classmethod
    def _clean_topics(cls, v: list[str]) -> list[str]:
        return [item.strip()[:120] for item in v if item and item.strip()]


# ---------- Student profile ----------
class PriorAcademic(BaseModel):
    grade_percent: float | None = Field(default=None, ge=0, le=100)
    notes: str = Field(default="", max_length=500)


ActivityKey = Literal["conceptual_explanation", "guided_practice", "mcq_quiz", "practical_coding", "assignment", "revision_session"]


class SelfReport(BaseModel):
    """Self-reported context. Used only as low-weight priors, never as measured mastery."""
    familiarity: int | None = Field(default=None, ge=1, le=5)  # with the subject overall
    confidence: int | None = Field(default=None, ge=1, le=5)  # overall self-confidence in the subject
    theory_experience: int | None = Field(default=None, ge=1, le=5)
    practical_experience: int | None = Field(default=None, ge=1, le=5)
    studied_topics: list[str] = Field(default_factory=list, max_length=50)
    struggling_topics: list[str] = Field(default_factory=list, max_length=50)
    preferred_activities: list[ActivityKey] = Field(default_factory=list, max_length=6)
    difficulties: str = Field(default="", max_length=1000)  # free text: what the student finds hard


class ProfileUpdate(BaseModel):
    subject_id: str
    learning_goals: list[str] | None = Field(default=None, max_length=10)
    daily_study_minutes: int | None = Field(default=None, ge=10, le=600)
    self_assessment: dict[str, int] | None = None  # topic_id -> 1..5
    prior_academic: PriorAcademic | None = None
    self_report: SelfReport | None = None

    @field_validator("self_assessment")
    @classmethod
    def _rating(cls, v):
        if v is not None:
            for k, r in v.items():
                if not 1 <= int(r) <= 5:
                    raise ValueError(f"Self-assessment for {k} must be 1-5")
        return v

    @field_validator("learning_goals")
    @classmethod
    def _goals(cls, v):
        if v is not None:
            v = [g.strip()[:200] for g in v if g and g.strip()]
        return v


# ---------- Assessments ----------
class AssessmentGenerate(BaseModel):
    subject_id: str
    topic_ids: list[str] = Field(min_length=1, max_length=8)
    difficulty: DifficultyOrAuto = "auto"
    questions_per_topic: int = Field(default=4, ge=2, le=8)
    question_types: list[QTypeLit] = Field(
        default_factory=lambda: ["mcq", "conceptual", "scenario", "problem_solving"], min_length=1
    )


class AnswerIn(BaseModel):
    question_id: str
    answer: str | int | None = None
    confidence: int | None = Field(default=None, ge=1, le=5)


class AssessmentSubmit(BaseModel):
    assessment_id: str
    answers: list[AnswerIn] = Field(max_length=100)
    time_spent_seconds: int | None = Field(default=None, ge=0)


# ---------- Curriculum ----------
class CurriculumGenerate(BaseModel):
    subject_id: str
    duration_weeks: int | None = Field(default=None, ge=1, le=16)


class RoadmapItemUpdate(BaseModel):
    item_id: str
    status: Literal["pending", "in_progress", "completed", "skipped"] | None = None
    note: str | None = Field(default=None, max_length=500)


class CurriculumUpdate(BaseModel):
    roadmap_id: str
    item_updates: list[RoadmapItemUpdate] = Field(default_factory=list, max_length=200)
    weeks: list[dict] | None = None  # teacher full edit
    request_regeneration: bool = False


# ---------- Assignments ----------
class AssignmentGenerate(BaseModel):
    subject_id: str
    topic_ids: list[str] = Field(min_length=1, max_length=6)
    difficulty: DifficultyOrAuto = "auto"
    question_count: int = Field(default=5, ge=1, le=20)
    question_types: list[QTypeLit] = Field(default_factory=lambda: ["mcq", "conceptual", "problem_solving"], min_length=1)
    time_limit_minutes: int | None = Field(default=30, ge=5, le=240)
    title: str | None = Field(default=None, max_length=150)


class AssignmentSubmit(BaseModel):
    assignment_id: str
    answers: list[AnswerIn] = Field(max_length=100)
    time_spent_seconds: int | None = Field(default=None, ge=0)


class AssignmentReview(BaseModel):
    action: Literal["publish", "archive", "return_to_draft"]
    comment: str = Field(default="", max_length=1000)


# ---------- AI ----------
class ExplainRequest(BaseModel):
    subject_id: str
    topic_id: str
    level: DifficultyOrAuto = "auto"
    focus: str | None = Field(default=None, max_length=300)


class AskRequest(BaseModel):
    subject_id: str
    question: str = Field(min_length=3, max_length=1000)
    topic_id: str | None = None
    session_id: str | None = None


class ProfileAnalysisRequest(BaseModel):
    subject_id: str
    student_id: str | None = None  # teachers may analyse an authorised student


# ---------- RL ----------
class RecommendRequest(BaseModel):
    subject_id: str
    topic_id: str | None = None


class RLFeedbackRequest(BaseModel):
    interaction_id: str
    answers: list[AnswerIn] = Field(default_factory=list, max_length=50)
    time_spent_seconds: int | None = Field(default=None, ge=0)


# ---------- Teacher ----------
class TeacherFeedbackCreate(BaseModel):
    student_id: str
    subject_id: str | None = None
    message: str = Field(min_length=2, max_length=2000)
    related_type: Literal["general", "roadmap", "assignment", "assessment"] = "general"
    related_id: str | None = None


class RoadmapApproval(BaseModel):
    subject_id: str
    decision: Literal["approve", "request_changes"] = "approve"
    comment: str = Field(default="", max_length=1000)


# ---------- Academic records ----------
class AcademicRecordCreate(BaseModel):
    subject_id: str
    student_id: str | None = None  # teachers: the student the verified record belongs to
    kind: Literal["subject_grade", "topic_grade", "assessment_result", "completed_topic"]
    title: str = Field(min_length=2, max_length=150)
    topic_ids: list[str] = Field(default_factory=list, max_length=50)  # empty = whole subject
    score_percent: float | None = Field(default=None, ge=0, le=100)
    term: str = Field(default="", max_length=60)
    notes: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _consistency(self):
        if self.kind != "completed_topic" and self.score_percent is None:
            raise ValueError("score_percent is required for grades and results")
        if self.kind in ("topic_grade", "completed_topic") and not self.topic_ids:
            raise ValueError("Select the topic(s) this record is about")
        return self


# ---------- Conversational assessment ----------
class ConversationStart(BaseModel):
    subject_id: str
    topic_ids: list[str] = Field(default_factory=list, max_length=4)  # empty = agent picks from estimates
    difficulties: str = Field(default="", max_length=1000)
    mode: Literal["assessment", "learning_check"] = "assessment"


class ConversationReply(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    confidence: int | None = Field(default=None, ge=1, le=5)


# ---------- Baseline check (optional, before an RL activity) ----------
class BaselineSubmit(BaseModel):
    answers: list[AnswerIn] = Field(max_length=10)


# ---------- Admin ----------
class AdminUserUpdate(BaseModel):
    role: Literal["student", "teacher", "admin"] | None = None
    is_active: bool | None = None


# ---------- Weekly progress report (additive) ----------
class ProgressReportRequest(BaseModel):
    """The student is always taken from the session token; extra fields (e.g. a student_id) are rejected."""
    model_config = {"extra": "forbid"}

    subject_id: str | None = None  # None = all enrolled subjects
    period: Literal["current_week", "previous_week", "last_7_days", "week"] = "current_week"
    week_start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")  # Monday (UTC); required when period="week"
