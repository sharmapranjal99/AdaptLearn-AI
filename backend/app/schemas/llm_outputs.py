"""Schemas the LLM must conform to. Generated output is validated before use."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator


class RubricCriterion(BaseModel):
    criterion: str
    points: float = Field(gt=0, le=10)


class GeneratedQuestion(BaseModel):
    topic_id: str
    type: Literal["mcq", "conceptual", "scenario", "problem_solving", "coding"]
    difficulty: Literal["beginner", "intermediate", "advanced"]
    prompt: str = Field(min_length=10)
    options: list[str] | None = None
    correct_option: int | None = None
    model_answer: str | None = None
    rubric: list[RubricCriterion] | None = None
    explanation: str = ""
    hint: str | None = None
    source_refs: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        if self.type == "mcq":
            if not self.options or len(self.options) < 3:
                raise ValueError("MCQ must have at least 3 options")
            if self.correct_option is None or not 0 <= self.correct_option < len(self.options):
                raise ValueError("MCQ correct_option must index into options")
        else:
            if not self.model_answer:
                raise ValueError("Descriptive questions require a model_answer")
            if not self.rubric:
                raise ValueError("Descriptive questions require a rubric")
        return self


class QuestionSet(BaseModel):
    questions: list[GeneratedQuestion] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _drop_invalid_items(cls, data):
        """Keep every well-formed question and drop malformed ones, instead of rejecting the whole set
        (smaller fallback models occasionally get one item wrong). At least one valid question is required;
        callers re-generate any shortfall."""
        if isinstance(data, dict) and isinstance(data.get("questions"), list):
            valid = []
            for q in data["questions"]:
                try:
                    valid.append(GeneratedQuestion.model_validate(q))
                except ValidationError:
                    continue
            if valid:
                return {**data, "questions": valid}
        return data


class AnswerEvaluation(BaseModel):
    question_id: str
    awarded_points: float = Field(ge=0)
    feedback: str
    criteria_met: list[str] = Field(default_factory=list)
    misconception: str | None = None


class EvaluationBatch(BaseModel):
    evaluations: list[AnswerEvaluation]


class EvaluationSummary(BaseModel):
    overall_feedback: str
    strengths: list[str] = Field(default_factory=list)
    improvement_areas: list[str] = Field(default_factory=list)
    repeated_mistakes: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)


class ProfileAnalysis(BaseModel):
    summary: str
    knowledge_gaps: list[str] = Field(default_factory=list)
    misconceptions: list[str] = Field(default_factory=list)
    learning_style_observations: list[str] = Field(default_factory=list)
    recommended_focus: list[str] = Field(default_factory=list)
    evidence_requests: list[str] = Field(default_factory=list)


ActivityLit = Literal[
    "conceptual_explanation", "guided_practice", "mcq_quiz", "practical_coding", "assignment", "revision_session"
]


class RoadmapItemOut(BaseModel):
    topic_id: str
    activity_type: ActivityLit
    title: str
    description: str = ""
    est_minutes: int = Field(ge=5, le=600)


class RoadmapWeekOut(BaseModel):
    week: int = Field(ge=1)
    focus: str
    objectives: list[str] = Field(default_factory=list)
    items: list[RoadmapItemOut] = Field(min_length=1)


class RoadmapOut(BaseModel):
    title: str
    rationale: str
    weeks: list[RoadmapWeekOut] = Field(min_length=1)


class ExplanationOut(BaseModel):
    title: str
    explanation: str = Field(min_length=20)
    key_points: list[str] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)
    practical_illustration: str = ""
    sources_used: list[int] = Field(default_factory=list)
    material_coverage: Literal["full", "partial", "none"] = "partial"
    coverage_note: str = ""


class AnswerOut(BaseModel):
    answer: str
    sources_used: list[int] = Field(default_factory=list)
    answered_from_material: bool
    note: str = ""


class GuidedPracticeOut(BaseModel):
    title: str
    worked_example: str
    steps: list[str] = Field(default_factory=list)
    tips: list[str] = Field(default_factory=list)


class RevisionOut(BaseModel):
    title: str
    summary: str
    key_points: list[str] = Field(default_factory=list)
    common_mistakes: list[str] = Field(default_factory=list)

    @field_validator("key_points")
    @classmethod
    def _kp(cls, v):
        return v[:12]


# ---------------------------------------------------------------- conversational assessment
DimensionLit = Literal["theoretical_knowledge", "conceptual_understanding", "practical_skills"]
DifficultyLit = Literal["beginner", "intermediate", "advanced"]


class ConvQuestion(BaseModel):
    topic_id: str
    dimension: DimensionLit
    difficulty: DifficultyLit
    question: str = Field(min_length=10)
    intent: str = ""  # what the question probes (for traceability)
    model_answer: str = Field(min_length=5)
    rubric: list[RubricCriterion] = Field(min_length=1, max_length=5)
    is_follow_up: bool = False


class ConvEvaluation(BaseModel):
    # What kind of message this is - decided separately from how well it scores.
    message_type: Literal["answer", "help_request", "unrelated"] = "answer"
    is_answer: bool | None = None  # legacy flag; derived from message_type
    awarded_points: float = Field(ge=0)  # rubric score of the message content, always computed
    feedback: str = ""
    criteria_met: list[str] = Field(default_factory=list)
    misconception: str | None = None
    weak_prerequisite: str | None = None


class ConvStartOut(BaseModel):
    message: str = Field(min_length=5)  # warm opening that acknowledges the student's difficulties
    question: ConvQuestion


class ConvTurnOut(BaseModel):
    evaluation: ConvEvaluation
    message: str = Field(min_length=2)  # supportive reply to the student (no answer-key leakage)
    next_question: ConvQuestion | None = None


class ConvSummaryOut(BaseModel):
    summary: str
    strengths: list[str] = Field(default_factory=list)
    knowledge_gaps: list[str] = Field(default_factory=list)
    misconceptions: list[str] = Field(default_factory=list)
    weak_prerequisites: list[str] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(default_factory=list)


# ---------------- Weekly Progress Report Agent (additive) ----------------
class ReportRevisionItem(BaseModel):
    topic: str = Field(min_length=2, max_length=120)
    recommendation: str = Field(min_length=10, max_length=600)
    source_refs: list[int] = Field(default_factory=list)


class WeeklyReportOut(BaseModel):
    """Narrative sections only. Every number shown to the student comes from backend-computed metrics, never from here."""
    overview: str = Field(min_length=20, max_length=1500)
    achievements: list[str] = Field(default_factory=list, max_length=8)
    strengths: list[str] = Field(default_factory=list, max_length=8)
    improvements: list[str] = Field(default_factory=list, max_length=8)
    revision: list[ReportRevisionItem] = Field(default_factory=list, max_length=6)
    next_week_plan: list[str] = Field(min_length=1, max_length=8)
    limitations: list[str] = Field(default_factory=list, max_length=8)


class SubjectDescriptionOut(BaseModel):
    description: str = Field(min_length=20, max_length=2000)
