"""RL service: persistent policy, recommendation, reward updates and analytics.

Workflow
 1. build the student's learning state (context vector) from their profile + history.
    The profile combines MEASURED evidence from every assessment method with clearly
    separated low-weight PRIORS (self-report, academic records) for cold start.
 2. generate the available actions for the topic
 3. policy selects an action (+ small temporary bonus for the student's stated preferences
    during cold start) -> rl_interactions (status=recommended) + learning_activities
 4. optional baseline check if no measured pre-score exists (never compulsory)
 5. Curriculum agent delivers the activity, student completes its check
 6. Assessment agent evaluates -> post_score, completion
 7. reward computed (reward.py). ONLY valid outcomes (measured baseline + attempted items)
    update the policy; others are recorded with reward_valid=False. Idempotent per interaction.
 8. later assessments on the same topic act as delayed reassessments -> retention
    component added via policy.correct (reward delta), never invented.

Policy migration: stored LinUCB matrices are mapped by feature *name* when the context
feature set changes (new features start from the identity prior, i.e. as if all past
observations had value 0 for them). Historic interactions are re-vectorised by name.
"""
from __future__ import annotations

import logging
import random
from datetime import timedelta

import numpy as np
from bson import ObjectId
from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.database import collections as C
from app.reinforcement_learning.actions import ACTION_BY_KEY, ACTION_KEYS, available_actions
from app.reinforcement_learning.policies import BanditPolicy, EpsilonGreedyPolicy, LinUCBPolicy
from app.reinforcement_learning.reward import RewardConfig, compute_reward
from app.reinforcement_learning.state import DIM, FEATURE_NAMES, LEGACY_FEATURE_NAMES_V1, build_state, vector_from_features
from app.utils.common import as_utc, utcnow

log = logging.getLogger("app.rl")

_rng = random.Random()
PREFERENCE_BONUS = 0.1  # cold-start prior for stated activity preferences
PREFERENCE_MIN_OUTCOMES = 2  # bonus stops once the student has this many valid outcomes for the activity


def set_rng_seed(seed: int | None) -> None:
    """Tests seed the RNG so tie-breaking/exploration is repeatable."""
    global _rng
    _rng = random.Random(seed)


def reward_config() -> RewardConfig:
    s = get_settings()
    return RewardConfig(
        w_gain=s.reward_w_gain, w_completion=s.reward_w_completion, w_retention=s.reward_w_retention,
        failure_threshold=s.rl_failure_threshold, repeat_penalty=s.rl_repeat_penalty, max_penalty=s.rl_max_penalty,
    )


def policy_key() -> str:
    return f"global:{get_settings().rl_strategy}"


# ======================================================================== persistence + migration
def migrate_linucb_state(state: dict, old_names: list[str], new_names: list[str]) -> dict:
    """Map each arm's A (d x d) and b (d) from old feature order/set to new, by feature name."""
    idx_old = {n: i for i, n in enumerate(old_names)}
    common = [(i_new, idx_old[n]) for i_new, n in enumerate(new_names) if n in idx_old]
    arms = {}
    for a, arm in (state or {}).get("arms", {}).items():
        A_old, b_old = np.asarray(arm["A"], float), np.asarray(arm["b"], float)
        if A_old.shape != (len(old_names), len(old_names)):
            continue  # unknown layout: drop this arm rather than corrupt it (starts from prior)
        A_new, b_new = np.identity(len(new_names)), np.zeros(len(new_names))
        for i_new, i_old in common:
            b_new[i_new] = b_old[i_old]
            for j_new, j_old in common:
                A_new[i_new, j_new] = A_old[i_old, j_old]
        arms[a] = {"A": A_new.tolist(), "b": b_new.tolist(), "n": int(arm.get("n", 0))}
    return {"arms": arms}


def _build_policy(doc: dict | None) -> BanditPolicy:
    s = get_settings()
    state = (doc or {}).get("state")
    if s.rl_strategy == "epsilon_greedy":
        return EpsilonGreedyPolicy(ACTION_KEYS, epsilon=s.rl_epsilon, state=state)
    migrated_from = None
    if state and state.get("arms"):
        stored_names = (doc or {}).get("feature_names") or LEGACY_FEATURE_NAMES_V1
        if stored_names != FEATURE_NAMES:
            state = migrate_linucb_state(state, stored_names, FEATURE_NAMES)
            migrated_from = stored_names
            log.info("Migrated LinUCB policy from %d to %d context features", len(stored_names), DIM)
    policy = LinUCBPolicy(DIM, ACTION_KEYS, alpha=s.rl_alpha, state=state)
    policy.migrated_from = migrated_from  # type: ignore[attr-defined]
    return policy


def load_policy(db: Database) -> tuple[BanditPolicy, int]:
    doc = db[C.RL_POLICY].find_one({"policy_key": policy_key()})
    return _build_policy(doc), int((doc or {}).get("version", 0))


def _save_policy(db: Database, policy: BanditPolicy, version: int) -> bool:
    now = utcnow()
    payload = {
        "state": policy.to_state(), "strategy": policy.strategy, "feature_names": FEATURE_NAMES,
        "updated_at": now, "version": version + 1, "total_updates": sum(policy.counts().values()),
    }
    update: dict = {"$set": payload}
    migrated = getattr(policy, "migrated_from", None)
    if migrated:
        update["$push"] = {"migrations": {"at": now, "from_features": migrated, "to_features": FEATURE_NAMES,
                                          "method": "name-mapped; new features start at identity prior"}}
    if version == 0:
        res = db[C.RL_POLICY].update_one({"policy_key": policy_key(), "version": {"$in": [0, None]}},
                                         {**update, "$setOnInsert": {"created_at": now}}, upsert=False)
        if res.matched_count:
            return True
        if db[C.RL_POLICY].find_one({"policy_key": policy_key()}):
            return False
        try:
            db[C.RL_POLICY].insert_one({"policy_key": policy_key(), "created_at": now, **payload})
        except DuplicateKeyError:
            return False
        return True
    res = db[C.RL_POLICY].update_one({"policy_key": policy_key(), "version": version}, update)
    return res.matched_count == 1


def _mutate_policy(db: Database, fn) -> None:
    """Load -> apply fn(policy) -> save, retrying on concurrent modification."""
    for _ in range(5):
        policy, version = load_policy(db)
        fn(policy)
        if _save_policy(db, policy, version):
            return
    raise ConflictError("RL policy was modified concurrently; please retry")


def interaction_vector(it: dict) -> list[float]:
    """Context vector of a stored interaction in the CURRENT feature layout."""
    if it.get("context_features"):
        return vector_from_features(it["context_features"])
    return list(it["context_vector"])


# ======================================================================== recommendation
def _recent_completed(db: Database, student_id: ObjectId, limit: int = 30) -> list[dict]:
    return list(
        db[C.RL_INTERACTIONS].find({"student_id": student_id, "status": "completed"}).sort("completed_at", DESCENDING).limit(limit)
    )


def choose_topic(db: Database, profile: dict | None, subject: dict, student_id: ObjectId) -> dict:
    topics = subject.get("topics", [])
    if not topics:
        raise ValidationFailed("This subject has no topics configured")
    roadmap = db[C.LEARNING_ROADMAPS].find_one({"student_id": student_id, "subject_id": subject["_id"], "is_current": True})
    if roadmap:
        for week in roadmap.get("weeks", []):
            for item in week.get("items", []):
                if item.get("status") in ("pending", "in_progress"):
                    t = next((t for t in topics if t["id"] == item.get("topic_id")), None)
                    if t:
                        return t
    estimates = (profile or {}).get("topic_estimates") or {}
    known = [t for t in topics if (estimates.get(t["id"]) or {}).get("estimate") is not None]
    if known:  # weakest topic by measured score, else by low-weight prior
        return min(known, key=lambda t: estimates[t["id"]]["estimate"])
    scores = (profile or {}).get("topic_scores") or {}
    measured = [t for t in topics if (scores.get(t["id"]) or {}).get("score") is not None]
    if measured:
        return min(measured, key=lambda t: scores[t["id"]]["score"])
    return topics[0]


def preference_bonus(db: Database, student_id: ObjectId, profile: dict | None, actions: list[str]) -> dict[str, float]:
    prefs = set(((profile or {}).get("self_report") or {}).get("preferred_activities") or [])
    if not prefs:
        return {}
    bonus = {}
    for a in actions:
        if a in prefs:
            n = db[C.RL_INTERACTIONS].count_documents({"student_id": student_id, "action": a, "status": "completed",
                                                       "reward_valid": {"$ne": False}})
            if n < PREFERENCE_MIN_OUTCOMES:
                bonus[a] = PREFERENCE_BONUS
    return bonus


def recommend(db: Database, student_id: ObjectId, subject: dict, topic_id: str | None = None) -> dict:
    profile = db[C.STUDENT_PROFILES].find_one({"student_id": student_id, "subject_id": subject["_id"]})
    if topic_id:
        topic = next((t for t in subject.get("topics", []) if t["id"] == topic_id), None)
        if not topic:
            raise NotFoundError("Topic not found in this subject")
    else:
        topic = choose_topic(db, profile, subject, student_id)

    pending = db[C.RL_INTERACTIONS].find_one(
        {"student_id": student_id, "subject_id": subject["_id"], "topic_id": topic["id"], "status": "recommended"}
    )
    if pending:
        return pending

    history = _recent_completed(db, student_id)
    state = build_state(profile, topic["id"], history, get_settings().rl_failure_threshold)
    actions = available_actions(topic)
    bonus = preference_bonus(db, student_id, profile, actions)
    policy, _ = load_policy(db)
    sel = policy.select(state.vector, actions, state.band, _rng, prior_bonus=bonus)
    total_feedback = sum(policy.counts().get(a, 0) for a in actions)

    now = utcnow()
    interaction_id = ObjectId()
    activity_id = ObjectId()
    explanation = _explain(state, sel, topic, total_feedback, bonus)
    interaction = {
        "_id": interaction_id,
        "student_id": student_id,
        "subject_id": subject["_id"],
        "topic_id": topic["id"],
        "topic_name": topic["name"],
        "action": sel.action,
        "activity_id": activity_id,
        "strategy": policy.strategy,
        "policy_key": policy_key(),
        "feature_names": FEATURE_NAMES,
        "context_features": state.features,
        "context_vector": state.vector,
        "band": state.band,
        "mastery_status": state.status,
        "mastery_estimate": state.estimate,
        "candidate_scores": sel.scores,
        "explored": sel.explored,
        "preference_bonus": bonus,
        "policy_feedback_count": total_feedback,
        "explanation": explanation,
        "pre_score": state.topic_score,  # MEASURED only; priors are never used as a baseline
        "pre_score_source": "profile" if state.topic_score is not None else None,
        "baseline_status": "available" if state.topic_score is not None else "missing",
        "post_score": None,
        "completion": None,
        "retention_score": None,
        "reward": None,
        "reward_components": None,
        "status": "recommended",
        "created_at": now,
    }
    db[C.RL_INTERACTIONS].insert_one(interaction)
    db[C.LEARNING_ACTIVITIES].insert_one(
        {
            "_id": activity_id, "interaction_id": interaction_id, "student_id": student_id, "subject_id": subject["_id"],
            "topic_id": topic["id"], "topic_name": topic["name"], "action": sel.action,
            "title": f"{ACTION_BY_KEY[sel.action]['label']}: {topic['name']}", "status": "pending",
            "content": None, "question_ids": [], "result": None, "source": "rl_recommendation",
            "baseline_status": interaction["baseline_status"], "created_at": now,
        }
    )
    return interaction


def _explain(state, sel, topic: dict, total_feedback: int, bonus: dict[str, float]) -> dict:
    f = state.features
    facts = []
    if state.status == "measured":
        facts.append(f"Measured mastery of '{topic['name']}' is {state.topic_score:.0f}% ({state.band} band).")
    elif state.status == "estimated":
        facts.append(f"No measured evidence for '{topic['name']}' yet; your self-report/academic records suggest about "
                     f"{state.estimate:.0f}% (a low-weight estimate, not verified mastery).")
    else:
        facts.append(f"No evidence yet for '{topic['name']}' - mastery is unknown.")
    if state.topic_score is None:
        facts.append("An optional 2-question baseline check lets this activity's learning gain be measured.")
    if f["overconfidence"] > 0.15:
        facts.append("Recent answers show confidence higher than accuracy (possible misconceptions).")
    if f["recent_failure_rate"] > 0:
        facts.append(f"{f['recent_failure_rate'] * 100:.0f}% of recent activities on this topic produced low reward.")
    if sel.action in bonus:
        facts.append("Your stated preference for this activity type was used as a small cold-start prior.")
    learned = total_feedback > 0
    return {
        "summary": sel.reason,
        "facts": facts,
        "policy_has_feedback": learned,
        "feedback_events": total_feedback,
        "mastery_status": state.status,
        "disclaimer": None if learned else "The policy has not received any outcome feedback yet; this recommendation is exploratory, not learned.",
    }


# ======================================================================== outcomes
def set_baseline(db: Database, interaction_id: ObjectId, pre_score: float, source: str) -> dict:
    """Attach a measured baseline to a pending interaction (only if it has none)."""
    res = db[C.RL_INTERACTIONS].find_one_and_update(
        {"_id": interaction_id, "status": "recommended", "pre_score": None},
        {"$set": {"pre_score": pre_score, "pre_score_source": source, "baseline_status": "measured",
                  "baseline_measured_at": utcnow()}},
        return_document=True,
    )
    if not res:
        raise ConflictError("A baseline already exists for this activity (or it is already completed)")
    db[C.LEARNING_ACTIVITIES].update_one({"_id": res["activity_id"]}, {"$set": {"baseline_status": "measured"}})
    return res


def _consecutive_failures(db: Database, interaction: dict) -> int:
    prev = db[C.RL_INTERACTIONS].find(
        {"student_id": interaction["student_id"], "topic_id": interaction["topic_id"], "status": "completed",
         "reward_valid": {"$ne": False}, "_id": {"$ne": interaction["_id"]}}
    ).sort("completed_at", DESCENDING).limit(5)
    n = 0
    threshold = get_settings().rl_failure_threshold
    for p in prev:
        r = p.get("raw_reward") if p.get("raw_reward") is not None else p.get("reward")
        if r is None:
            continue
        if p["action"] == interaction["action"] and r < threshold:
            n += 1
        else:
            break
    return n


def complete_interaction(db: Database, interaction_id: ObjectId, post_score: float, completion: float,
                         attempted: int | None = None) -> dict:
    """Apply an observed outcome. Valid outcomes update the policy exactly once (idempotent per interaction)."""
    claimed = db[C.RL_INTERACTIONS].find_one_and_update(
        {"_id": interaction_id, "status": "recommended"}, {"$set": {"status": "processing_feedback"}}
    )
    if not claimed:
        existing = db[C.RL_INTERACTIONS].find_one({"_id": interaction_id})
        if not existing:
            raise NotFoundError("Interaction not found")
        raise ConflictError("Feedback for this interaction has already been recorded")
    try:
        breakdown = compute_reward(
            pre_score=claimed.get("pre_score"), post_score=post_score, completion=completion,
            retention_score=None, consecutive_prior_failures=_consecutive_failures(db, claimed),
            attempted=attempted, config=reward_config(),
        )
        policy_updated = False
        if breakdown.valid:
            x, action, band = interaction_vector(claimed), claimed["action"], claimed.get("band", "unknown")
            _mutate_policy(db, lambda p: p.update(action, x, breakdown.reward, band))
            policy_updated = True
        components = dict(breakdown.components)
        components["learning_gain"] = breakdown.signed_learning_gain  # keep sign for analytics
        update = {
            "status": "completed", "post_score": post_score, "completion": completion, "reward": breakdown.reward,
            "raw_reward": breakdown.raw_reward, "reward_components": components, "reward_breakdown": breakdown.to_dict(),
            "reward_valid": breakdown.valid, "invalid_reason": breakdown.invalid_reason,
            "policy_updated": policy_updated, "completed_at": utcnow(),
        }
        db[C.RL_INTERACTIONS].update_one({"_id": interaction_id}, {"$set": update})
        return {**claimed, **update}
    except Exception:
        db[C.RL_INTERACTIONS].update_one({"_id": interaction_id}, {"$set": {"status": "recommended"}})
        raise


def apply_retention(db: Database, student_id: ObjectId, topic_id: str, score: float, exclude_interaction: ObjectId | None = None) -> int:
    """Use a delayed reassessment of `topic_id` as the retention signal for earlier VALID interactions."""
    s = get_settings()
    cutoff = utcnow() - timedelta(days=s.retention_min_days)
    query = {"student_id": student_id, "topic_id": topic_id, "status": "completed", "retention_score": None,
             "reward_valid": {"$ne": False}, "completed_at": {"$lte": cutoff}}
    if exclude_interaction:
        query["_id"] = {"$ne": exclude_interaction}
    updated = 0
    for it in db[C.RL_INTERACTIONS].find(query):
        new = compute_reward(
            pre_score=it.get("pre_score"), post_score=it.get("post_score"), completion=it.get("completion"),
            retention_score=score, consecutive_prior_failures=0, config=reward_config(),
        )
        if not new.valid or it.get("reward") is None:
            continue
        new_reward = max(0.0, min(1.0, new.raw_reward - (it.get("reward_breakdown") or {}).get("penalty", 0.0)))
        delta = new_reward - float(it.get("reward") or 0.0)
        x, action, band = interaction_vector(it), it["action"], it.get("band", "unknown")
        _mutate_policy(db, lambda p: p.correct(action, x, delta, band))
        comps = dict(it.get("reward_components") or {})
        comps["retention"] = new.components["retention"]
        db[C.RL_INTERACTIONS].update_one(
            {"_id": it["_id"]},
            {"$set": {"retention_score": score, "retention_measured_at": utcnow(), "reward": round(new_reward, 4),
                      "reward_components": comps, "reward_breakdown.retention_update": new.to_dict()}},
        )
        updated += 1
    return updated


# ======================================================================== analytics
def policy_stats(db: Database, student_id: ObjectId | None = None, match_extra: dict | None = None) -> dict:
    """Policy + outcome statistics. `match_extra` scopes outcome analytics (e.g. a teacher's students/subjects).
    The policy itself is global, so policy_updates/version always describe the shared policy."""
    policy, version = load_policy(db)
    counts = policy.counts()
    base: dict = {**(match_extra or {})}
    if student_id:
        base["student_id"] = student_id
    match = {**base, "status": "completed", "reward_valid": {"$ne": False}, "reward": {"$ne": None}}
    agg = list(db[C.RL_INTERACTIONS].aggregate([
        {"$match": match},
        {"$group": {"_id": {"action": "$action", "band": "$band"}, "n": {"$sum": 1}, "avg_reward": {"$avg": "$reward"},
                    "avg_post": {"$avg": "$post_score"}, "avg_completion": {"$avg": "$completion"},
                    "avg_gain": {"$avg": "$reward_components.learning_gain"}}},
    ]))
    per_action: dict[str, dict] = {k: {"action": k, "label": ACTION_BY_KEY[k]["label"], "code": ACTION_BY_KEY[k]["code"],
                                       "policy_updates": counts.get(k, 0), "observed": 0, "avg_reward": None,
                                       "avg_post_score": None, "avg_completion": None, "avg_learning_gain": None,
                                       "by_band": {}} for k in ACTION_KEYS}
    for row in agg:
        a, band = row["_id"]["action"], row["_id"].get("band") or "unknown"
        if a not in per_action:
            continue
        pa = per_action[a]
        pa["by_band"][band] = {"n": row["n"], "avg_reward": round(row["avg_reward"] or 0, 4)}
        tot = pa["observed"] + row["n"]
        for key, src in (("avg_reward", "avg_reward"), ("avg_post_score", "avg_post"), ("avg_completion", "avg_completion"),
                         ("avg_learning_gain", "avg_gain")):
            if row.get(src) is not None:
                prev = pa[key] or 0.0
                pa[key] = round((prev * pa["observed"] + row[src] * row["n"]) / tot, 4)
        pa["observed"] = tot
    total = sum(counts.values())
    pending = db[C.RL_INTERACTIONS].count_documents({**base, "status": "recommended"})
    invalid = list(db[C.RL_INTERACTIONS].aggregate([
        {"$match": {**base, "status": "completed", "reward_valid": False}},
        {"$group": {"_id": "$invalid_reason", "n": {"$sum": 1}}}]))
    ret = list(db[C.RL_INTERACTIONS].aggregate([
        {"$match": {**base, "status": "completed", "retention_score": {"$ne": None}}},
        {"$group": {"_id": None, "n": {"$sum": 1}, "avg": {"$avg": "$reward_components.retention"}}}]))
    scoped_valid = sum(a["observed"] for a in per_action.values())
    pdoc = db[C.RL_POLICY].find_one({"policy_key": policy_key()}, {"migrations": 1}) or {}
    return {
        "strategy": policy.strategy,
        "policy_version": version,
        "total_feedback_events": total,
        "has_learned": total > 0,
        "learning_status": "No outcome feedback received yet - recommendations are purely exploratory."
        if total == 0 else f"Policy updated from {total} observed learning outcomes.",
        "valid_outcomes": scoped_valid,
        "outcomes_not_used": {r["_id"] or "unknown": r["n"] for r in invalid},
        "retention": {"measured": ret[0]["n"] if ret else 0,
                      "avg_retention": round(ret[0]["avg"], 4) if ret and ret[0]["avg"] is not None else None},
        "pending_recommendations": pending,
        "feature_names": FEATURE_NAMES,
        "migrations": len(pdoc.get("migrations") or []),
        "actions": list(per_action.values()),
        "scope": "student" if student_id else ("scoped" if match_extra else "global"),
    }


def history(db: Database, student_id: ObjectId, limit: int = 50) -> list[dict]:
    rows = list(db[C.RL_INTERACTIONS].find({"student_id": student_id}, {"context_vector": 0}).sort("created_at", DESCENDING).limit(limit))
    for r in rows:
        r["action_label"] = ACTION_BY_KEY.get(r["action"], {}).get("label", r["action"])
        r["created_at"] = as_utc(r.get("created_at"))
    return rows
