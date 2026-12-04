"""Agent 2 - Curriculum Planning Agent.

* Generates / adjusts personalised week-by-week roadmaps from the learner profile,
  goals, time budget, previous progress and RL activity-effectiveness evidence.
* Delivers the activity the RL policy selected, delegating to the Explanation and
  Assignment agents.
"""
from __future__ import annotations

import json
import math

from bson import ObjectId
from pymongo.database import Database

from app.agents import prompts as P
from app.agents.assignment_agent import AssignmentGenerationAgent
from app.agents.explanation_agent import ExplanationAgent
from app.core.errors import ValidationFailed
from app.database import collections as C
from app.models.domain import difficulty_for_score, mastery_band
from app.rag.retriever import format_context
from app.reinforcement_learning import service as rl
from app.reinforcement_learning.actions import ACTION_BY_KEY
from app.schemas.llm_outputs import GuidedPracticeOut, RevisionOut, RoadmapOut
from app.services import profile_service
from app.services import questions as qsvc
from app.services.llm_service import LLMClient
from app.utils.common import utcnow

DEFAULT_DAILY_MINUTES = 45
STUDY_DAYS_PER_WEEK = 6
MINUTES_NEEDED = {"unknown": 180, "low": 240, "medium": 150, "high": 60}
MASTERED_SCORE, MASTERED_EVIDENCE = 80.0, 3


class CurriculumPlanningAgent:
    name = "curriculum_agent"

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm
        self.explainer = ExplanationAgent(llm)
        self.assigner = AssignmentGenerationAgent(llm)

    # ================================================================== planning
    @staticmethod
    def rl_evidence(db: Database, student_id: ObjectId) -> tuple[str, dict]:
        mine = rl.policy_stats(db, student_id)
        glob = rl.policy_stats(db, None)
        lines, best = [], {}
        for g, m in zip(glob["actions"], mine["actions"]):
            if g["observed"] == 0 and m["observed"] == 0:
                continue
            parts = [f"{g['label']} ({g['action']}):"]
            if m["observed"]:
                parts.append(f"this learner avg reward {m['avg_reward']:.2f} over {m['observed']} activities;")
            if g["observed"]:
                parts.append(f"all learners avg reward {g['avg_reward']:.2f} over {g['observed']};")
            lines.append(" ".join(parts))
            best[g["action"]] = m["avg_reward"] if m["observed"] else g["avg_reward"]
        if not lines:
            return "No RL outcome data has been collected yet - do not claim any RL-based preference.", {}
        return "\n".join(lines), best

    def plan(self, db: Database, *, student_id: ObjectId, subject: dict, profile: dict, duration_weeks: int | None = None,
             mode: str = "initial", teacher_note: str = "") -> dict:
        topics = subject.get("topics", [])
        if not topics:
            raise ValidationFailed("This subject has no topics to plan")
        scores = profile.get("topic_scores") or {}
        assumptions = []
        daily = profile.get("daily_study_minutes")
        if not daily:
            daily = DEFAULT_DAILY_MINUTES
            assumptions.append(f"Daily study time not provided; assumed {DEFAULT_DAILY_MINUTES} minutes.")
        weekly = daily * STUDY_DAYS_PER_WEEK
        estimates = profile.get("topic_estimates") or {}
        if duration_weeks is None:  # sized from the best available estimate (measured, else prior)
            needed = sum(MINUTES_NEEDED[mastery_band(profile_service.topic_estimate(profile, t["id"]))] for t in topics)
            duration_weeks = max(2, min(12, math.ceil(needed / weekly)))

        def line(t: dict) -> str:
            s = scores.get(t["id"]) or {}
            e = estimates.get(t["id"]) or {}
            status = (e.get("status") or ("measured" if s.get("score") is not None else "unknown")).upper()
            note = ""
            if s.get("score") is not None and s["score"] >= MASTERED_SCORE and s.get("evidence_count", 0) >= MASTERED_EVIDENCE:
                status, note = "MASTERED", "demonstrated mastery - at most one short revision item"
            elif e.get("status") == "estimated":
                note = "prior from " + ", ".join(sorted({x["kind"] for x in (e.get("prior") or {}).get("sources", [])}))
            est = e.get("estimate") if e.get("status") == "estimated" else None
            return f"{t['id']} | {t['name']} | {status} | {s.get('score')} | {est} | {s.get('evidence_count', 0)} | {note}"

        topic_lines = "\n".join(line(t) for t in topics)
        summary = {k: profile.get(k) for k in ("overall_mastery", "dimensions", "strengths", "weaknesses", "misconceptions",
                                               "weak_prerequisites", "evidence_by_method")}
        summary["confidence_calibration_gap"] = (profile.get("confidence") or {}).get("calibration_gap")
        sr = profile.get("self_report") or {}
        student_context = json.dumps({
            "preferred_activities": sr.get("preferred_activities") or [], "theory_experience_1to5": sr.get("theory_experience"),
            "practical_experience_1to5": sr.get("practical_experience"), "stated_difficulties": sr.get("difficulties") or None,
            "struggling_topics": sr.get("struggling_topics") or [], "previously_studied_topics": sr.get("studied_topics") or [],
        })
        records = list(db[C.ACADEMIC_RECORDS].find({"student_id": student_id, "subject_id": subject["_id"]}).limit(20))
        names = {t["id"]: t["name"] for t in topics}
        academic = "; ".join(
            f"{r['title']} ({'verified' if r.get('verified') else 'self-reported'}): "
            f"{r.get('score_percent') if r.get('score_percent') is not None else 'completed'}"
            + (f" on {', '.join(names.get(x, x) for x in r['topic_ids'])}" if r.get("topic_ids") else " (whole subject)")
            for r in records) or "none provided"
        rl_text, _ = self.rl_evidence(db, student_id)

        prev = db[C.LEARNING_ROADMAPS].find_one({"student_id": student_id, "subject_id": subject["_id"], "is_current": True})
        progress = "none"
        if prev:
            items = [i for w in prev.get("weeks", []) for i in w.get("items", [])]
            done = [i["title"] for i in items if i.get("status") == "completed"]
            progress = f"{len(done)}/{len(items)} items completed. Completed: {', '.join(done[:15]) or 'none'}"

        out = self.llm.complete_json(
            agent=self.name, system=P.CURRICULUM_SYSTEM,
            user=P.CURRICULUM_USER.format(
                subject=subject["name"], weeks=duration_weeks, weekly_minutes=weekly, topics=topic_lines,
                profile_json=json.dumps(summary, default=str), goals="; ".join(profile.get("learning_goals") or []) or "not provided",
                student_context=student_context, academic=academic, rl_evidence=rl_text, progress=progress, mode=mode,
                teacher_note=f"Teacher instructions: {teacher_note}" if teacher_note else "",
            ),
            schema=RoadmapOut, temperature=0.4, max_tokens=12000,
        )
        return self._store(db, student_id, subject, profile, out, duration_weeks, weekly, mode, assumptions, prev)

    def _store(self, db, student_id, subject, profile, out: RoadmapOut, weeks: int, weekly: int, mode, assumptions, prev) -> dict:
        names = {t["id"]: t["name"] for t in subject["topics"]}
        week_docs = []
        for w in out.weeks[:weeks]:
            items = []
            for it in w.items:
                if it.topic_id not in names:
                    continue
                items.append({"item_id": str(ObjectId()), "topic_id": it.topic_id, "topic_name": names[it.topic_id],
                              "activity_type": it.activity_type, "activity_label": ACTION_BY_KEY[it.activity_type]["label"],
                              "title": it.title, "description": it.description, "est_minutes": it.est_minutes,
                              "status": "pending", "note": ""})
            if items:
                week_docs.append({"week": len(week_docs) + 1, "focus": w.focus, "objectives": w.objectives, "items": items,
                                  "total_minutes": sum(i["est_minutes"] for i in items)})
        if not week_docs:
            raise ValidationFailed("The generated roadmap referenced no valid topics; please retry.")
        over = [w["week"] for w in week_docs if w["total_minutes"] > weekly * 1.15]
        if over:
            assumptions.append(f"Weeks {over} exceed the weekly time budget of {weekly} minutes; consider extending the plan.")

        now = utcnow()
        version = 1
        if prev:
            version = prev.get("version", 1) + 1
            db[C.LEARNING_ROADMAPS].update_many({"student_id": student_id, "subject_id": subject["_id"], "is_current": True},
                                                {"$set": {"is_current": False, "superseded_at": now}})
        doc = {
            "student_id": student_id, "subject_id": subject["_id"], "subject_name": subject["name"], "title": out.title,
            "rationale": out.rationale, "duration_weeks": len(week_docs), "weekly_minutes": weekly, "weeks": week_docs,
            "assumptions": assumptions, "mode": mode, "version": version, "is_current": True, "status": "pending_review",
            "generated_from_scores": {k: v.get("score") for k, v in (profile.get("topic_scores") or {}).items()},
            "generated_by": self.name, "review": None, "created_at": now, "updated_at": now,
        }
        doc["_id"] = db[C.LEARNING_ROADMAPS].insert_one(doc).inserted_id
        return doc

    # ================================================================== delivery
    def deliver(self, db: Database, *, activity: dict, subject: dict, topic: dict, profile: dict | None) -> dict:
        action = activity["action"]
        level = difficulty_for_score(profile_service.topic_estimate(profile, topic["id"]))
        misconceptions = (profile or {}).get("misconceptions", [])
        chunks = self.explainer.retrieve(db, subject["_id"], f"{topic['name']} {topic.get('description', '')}", top_k=5)
        sources = [c.citation() for c in chunks]
        practical = topic.get("has_practical", True)
        content: dict = {"action": action, "action_label": ACTION_BY_KEY[action]["label"], "level": level, "sources": sources}

        def questions(count: int, types: list[str], purpose: str) -> list[dict]:
            return self.assigner.generate(db, subject=subject, topics=[topic], difficulty=level, count=count, types=types,
                                          purpose=purpose, student_id=activity["student_id"], profile=profile, chunks=chunks)

        if action == "conceptual_explanation":
            content["explanation"] = self.explainer.explain(subject=subject, topic=topic, level=level, chunks=chunks,
                                                            misconceptions=misconceptions)
            qs = questions(3, ["mcq", "conceptual"], "short understanding check after an explanation")
        elif action == "guided_practice":
            g = self.llm.complete_json(agent=self.name, system=P.GUIDED_SYSTEM, schema=GuidedPracticeOut, temperature=0.4,
                                       user=P.GUIDED_USER.format(subject=subject["name"], topic=topic["name"], level=level,
                                                                 context=format_context(chunks)))
            content["guided"] = g.model_dump()
            qs = questions(3, ["problem_solving"] + (["coding"] if practical else ["scenario"]),
                           "practice problems with hints following a worked example")
        elif action == "mcq_quiz":
            qs = questions(5, ["mcq"], "focused multiple-choice quiz")
        elif action == "practical_coding":
            qs = questions(2, ["coding", "problem_solving"] if practical else ["problem_solving", "scenario"],
                           "hands-on practical exercise")
        elif action == "assignment":
            qs = questions(4, ["mcq", "conceptual", "scenario"] + (["coding"] if practical else ["problem_solving"]),
                           "mixed topic assignment")
        elif action == "revision_session":
            r = self.llm.complete_json(agent=self.name, system=P.REVISION_SYSTEM, schema=RevisionOut, temperature=0.3,
                                       user=P.REVISION_USER.format(subject=subject["name"], topic=topic["name"],
                                                                   misconceptions="; ".join(misconceptions[:6]) or "none recorded",
                                                                   context=format_context(chunks)))
            content["revision"] = r.model_dump()
            qs = questions(4, ["mcq", "conceptual"], "retrieval-practice check after revision")
        else:
            raise ValidationFailed(f"Unknown activity type {action}")

        if not qs:
            raise ValidationFailed("No new questions could be generated for this activity; please retry.")
        content["questions"] = [qsvc.public_question(q) for q in qs]
        return {"content": content, "question_ids": [q["_id"] for q in qs]}
