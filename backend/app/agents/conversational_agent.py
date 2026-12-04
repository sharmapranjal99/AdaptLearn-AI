"""Conversational Assessment Agent.

A supportive, adaptive dialogue that produces *measurable, traceable* knowledge evidence.

Division of labour (keeps the assessment auditable, not a free-form chatbot):
* A deterministic PLANNER decides what to probe next: topic coverage, dimension rotation
  (theoretical -> conceptual -> practical), one follow-up after a partial answer or
  misconception, adaptive difficulty (up after >=75%, down after <40%) and the stopping rule
  (enough evidence per topic, or the question budget).
* The LLM writes the question + hidden rubric for that target, grades each reply against the
  rubric with partial credit, separates genuine answers from help requests, and writes a
  supportive message.
* Every graded answer is written to `student_answers` (source=conversational | learning_check,
  dimension, topic, difficulty, rubric score, misconception, weak prerequisite) with the session
  id as its evidence event, so the profile, curriculum planner and RL context use it directly.

Modes: "assessment" (onboarding, several topics) and "learning_check" (a 1-2 question
"explain it in your own words" check during learning).
"""
from __future__ import annotations

import json

from bson import ObjectId
from pymongo.database import Database

from app.agents import prompts as P
from app.database import collections as C
from app.models.domain import difficulty_for_score
from app.rag.retriever import HybridRetriever, format_context
from app.schemas.llm_outputs import ConvQuestion, ConvStartOut, ConvSummaryOut, ConvTurnOut
from app.services import profile_service
from app.services.llm_service import LLMClient
from app.utils.common import utcnow

LEVELS = ["beginner", "intermediate", "advanced"]
DIMENSION_CYCLE = ["conceptual_understanding", "theoretical_knowledge", "practical_skills"]
MODE_LIMITS = {  # (min evaluated answers, max evaluated answers, answers needed per topic)
    "assessment": (4, 10, 2),
    "learning_check": (1, 2, 1),
}
MAX_TURNS_WITHOUT_ANSWER = 3  # end the conversation after this many consecutive non-answers
MAX_REASKS_PER_QUESTION = 1  # a question is re-phrased at most once, then the teacher moves on


HELP_PHRASES = ("what do you mean", "can you explain", "could you explain", "please explain", "i don't understand the question",
                "i dont understand the question", "what does that mean", "can you repeat", "sorry, what", "can you clarify")


def counts_as_answer(message_type: str, message: str) -> bool:
    """Deterministic safety net around the LLM's classification: a clear statement about the topic is never thrown away
    as a 'help request' (the LLM sometimes conflates 'answers a different aspect' with 'not an answer')."""
    if message_type == "answer":
        return True
    text = message.strip().lower()
    looks_like_statement = "?" not in text and len(text.split()) >= 6 and not text.startswith(HELP_PHRASES)
    return message_type == "help_request" and looks_like_statement


def _step(level: str, ratio: float) -> str:
    i = LEVELS.index(level)
    if ratio >= 0.75:
        i = min(i + 1, len(LEVELS) - 1)
    elif ratio < 0.4:
        i = max(i - 1, 0)
    return LEVELS[i]


class ConversationalAssessmentAgent:
    name = "conversational_agent"

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    # ------------------------------------------------------------------ planning (deterministic)
    @staticmethod
    def initial_topic_state(topics: list[dict], profile: dict | None) -> dict:
        state = {}
        for t in topics:
            est = profile_service.topic_estimate(profile, t["id"])
            state[t["id"]] = {"name": t["name"], "has_practical": t.get("has_practical", True),
                              "difficulty": difficulty_for_score(est), "asked": 0, "evaluated": 0,
                              "ratios": [], "dimensions_done": []}
        return state

    @staticmethod
    def limits(session: dict) -> tuple[int, int, int]:
        lo, hi, per_topic = MODE_LIMITS[session["mode"]]
        n_topics = len(session["topic_state"])
        hi = min(hi, max(lo, per_topic * n_topics + (1 if session["mode"] == "assessment" else 0)))
        return lo, hi, per_topic

    @classmethod
    def evidence_sufficient(cls, session: dict) -> bool:
        ts = session["topic_state"]
        evaluated = sum(t["evaluated"] for t in ts.values())
        lo, hi, per_topic = cls.limits(session)
        return evaluated >= hi or (evaluated >= lo and all(t["evaluated"] >= per_topic for t in ts.values()))

    @classmethod
    def plan_next(cls, session: dict) -> dict | None:
        """Next coverage target {topic_id, dimension, difficulty, follow_up=False}, or None when evidence is sufficient.
        (Follow-ups on partial answers are decided per turn - see conversational_service.reply.)"""
        if cls.evidence_sufficient(session):
            return None
        ts = session["topic_state"]
        tid = min(ts, key=lambda k: (ts[k]["evaluated"], ts[k]["asked"]))
        t = ts[tid]
        # theory-only topics still get a "practical" turn: an applied scenario rather than code
        dim = next((d for d in DIMENSION_CYCLE if d not in t["dimensions_done"]), DIMENSION_CYCLE[t["asked"] % 3])
        return {"topic_id": tid, "dimension": dim, "difficulty": t["difficulty"], "follow_up": False}

    # ------------------------------------------------------------------ LLM steps
    def _context(self, db: Database, subject: dict, topic_name: str, top_k: int = 3) -> tuple[str, list]:
        try:
            chunks = HybridRetriever(db).retrieve(str(subject["_id"]), topic_name, top_k=top_k)
        except Exception:  # noqa: BLE001 - retrieval is optional context for question writing
            chunks = []
        return format_context(chunks), [c.citation() for c in chunks]

    def opening(self, db: Database, session: dict, subject: dict, target: dict) -> ConvStartOut:
        t = session["topic_state"][target["topic_id"]]
        ctx, _ = self._context(db, subject, t["name"])
        out = self.llm.complete_json(
            agent=self.name, system=P.CONV_SYSTEM, schema=ConvStartOut, temperature=0.6,
            user=P.CONV_START_USER.format(
                subject=subject["name"], topics=", ".join(v["name"] for v in session["topic_state"].values()),
                difficulties=session.get("difficulties") or "not specified", mode=session["mode"],
                topic_id=target["topic_id"], topic_name=t["name"], dimension=target["dimension"],
                difficulty=target["difficulty"], context=ctx,
            ),
        )
        out.question = self._pin(out.question, target)
        return out

    def _ask(self, session: dict, target: dict, note: str) -> str:
        nt = session["topic_state"][target["topic_id"]]
        return P.CONV_NEXT_ASK.format(
            topic_id=target["topic_id"], topic_name=nt["name"], dimension=target["dimension"],
            difficulty=f"{target['difficulty']} (one level harder if their last answer was strong, easier if weak)",
            follow_up_note=note)

    def respond(self, db: Database, session: dict, subject: dict, question: dict, student_message: str,
                next_target: dict | None, allow_follow_up: bool, allow_repeat: bool,
                skip_target: dict | None = None) -> ConvTurnOut:
        """One LLM call: grade the reply and write the next turn following explicit branch rules.
        The caller then enforces the branch actually taken (see conversational_service.reply)."""
        t = session["topic_state"][question["topic_id"]]
        history = "\n".join(
            f"{'Teacher' if turn['role'] == 'ai' else 'Student'}: {(turn.get('question') or {}).get('question') or turn['text']}"
            for turn in session["turns"][-6:]
        )
        rules = []
        if allow_repeat:
            rule_a = P.CONV_NEXT_REPEAT
        elif skip_target:
            rule_a = ("Do NOT ask that question again. Kindly say it's fine to leave it for now, then move on. "
                      + self._ask(session, skip_target, "A different angle - is_follow_up=false."))
        else:
            rule_a = P.CONV_NEXT_STOP
        rules.append('(a) If message_type is "help_request" or "unrelated": ' + rule_a)
        if allow_follow_up:
            rules.append("(b) Else, if the answer scored roughly 20-70% of the points or revealed a misconception: ask ONE "
                         "follow-up on the SAME topic and dimension that probes that specific gap (is_follow_up=true).")
        if next_target:
            rules.append("(c) Otherwise: " + self._ask(session, next_target, "Move on naturally (is_follow_up=false)."))
        else:
            rules.append("(c) Otherwise: " + P.CONV_NEXT_STOP)
        nxt = "Choose the next step by these rules:\n" + "\n".join(rules)
        ctx, _ = self._context(db, subject, t["name"], top_k=2)  # per-turn: fewer tokens
        out = self.llm.complete_json(
            agent=self.name, system=P.CONV_SYSTEM, schema=ConvTurnOut, temperature=0.3,
            user=P.CONV_TURN_USER.format(
                subject=subject["name"], topic_name=t["name"], topic_id=question["topic_id"], dimension=question["dimension"],
                difficulty=question["difficulty"], question=question["question"], model_answer=question["model_answer"],
                rubric=json.dumps(question["rubric"]), max_points=question["max_points"], history=history,
                student_message=student_message[:4000], next_instruction=nxt, context=ctx,
            ),
        )
        ev = out.evaluation
        ev.awarded_points = max(0.0, min(float(question["max_points"]), ev.awarded_points))
        ev.is_answer = counts_as_answer(ev.message_type, student_message)
        if not ev.is_answer:
            ev.awarded_points = 0.0
        return out

    def summarize(self, subject: dict, evaluated: list[dict], topic_scores: dict) -> ConvSummaryOut:
        items = "\n".join(
            f"{e['topic_name']} | {e['dimension']} | {e['difficulty']} | {e['awarded_points']}/{e['max_points']} | "
            f"{e['feedback'][:160]} | {e.get('misconception') or '-'} | {e.get('weak_prerequisite') or '-'}"
            for e in evaluated
        )
        return self.llm.complete_json(
            agent=self.name, system=P.CONV_SUMMARY_SYSTEM, schema=ConvSummaryOut, temperature=0.3,
            user=P.CONV_SUMMARY_USER.format(subject=subject["name"], items=items or "(no graded answers)",
                                            topic_scores=json.dumps(topic_scores)),
        )

    @staticmethod
    def _pin(q: ConvQuestion | None, target: dict) -> ConvQuestion | None:
        """The planner, not the LLM, owns topic/dimension/difficulty."""
        if q is None:
            return None
        q.topic_id, q.dimension, q.difficulty = target["topic_id"], target["dimension"], target["difficulty"]
        q.is_follow_up = bool(target.get("follow_up"))
        return q

    # ------------------------------------------------------------------ evidence
    @staticmethod
    def question_record(q: ConvQuestion) -> dict:
        return {**q.model_dump(), "id": str(ObjectId()), "max_points": float(sum(c.points for c in q.rubric))}

    @staticmethod
    def record_evidence(db: Database, session: dict, question: dict, evaluation: dict, answer_text: str,
                        confidence: int | None) -> None:
        ratio = round(evaluation["awarded_points"] / question["max_points"], 4) if question["max_points"] else 0.0
        db[C.STUDENT_ANSWERS].insert_one({
            "student_id": session["student_id"], "subject_id": session["subject_id"],
            "event_id": session["_id"], "event_type": "conversation",
            "source": "learning_check" if session["mode"] == "learning_check" else "conversational",
            "dimension": question["dimension"], "question_id": None, "conversation_question_id": question["id"],
            "topic_id": question["topic_id"], "question_type": "conversational", "difficulty": question["difficulty"],
            "question_text": question["question"], "answer": answer_text[:4000], "confidence": confidence,
            "awarded_points": evaluation["awarded_points"], "max_points": question["max_points"], "score_ratio": ratio,
            "feedback": evaluation.get("feedback"), "misconception": evaluation.get("misconception"),
            "weak_prerequisite": evaluation.get("weak_prerequisite"), "criteria_met": evaluation.get("criteria_met", []),
            "graded_by": "llm_rubric", "created_at": utcnow(),
        })
