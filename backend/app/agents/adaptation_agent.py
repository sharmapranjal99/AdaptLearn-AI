"""Agent 6 - Feedback & Adaptation Agent.

Closes the learning loop: computes learning improvement, sends the reward signal to
the RL module, updates the learner profile, propagates delayed-retention signals,
updates roadmap progress and decides whether the curriculum must be adjusted.
"""
from __future__ import annotations

from datetime import timedelta

from bson import ObjectId
from pymongo import DESCENDING
from pymongo.database import Database

from app.core.config import get_settings
from app.database import collections as C
from app.reinforcement_learning import service as rl
from app.services import profile_service
from app.services.notifications import notify
from app.utils.common import as_utc, utcnow

REPLAN_MASTERY_SHIFT = 15.0
REPLAN_MIN_INTERVAL = timedelta(hours=24)


class FeedbackAdaptationAgent:
    name = "adaptation_agent"

    def apply_rl_outcome(self, db: Database, interaction: dict, topic_post_score: float, completion: float,
                         attempted: int | None = None) -> dict:
        return rl.complete_interaction(db, interaction["_id"], topic_post_score, completion, attempted=attempted)

    def update_profile_and_retention(self, db: Database, student_id: ObjectId, subject: dict, topic_scores: dict[str, dict],
                                     exclude_interaction: ObjectId | None = None) -> tuple[dict, int]:
        profile = profile_service.recompute_profile(db, student_id, subject)
        retained = 0
        for tid, ts in topic_scores.items():
            retained += rl.apply_retention(db, student_id, tid, ts["score"], exclude_interaction=exclude_interaction)
        return profile, retained

    @staticmethod
    def mark_roadmap_progress(db: Database, student_id: ObjectId, subject_id: ObjectId, topic_id: str, activity_type: str | None) -> str | None:
        rm = db[C.LEARNING_ROADMAPS].find_one({"student_id": student_id, "subject_id": subject_id, "is_current": True})
        if not rm:
            return None
        target = None
        for prefer_type in (True, False):
            for w in rm["weeks"]:
                for it in w["items"]:
                    if it["topic_id"] == topic_id and it["status"] in ("pending", "in_progress") and (
                        not prefer_type or it["activity_type"] == activity_type
                    ):
                        target = it
                        break
                if target:
                    break
            if target:
                break
        if not target:
            return None
        target["status"] = "completed"
        target["completed_at"] = utcnow()
        db[C.LEARNING_ROADMAPS].update_one({"_id": rm["_id"]}, {"$set": {"weeks": rm["weeks"], "updated_at": utcnow()}})
        return target["item_id"]

    @staticmethod
    def needs_replan(db: Database, student_id: ObjectId, subject_id: ObjectId, profile: dict, topic_id: str | None) -> tuple[bool, str]:
        rm = db[C.LEARNING_ROADMAPS].find_one({"student_id": student_id, "subject_id": subject_id, "is_current": True})
        if not rm:
            return False, "no roadmap yet"
        last = as_utc(rm.get("created_at"))
        if last and utcnow() - last < REPLAN_MIN_INTERVAL:
            return False, "roadmap was generated within the last 24 hours"
        base = rm.get("generated_from_scores") or {}
        for tid, ts in (profile.get("topic_scores") or {}).items():
            old, new = base.get(tid), ts.get("score")
            if new is not None and (old is None or abs(new - old) >= REPLAN_MASTERY_SHIFT):
                return True, f"mastery of {ts['name']} changed from {old if old is not None else 'unknown'} to {new}"
        if topic_id:
            thr = get_settings().rl_failure_threshold
            recent = list(db[C.RL_INTERACTIONS].find({"student_id": student_id, "topic_id": topic_id, "status": "completed",
                                                      "reward_valid": {"$ne": False}})
                          .sort("completed_at", DESCENDING).limit(3))
            if len(recent) == 3 and all((r.get("reward") or 0) < thr for r in recent):
                return True, "three consecutive low-reward activities on this topic"
        return False, "progress is in line with the current roadmap"

    @staticmethod
    def notify_outcome(db: Database, student_id: ObjectId, interaction: dict) -> None:
        r = interaction.get("reward")
        gain = (interaction.get("reward_components") or {}).get("learning_gain")
        msg = f"Activity on {interaction['topic_name']} scored {interaction.get('post_score', 0):.0f}%."
        if gain is not None:
            msg += f" Learning gain {gain * 100:+.0f}%."
        if r is not None:
            msg += f" Recommendation reward {r:.2f}."
        elif interaction.get("invalid_reason") == "no_baseline":
            msg += " No baseline was measured, so learning gain could not be computed (recommendations were not updated)."
        notify(db, student_id, "Activity evaluated", msg, kind="success", link="/student/activities")
