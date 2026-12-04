"""Reinforcement-learning tests: reward function, action selection, policy updates,
persistence and a repeatable SIMULATED learning demonstration.

All learner outcomes in this file are SIMULATED test data, not real student results.
"""
from __future__ import annotations

import random
from datetime import timedelta

import pytest
from bson import ObjectId

from app.core.errors import ConflictError
from app.database import collections as C
from app.reinforcement_learning import service as rl
from app.reinforcement_learning.actions import ACTION_KEYS, available_actions
from app.reinforcement_learning.policies import EpsilonGreedyPolicy, LinUCBPolicy
from app.reinforcement_learning.reward import RewardConfig, compute_reward, normalized_gain
from app.reinforcement_learning.state import DIM, build_state
from app.utils.common import utcnow


# ------------------------------------------------------------------ reward function
def test_normalized_gain():
    assert normalized_gain(40, 70) == pytest.approx(0.5)
    assert normalized_gain(100, 100) == 1.0
    assert normalized_gain(50, 40) == pytest.approx(-0.2)
    assert normalized_gain(None, 50) is None


def test_reward_uses_all_components_with_configured_weights():
    b = compute_reward(pre_score=40, post_score=70, completion=1.0, retention_score=70)
    # 0.6*0.5 + 0.2*1.0 + 0.2*1.0
    assert b.reward == pytest.approx(0.7)
    assert b.weights_used == {"learning_gain": 0.6, "completion": 0.2, "retention": 0.2}


def test_reward_renormalises_when_retention_missing():
    b = compute_reward(pre_score=40, post_score=70, completion=1.0)
    # weights 0.6/0.8 and 0.2/0.8 -> 0.75*0.5 + 0.25*1.0
    assert b.reward == pytest.approx(0.625)
    assert b.components["retention"] is None
    assert "retention" not in b.weights_used
    assert any("retention unavailable" in n for n in b.notes)


def test_no_baseline_is_not_treated_as_learning():
    """Completion alone must not be read as learning: without a measured pre-score the outcome is invalid."""
    b = compute_reward(pre_score=None, post_score=90, completion=1.0)
    assert b.valid is False and b.invalid_reason == "no_baseline"
    assert b.reward is None and b.weights_used == {}


def test_nothing_attempted_is_not_an_outcome():
    b = compute_reward(pre_score=40, post_score=0, completion=0.0, attempted=0)
    assert b.valid is False and b.invalid_reason == "no_attempt" and b.reward is None


def test_negative_gain_clipped_and_reward_bounded():
    b = compute_reward(pre_score=80, post_score=20, completion=0.0)
    assert b.signed_learning_gain < 0
    assert 0.0 <= b.reward <= 1.0
    assert b.reward == 0.0


def test_penalty_only_with_observed_repeated_failures():
    no_hist = compute_reward(pre_score=50, post_score=50, completion=0.2, consecutive_prior_failures=0)
    assert no_hist.penalty == 0.0
    repeated = compute_reward(pre_score=50, post_score=50, completion=1.0, consecutive_prior_failures=2,
                              config=RewardConfig(failure_threshold=0.3, repeat_penalty=0.1))
    assert repeated.raw_reward == pytest.approx(0.25)
    assert repeated.penalty == pytest.approx(0.2)
    assert repeated.reward == pytest.approx(0.05)
    success = compute_reward(pre_score=50, post_score=100, completion=1.0, consecutive_prior_failures=3)
    assert success.penalty == 0.0  # no penalty when this attempt succeeds


# ------------------------------------------------------------------ state + actions
def test_state_vector_marks_unknowns():
    s = build_state(None, "t1", [], 0.3)
    assert len(s.vector) == DIM
    assert s.features["topic_mastery_unknown"] == 1.0
    assert s.band == "unknown"
    s2 = build_state({"topic_scores": {"t1": {"score": 30}}}, "t1", [], 0.3)
    assert s2.features["band_low"] == 1.0 and s2.features["topic_mastery"] == pytest.approx(0.3)


def test_available_actions_excludes_coding_for_theory_topics():
    assert "practical_coding" not in available_actions({"has_practical": False})
    assert available_actions({"has_practical": True}) == ACTION_KEYS


# ------------------------------------------------------------------ policies
def test_linucb_update_changes_estimates():
    p = LinUCBPolicy(DIM, ACTION_KEYS, alpha=1.0)
    x = [1.0] + [0.5] * (DIM - 1)
    before, _ = p.estimate("mcq_quiz", x)
    p.update("mcq_quiz", x, 1.0, "low")
    after, bonus = p.estimate("mcq_quiz", x)
    assert before == 0.0 and after > 0.0
    assert p.counts()["mcq_quiz"] == 1
    # uncertainty bonus shrinks for the observed arm
    _, untouched_bonus = p.estimate("guided_practice", x)
    assert bonus < untouched_bonus


def test_linucb_state_roundtrip():
    p = LinUCBPolicy(DIM, ACTION_KEYS)
    x = [1.0] * DIM
    p.update("assignment", x, 0.8, "medium")
    q = LinUCBPolicy(DIM, ACTION_KEYS, state=p.to_state())
    assert q.estimate("assignment", x) == pytest.approx(p.estimate("assignment", x))


def test_selection_with_no_feedback_is_flagged_exploratory():
    p = LinUCBPolicy(DIM, ACTION_KEYS)
    sel = p.select([1.0] * DIM, ACTION_KEYS, "unknown", random.Random(0))
    assert sel.action in ACTION_KEYS
    assert "No feedback" in sel.reason


def _simulated_reward(action: str, band: str, rng: random.Random) -> float:
    """SIMULATED learner environment (test data only): guided practice helps low-mastery
    learners most, MCQ quizzes help high-mastery learners most."""
    best = {"low": "guided_practice", "high": "mcq_quiz"}[band]
    base = 0.85 if action == best else 0.25
    return max(0.0, min(1.0, base + rng.uniform(-0.1, 0.1)))


@pytest.mark.parametrize("policy_factory", [
    lambda: LinUCBPolicy(DIM, ACTION_KEYS, alpha=0.5),
    lambda: EpsilonGreedyPolicy(ACTION_KEYS, epsilon=0.1),
], ids=["linucb", "epsilon_greedy"])
def test_policy_learns_from_simulated_feedback(policy_factory):
    """Repeatable demonstration: after simulated feedback the policy prefers the activity
    that actually produced better (simulated) learning outcomes for each learner state."""
    rng = random.Random(42)
    p = policy_factory()
    contexts = {
        "low": build_state({"topic_scores": {"t": {"score": 25}}, "dimensions": {"practical_skills": 20}}, "t", [], 0.3),
        "high": build_state({"topic_scores": {"t": {"score": 85}}, "dimensions": {"practical_skills": 80}}, "t", [], 0.3),
    }
    for _ in range(300):
        band = rng.choice(["low", "high"])
        st = contexts[band]
        sel = p.select(st.vector, ACTION_KEYS, st.band, rng)
        p.update(sel.action, st.vector, _simulated_reward(sel.action, band, rng), st.band)

    eval_rng = random.Random(7)
    for band, best in (("low", "guided_practice"), ("high", "mcq_quiz")):
        picks = [p.select(contexts[band].vector, ACTION_KEYS, band, eval_rng).action for _ in range(50)]
        assert picks.count(best) / len(picks) >= 0.8, (band, picks)


# ------------------------------------------------------------------ persistent service
@pytest.fixture
def subject(db):
    s = {"_id": ObjectId(), "name": "ML", "code": "ML", "topics": [
        {"id": "lr", "name": "Linear Regression", "has_practical": True},
        {"id": "dt", "name": "Decision Trees", "has_practical": True}], "teacher_ids": [], "created_at": utcnow()}
    db[C.SUBJECTS].insert_one(s)
    return s


def test_recommend_persists_interaction_and_activity(db, subject):
    sid = ObjectId()
    it = rl.recommend(db, sid, subject, "lr")
    assert it["status"] == "recommended" and it["action"] in ACTION_KEYS
    assert it["explanation"]["policy_has_feedback"] is False
    assert it["explanation"]["disclaimer"]
    assert db[C.LEARNING_ACTIVITIES].find_one({"_id": it["activity_id"]})["status"] == "pending"
    # a pending recommendation for the same topic is reused, not duplicated
    assert rl.recommend(db, sid, subject, "lr")["_id"] == it["_id"]


def test_feedback_updates_persistent_policy(db, subject):
    sid = ObjectId()
    stats0 = rl.policy_stats(db)
    assert stats0["has_learned"] is False and stats0["total_feedback_events"] == 0

    db[C.STUDENT_PROFILES].insert_one({"student_id": sid, "subject_id": subject["_id"], "updated_at": utcnow(),
                                       "topic_scores": {"lr": {"name": "LR", "score": 40.0}}})
    it = rl.recommend(db, sid, subject, "lr")
    assert it["pre_score"] == 40.0
    done = rl.complete_interaction(db, it["_id"], post_score=70.0, completion=1.0)
    assert done["reward"] == pytest.approx(0.625)  # retention not yet available -> renormalised

    stats1 = rl.policy_stats(db)
    assert stats1["has_learned"] is True and stats1["total_feedback_events"] == 1
    arm = next(a for a in stats1["actions"] if a["action"] == it["action"])
    assert arm["policy_updates"] == 1 and arm["avg_reward"] == pytest.approx(0.625)
    doc = db[C.RL_POLICY].find_one({"policy_key": rl.policy_key()})
    assert doc["version"] == 1 and doc["total_updates"] == 1

    with pytest.raises(ConflictError):
        rl.complete_interaction(db, it["_id"], post_score=90.0, completion=1.0)


def test_delayed_retention_corrects_reward(db, subject):
    sid = ObjectId()
    db[C.STUDENT_PROFILES].insert_one({"student_id": sid, "subject_id": subject["_id"], "updated_at": utcnow(),
                                       "topic_scores": {"lr": {"name": "LR", "score": 40.0}}})
    it = rl.recommend(db, sid, subject, "lr")
    rl.complete_interaction(db, it["_id"], post_score=70.0, completion=1.0)
    # too soon: no retention update
    assert rl.apply_retention(db, sid, "lr", 35.0) == 0
    db[C.RL_INTERACTIONS].update_one({"_id": it["_id"]}, {"$set": {"completed_at": utcnow() - timedelta(days=5)}})
    policy_before, _ = rl.load_policy(db)
    est_before, _ = policy_before.estimate(it["action"], it["context_vector"])
    assert rl.apply_retention(db, sid, "lr", 35.0) == 1  # retention = 35/70 = 0.5
    updated = db[C.RL_INTERACTIONS].find_one({"_id": it["_id"]})
    assert updated["reward"] == pytest.approx(0.6 * 0.5 + 0.2 * 1.0 + 0.2 * 0.5)
    policy_after, _ = rl.load_policy(db)
    est_after, _ = policy_after.estimate(it["action"], it["context_vector"])
    assert est_after < est_before  # lower true reward -> lower estimate
    assert policy_after.counts()[it["action"]] == 1  # correction is not a new observation
