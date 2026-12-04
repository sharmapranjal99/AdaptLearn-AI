"""Question storage. Answer keys and rubrics live in the `questions` collection and
are stripped from anything sent to a student before evaluation."""
from __future__ import annotations

from bson import ObjectId
from pymongo.database import Database

from app.database import collections as C
from app.schemas.llm_outputs import GeneratedQuestion
from app.utils.common import stem_hash, utcnow

PUBLIC_FIELDS = ("_id", "topic_id", "topic_name", "type", "difficulty", "prompt", "options", "max_points", "hint")


def max_points_for(q: GeneratedQuestion) -> float:
    if q.type == "mcq":
        return 1.0
    return float(sum(c.points for c in (q.rubric or [])) or 5.0)


def seen_stem_hashes(db: Database, student_id: ObjectId, subject_id: ObjectId) -> set[str]:
    qids = db[C.STUDENT_ANSWERS].distinct("question_id", {"student_id": student_id, "subject_id": subject_id})
    return {q["stem_hash"] for q in db[C.QUESTIONS].find({"_id": {"$in": qids}}, {"stem_hash": 1}) if q.get("stem_hash")}


def recent_prompts(db: Database, student_id: ObjectId, subject_id: ObjectId, limit: int = 25) -> list[str]:
    qids = db[C.STUDENT_ANSWERS].distinct("question_id", {"student_id": student_id, "subject_id": subject_id})
    return [q["prompt"][:160] for q in db[C.QUESTIONS].find({"_id": {"$in": qids}}, {"prompt": 1}).sort("_id", -1).limit(limit)]


def store_questions(
    db: Database, generated: list[GeneratedQuestion], subject: dict, *, source: str, sources: list[dict] | None = None,
    exclude_hashes: set[str] | None = None,
) -> list[dict]:
    topics = {t["id"]: t["name"] for t in subject.get("topics", [])}
    exclude_hashes = exclude_hashes or set()
    docs, seen = [], set()
    for q in generated:
        if q.topic_id not in topics:
            continue
        h = stem_hash(q.prompt)
        if h in seen or h in exclude_hashes:
            continue
        seen.add(h)
        refs = [sources[i - 1] for i in q.source_refs if sources and 1 <= i <= len(sources)]
        docs.append(
            {
                "_id": ObjectId(), "subject_id": subject["_id"], "topic_id": q.topic_id, "topic_name": topics[q.topic_id],
                "type": q.type, "difficulty": q.difficulty, "prompt": q.prompt.strip(), "options": q.options,
                "answer_key": {"correct_option": q.correct_option, "model_answer": q.model_answer},
                "rubric": [c.model_dump() for c in q.rubric or []], "explanation": q.explanation, "hint": q.hint,
                "max_points": max_points_for(q), "source_refs": refs, "stem_hash": h, "generated_by": source,
                "created_at": utcnow(),
            }
        )
    if docs:
        db[C.QUESTIONS].insert_many(docs)
    return docs


def public_question(q: dict) -> dict:
    return {k: q.get(k) for k in PUBLIC_FIELDS}


def revealed_question(q: dict) -> dict:
    out = public_question(q)
    out.update({"answer_key": q.get("answer_key"), "rubric": q.get("rubric"), "explanation": q.get("explanation"),
                "source_refs": q.get("source_refs", [])})
    return out


def load_questions(db: Database, ids: list[ObjectId]) -> list[dict]:
    by_id = {q["_id"]: q for q in db[C.QUESTIONS].find({"_id": {"$in": ids}})}
    return [by_id[i] for i in ids if i in by_id]
