"""Builds the bandit context vector from a student's current learning state.

All features are normalised to [0, 1]. Measured, estimated (self-report / academic-record
prior) and unknown mastery stay distinguishable through two flags, so the policy can learn
that each behaves differently:

    measured   -> topic_mastery = measured score, unknown=0, estimated=0, evidence_strength>0
    estimated  -> topic_mastery = prior estimate,  unknown=0, estimated=1, evidence_strength=0
    unknown    -> topic_mastery = 0.5 (neutral),   unknown=1, estimated=0, evidence_strength=0

Feature-set changes are handled by name-based policy migration (see service.migrate_linucb_state),
so stored policies and historic interactions remain usable.
"""
from __future__ import annotations

from dataclasses import dataclass

FEATURE_NAMES = [
    "bias",
    "topic_mastery",
    "topic_mastery_unknown",
    "topic_mastery_estimated",  # added v2: mastery comes from a low-weight prior, not measurement
    "evidence_strength",  # added v2: how much measured evidence backs the mastery value
    "conceptual_understanding",
    "practical_skills",
    "confidence",
    "overconfidence",
    "recent_improvement",
    "band_low",
    "band_medium",
    "band_high",
    "recent_failure_rate",
    "topic_experience",  # v2: distinct evidence events on the topic across ALL assessment methods
]
DIM = len(FEATURE_NAMES)
LEGACY_FEATURE_NAMES_V1 = [n for n in FEATURE_NAMES if n not in ("topic_mastery_estimated", "evidence_strength")]


@dataclass
class LearningState:
    features: dict[str, float]
    vector: list[float]
    topic_score: float | None  # MEASURED score only (used as RL pre-score / baseline)
    estimate: float | None  # measured or prior-based estimate (planning only)
    status: str  # measured | estimated | unknown
    band: str  # band of the measured score ("unknown" when not measured)


def _norm100(v):
    return None if v is None else max(0.0, min(1.0, float(v) / 100.0))


def _band(score: float | None) -> str:
    if score is None:
        return "unknown"
    return "low" if score < 40 else "medium" if score < 70 else "high"


def vector_from_features(features: dict[str, float]) -> list[float]:
    """Rebuild a vector in the CURRENT feature order; features absent from older records are 0
    (consistent with the zero-padding used when migrating stored policies)."""
    return [float(features.get(n, 1.0 if n == "bias" else 0.0)) for n in FEATURE_NAMES]


def build_state(profile: dict | None, topic_id: str, recent_interactions: list[dict], failure_threshold: float) -> LearningState:
    """
    profile: student_profiles document (may be None before any evidence exists)
    recent_interactions: this student's completed rl_interactions, newest first
    """
    profile = profile or {}
    dims = profile.get("dimensions") or {}
    measured_topic = (profile.get("topic_scores") or {}).get(topic_id) or {}
    est = (profile.get("topic_estimates") or {}).get(topic_id) or {}
    topic_score = measured_topic.get("score")
    status = est.get("status") or ("measured" if topic_score is not None else "unknown")
    estimate = est.get("estimate", topic_score)
    if status == "estimated" and estimate is None:
        status = "unknown"

    mastery = _norm100(topic_score) if topic_score is not None else _norm100(estimate) if status == "estimated" else None
    effective_band = _band(topic_score if topic_score is not None else (estimate if status == "estimated" else None))

    conf = profile.get("confidence") or {}
    conf_avg = conf.get("average")
    if conf_avg is None:  # fall back to self-reported confidence (it is about confidence, not knowledge)
        conf_avg = (profile.get("self_report") or {}).get("confidence")
    conf_norm = None if conf_avg is None else (float(conf_avg) - 1.0) / 4.0
    gap = conf.get("calibration_gap")  # mean confidence - accuracy, in [-1, 1]

    valid = [i for i in recent_interactions if i.get("reward_valid") is not False]
    gains = [(i.get("reward_components") or {}).get("learning_gain") for i in valid[:5]]
    gains = [g for g in gains if g is not None]
    recent_improvement = (sum(gains) / len(gains)) if gains else None

    topic_hist = [i for i in valid if i.get("topic_id") == topic_id]
    last5 = topic_hist[:5]
    failure_rate = (sum(1 for i in last5 if (i.get("reward") or 0) < failure_threshold) / len(last5)) if last5 else 0.0

    evidence_n = measured_topic.get("evidence_count") or 0
    events = measured_topic.get("event_count")
    if events is None:  # profiles computed before v2
        events = len(topic_hist)

    cu, ps = _norm100(dims.get("conceptual_understanding")), _norm100(dims.get("practical_skills"))
    feats = {
        "bias": 1.0,
        "topic_mastery": 0.5 if mastery is None else mastery,
        "topic_mastery_unknown": 1.0 if status == "unknown" else 0.0,
        "topic_mastery_estimated": 1.0 if status == "estimated" else 0.0,
        "evidence_strength": min(1.0, evidence_n / 10.0),
        "conceptual_understanding": 0.5 if cu is None else cu,
        "practical_skills": 0.5 if ps is None else ps,
        "confidence": 0.5 if conf_norm is None else max(0.0, min(1.0, conf_norm)),
        "overconfidence": 0.0 if gap is None else max(0.0, min(1.0, float(gap))),
        "recent_improvement": 0.5 if recent_improvement is None else max(0.0, min(1.0, (recent_improvement + 1) / 2)),
        "band_low": 1.0 if effective_band == "low" else 0.0,
        "band_medium": 1.0 if effective_band == "medium" else 0.0,
        "band_high": 1.0 if effective_band == "high" else 0.0,
        "recent_failure_rate": failure_rate,
        "topic_experience": min(1.0, events / 8.0),
    }
    return LearningState(features=feats, vector=vector_from_features(feats), topic_score=topic_score,
                         estimate=estimate, status=status, band=_band(topic_score))
