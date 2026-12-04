"""Agent 4 - Assignment Generation Agent.

Generates topic-specific questions (MCQ / conceptual / scenario / problem-solving /
coding) at a difficulty adapted to the student's measured mastery, grounded in RAG
context, with answer keys + rubrics stored separately from what students see, and
de-duplicated against questions the student has already answered.
"""
from __future__ import annotations

from bson import ObjectId
from pymongo.database import Database

from app.agents import prompts as P
from app.models.domain import difficulty_for_score
from app.rag.retriever import HybridRetriever, RetrievedChunk, format_context
from app.schemas.llm_outputs import QuestionSet
from app.services import questions as qsvc
from app.services.profile_service import topic_estimate
from app.services.llm_service import LLMClient


class AssignmentGenerationAgent:
    name = "assignment_agent"

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    @staticmethod
    def topic_difficulties(topics: list[dict], difficulty: str, profile: dict | None) -> dict[str, str]:
        out = {}
        for t in topics:
            if difficulty != "auto":
                out[t["id"]] = difficulty
            else:
                # measured mastery when available, else the low-weight prior estimate (beginner if unknown)
                out[t["id"]] = difficulty_for_score(topic_estimate(profile, t["id"]))
        return out

    @staticmethod
    def distribute(count: int, topic_ids: list[str]) -> dict[str, int]:
        per = {t: count // len(topic_ids) for t in topic_ids}
        for t in topic_ids[: count % len(topic_ids)]:
            per[t] += 1
        return {t: n for t, n in per.items() if n > 0}

    def retrieve_context(self, db: Database, subject: dict, topics: list[dict]) -> list[RetrievedChunk]:
        retriever = HybridRetriever(db)
        seen, chunks = set(), []
        k = 3 if len(topics) > 1 else 5
        for t in topics:
            for c in retriever.retrieve(str(subject["_id"]), f"{t['name']} {t.get('description', '')}", top_k=k):
                if c.chunk_id not in seen:
                    seen.add(c.chunk_id)
                    chunks.append(c)
        return chunks[:10]

    def generate(
        self, db: Database, *, subject: dict, topics: list[dict], difficulty: str, count: int, types: list[str],
        purpose: str, student_id: ObjectId | None = None, profile: dict | None = None,
        chunks: list[RetrievedChunk] | None = None,
    ) -> list[dict]:
        diffs = self.topic_difficulties(topics, difficulty, profile)
        dist = self.distribute(count, [t["id"] for t in topics])
        specs = "\n".join(
            f"- topic_id={t['id']} | {t['name']} | {dist.get(t['id'], 0)} question(s) | difficulty={diffs[t['id']]}"
            + ("" if t.get("has_practical", True) else " | theory-only (no coding)")
            for t in topics if dist.get(t["id"])
        )
        avoid, exclude = [], set()
        if student_id is not None:
            avoid = qsvc.recent_prompts(db, student_id, subject["_id"])
            exclude = qsvc.seen_stem_hashes(db, student_id, subject["_id"])
        chunks = chunks if chunks is not None else self.retrieve_context(db, subject, topics)

        out = self.llm.complete_json(
            agent=self.name, system=P.QUESTION_SYSTEM,
            user=P.QUESTION_USER.format(
                subject=subject["name"], purpose=purpose, count=count, topic_specs=specs, types=", ".join(types),
                avoid="\n".join(f"- {a}" for a in avoid) or "(none)", context=format_context(chunks),
            ),
            schema=QuestionSet, temperature=0.6, max_tokens=12000,
        )
        allowed = set(types)
        valid = [q for q in out.questions if q.type in allowed][:count]
        sources = [c.citation() for c in chunks]
        return qsvc.store_questions(db, valid, subject, source=self.name, sources=sources, exclude_hashes=exclude)
