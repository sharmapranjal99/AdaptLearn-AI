"""Agent 3 - Explanation Generation Agent (RAG-grounded)."""
from __future__ import annotations

from bson import ObjectId
from pymongo.database import Database

from app.agents import prompts as P
from app.database import collections as C
from app.rag.retriever import HybridRetriever, RetrievedChunk, format_context
from app.schemas.llm_outputs import AnswerOut, ExplanationOut
from app.services.llm_service import LLMClient
from app.utils.common import utcnow

MAX_HISTORY_TURNS = 6


def _citations(chunks: list[RetrievedChunk], used: list[int]) -> list[dict]:
    out = []
    for n in used:
        if 1 <= n <= len(chunks):
            out.append({"ref": n, **chunks[n - 1].citation()})
    return out


class ExplanationAgent:
    name = "explanation_agent"

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def retrieve(self, db: Database, subject_id, query: str, top_k: int = 5) -> list[RetrievedChunk]:
        return HybridRetriever(db).retrieve(str(subject_id), query, top_k=top_k)

    def explain(self, *, subject: dict, topic: dict, level: str, chunks: list[RetrievedChunk], focus: str = "",
                misconceptions: list[str] | None = None) -> dict:
        out = self.llm.complete_json(
            agent=self.name, system=P.EXPLANATION_SYSTEM,
            user=P.EXPLANATION_USER.format(
                subject=subject["name"], topic=topic["name"], topic_description=topic.get("description", ""), level=level,
                focus=focus or "none specified", misconceptions="; ".join((misconceptions or [])[:5]) or "none recorded",
                context=format_context(chunks),
            ),
            schema=ExplanationOut, temperature=0.4,
        )
        data = out.model_dump()
        if not chunks:
            data["material_coverage"] = "none"
            data["coverage_note"] = ("No uploaded course material was found for this topic, so this explanation is general "
                                     "knowledge and is NOT grounded in your course documents.")
        data["sources"] = _citations(chunks, out.sources_used)
        data["grounded"] = bool(chunks) and data["material_coverage"] != "none" and bool(data["sources"])
        data["level"] = level
        data["topic_id"] = topic["id"]
        data["topic_name"] = topic["name"]
        return data

    def ask(self, db: Database, *, student_id: ObjectId, subject: dict, question: str, topic: dict | None,
            session_id: ObjectId | None) -> dict:
        session = None
        if session_id:
            session = db[C.CHAT_SESSIONS].find_one({"_id": session_id, "student_id": student_id, "subject_id": subject["_id"]})
        history = (session or {}).get("turns", [])[-MAX_HISTORY_TURNS:]
        query = question if not topic else f"{topic['name']}: {question}"
        chunks = self.retrieve(db, subject["_id"], query, top_k=5)
        if not chunks:
            data = {"answer": "I couldn't find any uploaded course material for this subject that addresses your question, so "
                              "I can't give a grounded answer. Please ask your teacher, or check that notes have been uploaded.",
                    "sources_used": [], "answered_from_material": False,
                    "note": "No relevant material retrieved."}
        else:
            hist_text = "\n".join(f"Student: {t['question']}\nTutor: {t['answer'][:600]}" for t in history) or "(none)"
            out = self.llm.complete_json(
                agent=self.name, system=P.ASK_SYSTEM,
                user=P.ASK_USER.format(subject=subject["name"], history=hist_text, context=format_context(chunks), question=question),
                schema=AnswerOut, temperature=0.2,
            )
            data = out.model_dump()
        data["sources"] = _citations(chunks, data.get("sources_used", [])) if data["answered_from_material"] else []
        turn = {"question": question, "answer": data["answer"], "answered_from_material": data["answered_from_material"],
                "sources": data["sources"], "at": utcnow()}
        if session:
            db[C.CHAT_SESSIONS].update_one({"_id": session["_id"]}, {"$push": {"turns": {"$each": [turn], "$slice": -40}},
                                                                     "$set": {"updated_at": utcnow()}})
            sid = session["_id"]
        else:
            sid = db[C.CHAT_SESSIONS].insert_one({"student_id": student_id, "subject_id": subject["_id"],
                                                  "topic_id": topic["id"] if topic else None, "turns": [turn],
                                                  "created_at": utcnow(), "updated_at": utcnow()}).inserted_id
        data["session_id"] = str(sid)
        return data
