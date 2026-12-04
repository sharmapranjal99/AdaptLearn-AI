"""Agent 5 - Assessment & Evaluation Agent.

* Objective (MCQ) answers are graded automatically.
* Descriptive answers are graded by the LLM against the stored rubric/model answer.
* Produces topic-wise scores, repeated-mistake detection, pre/post comparison and a
  structured feedback report.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from bson import ObjectId
from pymongo.database import Database

from app.agents import prompts as P
from app.core.errors import LLMUnavailableError
from app.database import collections as C
from app.models.domain import TYPE_TO_DIMENSION, evidence_source
from app.schemas.llm_outputs import EvaluationBatch, EvaluationSummary
from app.services.llm_service import LLMClient
from app.utils.common import utcnow


@dataclass
class EvaluationResult:
    items: list[dict]
    topic_scores: dict[str, dict]
    overall_score: float
    total_awarded: float
    total_max: float
    attempted: int
    total: int
    completion: float
    summary: dict | None = None
    comparison: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "items": self.items, "topic_scores": self.topic_scores, "overall_score": self.overall_score,
            "total_awarded": self.total_awarded, "total_max": self.total_max, "attempted": self.attempted,
            "total": self.total, "completion": self.completion, "summary": self.summary, "comparison": self.comparison,
        }


def _is_blank(ans) -> bool:
    return ans is None or (isinstance(ans, str) and not ans.strip())


def _mcq_index(ans) -> int | None:
    if isinstance(ans, bool):
        return None
    if isinstance(ans, int):
        return ans
    if isinstance(ans, str) and ans.strip().lstrip("-").isdigit():
        return int(ans.strip())
    return None


class AssessmentEvaluationAgent:
    name = "evaluation_agent"
    BATCH = 8

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    # ------------------------------------------------------------------ grading
    def evaluate(self, questions: list[dict], answers: dict[str, dict]) -> EvaluationResult:
        items: list[dict] = []
        pending_llm: list[tuple[dict, dict]] = []
        for q in questions:
            qid = str(q["_id"])
            a = answers.get(qid) or {}
            ans, conf = a.get("answer"), a.get("confidence")
            base = {"question_id": qid, "topic_id": q["topic_id"], "topic_name": q.get("topic_name"), "type": q["type"],
                    "difficulty": q["difficulty"], "max_points": float(q["max_points"]), "answer": ans, "confidence": conf,
                    "attempted": not _is_blank(ans), "misconception": None}
            if q["type"] == "mcq":
                idx = _mcq_index(ans)
                correct = q["answer_key"]["correct_option"]
                ok = idx is not None and idx == correct
                base.update(awarded_points=1.0 if ok else 0.0, correct=ok,
                            feedback="Correct." if ok else ("Not answered." if idx is None else
                                                            f"Incorrect. The correct answer is option {chr(65 + correct)}."),
                            graded_by="auto")
                if not ok and idx is not None and (conf or 0) >= 4:
                    base["misconception"] = f"Confidently chose a wrong option on: {q['prompt'][:120]}"
                items.append(base)
            elif not base["attempted"]:
                base.update(awarded_points=0.0, correct=False, feedback="Not answered.", graded_by="auto")
                items.append(base)
            else:
                items.append(base)
                pending_llm.append((q, base))

        for i in range(0, len(pending_llm), self.BATCH):
            self._grade_descriptive(pending_llm[i : i + self.BATCH])

        topic_acc: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        names: dict[str, str] = {}
        for it in items:
            it["score_ratio"] = round(it["awarded_points"] / it["max_points"], 4) if it["max_points"] else 0.0
            topic_acc[it["topic_id"]][0] += it["awarded_points"]
            topic_acc[it["topic_id"]][1] += it["max_points"]
            names[it["topic_id"]] = it.get("topic_name") or it["topic_id"]
        topic_scores = {t: {"name": names[t], "score": round(100 * a / m, 1) if m else 0.0, "awarded": a, "max": m}
                        for t, (a, m) in topic_acc.items()}
        total_a = sum(it["awarded_points"] for it in items)
        total_m = sum(it["max_points"] for it in items)
        attempted = sum(1 for it in items if it["attempted"])
        return EvaluationResult(
            items=items, topic_scores=topic_scores, overall_score=round(100 * total_a / total_m, 1) if total_m else 0.0,
            total_awarded=round(total_a, 2), total_max=round(total_m, 2), attempted=attempted, total=len(items),
            completion=round(attempted / len(items), 4) if items else 0.0,
        )

    def _grade_descriptive(self, batch: list[tuple[dict, dict]]) -> None:
        blocks = []
        for q, it in batch:
            blocks.append(json.dumps({
                "question_id": it["question_id"], "type": q["type"], "question": q["prompt"], "max_points": q["max_points"],
                "rubric": q.get("rubric"), "model_answer": (q.get("answer_key") or {}).get("model_answer"),
                "student_answer": str(it["answer"])[:4000],
            }, ensure_ascii=False))
        out = self.llm.complete_json(
            agent=self.name, system=P.EVALUATION_SYSTEM, user=P.EVALUATION_USER.format(items="\n".join(blocks)),
            schema=EvaluationBatch, temperature=0.0,
        )
        by_id = {e.question_id: e for e in out.evaluations}
        for q, it in batch:
            ev = by_id.get(it["question_id"])
            if ev is None:
                raise LLMUnavailableError("The AI evaluator skipped an answer; please resubmit.")
            pts = max(0.0, min(float(q["max_points"]), ev.awarded_points))
            it.update(awarded_points=round(pts, 2), correct=pts >= 0.6 * q["max_points"], feedback=ev.feedback,
                      criteria_met=ev.criteria_met, misconception=ev.misconception, graded_by="llm_rubric")

    # ------------------------------------------------------------------ reporting
    @staticmethod
    def compare(previous: dict[str, float | None], result: EvaluationResult) -> list[dict]:
        out = []
        for tid, ts in result.topic_scores.items():
            pre = previous.get(tid)
            out.append({"topic_id": tid, "topic_name": ts["name"], "pre": pre, "post": ts["score"],
                        "change": None if pre is None else round(ts["score"] - pre, 1)})
        return out

    @staticmethod
    def repeated_mistakes(items: list[dict]) -> list[str]:
        miss = Counter((it.get("misconception") or "").strip().lower()[:80] for it in items if it.get("misconception"))
        wrong_topics = Counter(it["topic_name"] for it in items if it["attempted"] and it["score_ratio"] < 0.5)
        out = [f"Repeated errors in {t} ({n} questions)" for t, n in wrong_topics.items() if n >= 2]
        out += [m for m, n in miss.items() if n >= 2]
        return out

    def summarize(self, kind: str, result: EvaluationResult, previous: dict[str, float | None]) -> dict:
        result.comparison = self.compare(previous, result)
        repeated = self.repeated_mistakes(result.items)
        try:
            lines = [
                f"{it['topic_name']} | {it['type']} | {it['awarded_points']}/{it['max_points']} | {it['feedback'][:200]} | {it.get('misconception') or '-'}"
                for it in result.items
            ]
            s = self.llm.complete_json(
                agent=self.name, system=P.SUMMARY_SYSTEM,
                user=P.SUMMARY_USER.format(
                    kind=kind, overall=result.overall_score,
                    topics=json.dumps({v["name"]: v["score"] for v in result.topic_scores.values()}),
                    previous=json.dumps({c["topic_name"]: c["pre"] for c in result.comparison}),
                    items="\n".join(lines),
                ),
                schema=EvaluationSummary, temperature=0.3,
            )
            summary = {**s.model_dump(), "generated_by": "llm"}
            summary["repeated_mistakes"] = list(dict.fromkeys(summary["repeated_mistakes"] + repeated))
        except LLMUnavailableError:
            if any(it.get("graded_by") == "llm_rubric" for it in result.items):
                raise
            # Objective-only results can be summarised from the computed data without an LLM.
            weak = [v["name"] for v in result.topic_scores.values() if v["score"] < 50]
            strong = [v["name"] for v in result.topic_scores.values() if v["score"] >= 70]
            summary = {
                "overall_feedback": f"You scored {result.overall_score}% ({result.attempted}/{result.total} answered). "
                                    "AI-written feedback is unavailable right now; this summary is computed from your scores.",
                "strengths": strong, "improvement_areas": weak, "repeated_mistakes": repeated,
                "next_steps": [f"Review {w}" for w in weak], "generated_by": "rules",
            }
        result.summary = summary
        return summary

    # ------------------------------------------------------------------ persistence
    @staticmethod
    def record_answers(db: Database, student_id: ObjectId, subject_id: ObjectId, event_id: ObjectId, event_type: str,
                       result: EvaluationResult, source: str | None = None) -> None:
        now = utcnow()
        src = source or evidence_source({"event_type": event_type})
        docs = [
            {
                "student_id": student_id, "subject_id": subject_id, "event_id": event_id, "event_type": event_type,
                "source": src, "dimension": TYPE_TO_DIMENSION.get(it["type"], "conceptual_understanding"),
                "assessment_id": event_id if event_type == "assessment" else None,
                "question_id": ObjectId(it["question_id"]), "topic_id": it["topic_id"], "question_type": it["type"],
                "difficulty": it["difficulty"], "answer": it["answer"], "confidence": it.get("confidence"),
                "awarded_points": it["awarded_points"], "max_points": it["max_points"], "score_ratio": it["score_ratio"],
                "feedback": it.get("feedback"), "misconception": it.get("misconception"), "graded_by": it.get("graded_by"),
                "created_at": now,
            }
            for it in result.items
        ]
        if docs:
            db[C.STUDENT_ANSWERS].insert_many(docs)
