"""Agent 1 - Student Profiling Agent.

Builds the structured learner profile from evidence (deterministic), then uses the
LLM to write an evidence-grounded analysis: knowledge gaps, misconceptions, focus
areas and requests for missing evidence.
"""
from __future__ import annotations

import json

from bson import ObjectId
from pymongo.database import Database

from app.agents import prompts as P
from app.database import collections as C
from app.schemas.llm_outputs import ProfileAnalysis
from app.services import profile_service
from app.services.llm_service import LLMClient
from app.utils.common import utcnow


class StudentProfilingAgent:
    name = "profiling_agent"

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def build_profile(self, db: Database, student_id: ObjectId, subject: dict) -> dict:
        return profile_service.recompute_profile(db, student_id, subject)

    def analyze(self, db: Database, student_id: ObjectId, subject: dict, profile: dict | None = None) -> dict:
        profile = profile or profile_service.ensure_profile(db, student_id, subject)
        measured = {
            "overall_mastery": profile.get("overall_mastery"),
            "dimensions": profile.get("dimensions"),
            "topic_scores": {v["name"]: {"score": v["score"], "evidence": v["evidence_count"]}
                             for v in (profile.get("topic_scores") or {}).values()},
            "confidence": profile.get("confidence"),
            "strengths": profile.get("strengths"),
            "weaknesses": profile.get("weaknesses"),
            "self_vs_measured": [
                {"topic": s["topic"], "self_estimate": s["self_estimate"], "measured": s["measured"]}
                for s in profile.get("self_vs_measured", [])
            ],
            "prior_academic_self_reported": (profile.get("prior_academic") or {}).get("grade_percent"),
            "evidence_count": profile.get("evidence_count", 0),
        }
        out = self.llm.complete_json(
            agent=self.name,
            system=P.PROFILING_SYSTEM,
            user=P.PROFILING_USER.format(
                subject=subject["name"],
                topics=", ".join(t["name"] for t in subject.get("topics", [])),
                profile_json=json.dumps(measured, default=str, indent=1),
                misconceptions="; ".join(profile.get("misconceptions", [])[:8]) or "none recorded",
                goals="; ".join(profile.get("learning_goals") or []) or "not provided",
                study_time=profile.get("daily_study_minutes") or "not provided",
            ),
            schema=ProfileAnalysis,
            temperature=0.3,
        )
        analysis = {**out.model_dump(), "generated_at": utcnow(), "evidence_count": profile.get("evidence_count", 0)}
        db[C.STUDENT_PROFILES].update_one({"_id": profile["_id"]}, {"$set": {"analysis": analysis}})
        return analysis
