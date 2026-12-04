"""Domain constants shared by services, agents and the RL module."""
from __future__ import annotations

from enum import Enum


class Role(str, Enum):
    STUDENT = "student"
    TEACHER = "teacher"
    ADMIN = "admin"


class Difficulty(str, Enum):
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class QuestionType(str, Enum):
    MCQ = "mcq"
    CONCEPTUAL = "conceptual"
    SCENARIO = "scenario"
    PROBLEM_SOLVING = "problem_solving"
    CODING = "coding"


OBJECTIVE_TYPES = {QuestionType.MCQ.value}

# Which profile dimension each question type provides evidence for.
TYPE_TO_DIMENSION = {
    "mcq": "theoretical_knowledge",
    "conceptual": "conceptual_understanding",
    "scenario": "conceptual_understanding",
    "problem_solving": "practical_skills",
    "coding": "practical_skills",
}

DIFFICULTY_POINTS = {"beginner": 1.0, "intermediate": 1.0, "advanced": 1.0}

DIMENSIONS = ("theoretical_knowledge", "conceptual_understanding", "practical_skills")

# Where a piece of *measured* evidence (a graded student response) came from.
EVIDENCE_SOURCES = {
    "diagnostic": "Diagnostic assessment",
    "assignment": "Assignment",
    "activity_check": "Learning-activity check",
    "baseline_check": "Baseline check",
    "conversational": "Conversational assessment",
    "learning_check": "Understanding check (during learning)",
    "practical": "Practical task (legacy)",
}
_LEGACY_EVENT_SOURCE = {"assessment": "diagnostic", "submission": "assignment", "activity": "activity_check"}


def evidence_source(answer: dict) -> str:
    """Source of a student_answers row; rows written before provenance existed are mapped from event_type."""
    return answer.get("source") or _LEGACY_EVENT_SOURCE.get(answer.get("event_type"), "diagnostic")


def answer_dimension(answer: dict) -> str:
    return answer.get("dimension") or TYPE_TO_DIMENSION.get(answer.get("question_type"), "conceptual_understanding")


def method_group(answer: dict) -> str:
    """Assessment-method bucket used for analytics."""
    src = evidence_source(answer)
    if src in ("conversational", "learning_check"):
        return "conversational"
    qt = answer.get("question_type")
    if qt == "mcq":
        return "mcq"
    if qt in ("coding", "problem_solving") or src == "practical":
        return "practical"
    return "descriptive"


METHOD_LABELS = {"mcq": "MCQ", "descriptive": "Descriptive / conceptual / scenario",
                 "practical": "Practical / problem solving", "conversational": "Conversational"}


class AssessmentKind(str, Enum):
    DIAGNOSTIC = "diagnostic"
    ACTIVITY_CHECK = "activity_check"


class RoadmapStatus(str, Enum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    ARCHIVED = "archived"


class AssignmentStatus(str, Enum):
    DRAFT = "draft"  # teacher-generated, awaiting review
    PUBLISHED = "published"  # visible to enrolled students
    PERSONAL = "personal"  # student self-practice, visible to that student only
    ARCHIVED = "archived"


def mastery_band(score: float | None) -> str:
    if score is None:
        return "unknown"
    if score < 40:
        return "low"
    if score < 70:
        return "medium"
    return "high"


def difficulty_for_score(score: float | None) -> str:
    if score is None:
        return Difficulty.BEGINNER.value
    if score < 45:
        return Difficulty.BEGINNER.value
    if score < 75:
        return Difficulty.INTERMEDIATE.value
    return Difficulty.ADVANCED.value
