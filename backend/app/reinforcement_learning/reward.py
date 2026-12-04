"""Transparent, configurable reward function. All values normalised to [0, 1].

    reward = w_gain * learning_gain + w_completion * completion + w_retention * retention
             - penalty

* learning_gain: normalised (Hake) gain from pre-score to post-score:
      (post - pre) / (100 - pre)  if post >= pre   (clipped to [0, 1] for the reward)
  The signed gain is kept in the breakdown for analytics.
* completion: graded completion of the activity (attempted items / total items).
* retention: delayed reassessment performance relative to the post-score,
      min(1, retention_score / post_score)
* Missing optional components (retention) are NOT invented - their weights are dropped
  and the remaining weights are renormalised to sum to 1.
* Validity: learning gain is REQUIRED. Without a measured baseline (pre-score) the
  outcome is recorded but marked invalid (`valid=False`, reward None) and must not be
  used to update the policy - completion alone is not evidence of learning. An activity
  with no attempted items is likewise not a learning outcome.
* penalty: applied only when there is observed evidence of repeated unsuccessful
  recommendations (same student, topic and action failing consecutively).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class RewardConfig:
    w_gain: float = 0.6
    w_completion: float = 0.2
    w_retention: float = 0.2
    failure_threshold: float = 0.3
    repeat_penalty: float = 0.1
    max_penalty: float = 0.3


@dataclass
class RewardBreakdown:
    reward: float | None
    raw_reward: float | None
    components: dict[str, float | None]
    weights_used: dict[str, float]
    penalty: float
    signed_learning_gain: float | None
    valid: bool = True
    invalid_reason: str | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def normalized_gain(pre: float | None, post: float | None) -> float | None:
    if pre is None or post is None:
        return None
    pre, post = max(0.0, min(100.0, pre)), max(0.0, min(100.0, post))
    if post >= pre:
        return 1.0 if pre >= 100 else (post - pre) / (100.0 - pre)
    return (post - pre) / pre if pre > 0 else 0.0  # negative: proportion of prior mastery lost


def compute_reward(
    *,
    pre_score: float | None,
    post_score: float | None,
    completion: float | None,
    retention_score: float | None = None,
    consecutive_prior_failures: int = 0,
    attempted: int | None = None,
    config: RewardConfig | None = None,
) -> RewardBreakdown:
    cfg = config or RewardConfig()
    notes: list[str] = []

    signed_gain = normalized_gain(pre_score, post_score)
    gain = None if signed_gain is None else max(0.0, min(1.0, signed_gain))
    comp = None if completion is None else max(0.0, min(1.0, completion))

    retention = None
    if retention_score is not None and post_score is not None:
        retention = 1.0 if post_score <= 0 else min(1.0, max(0.0, retention_score) / post_score)
    elif retention_score is None:
        notes.append("No delayed reassessment yet: retention unavailable, weight redistributed.")
    components = {"learning_gain": gain, "completion": comp, "retention": retention}

    if attempted is not None and attempted == 0:
        return RewardBreakdown(None, None, components, {}, 0.0, signed_gain, valid=False,
                               invalid_reason="no_attempt",
                               notes=notes + ["No items were attempted: not a learning outcome, policy not updated."])
    if gain is None:
        return RewardBreakdown(None, None, components, {}, 0.0, signed_gain, valid=False,
                               invalid_reason="no_baseline",
                               notes=notes + ["No measured baseline (pre-score) for this topic: learning gain cannot be "
                                              "measured, so the outcome is recorded but the policy is not updated. "
                                              "Completion alone is not treated as learning."])

    raw_weights = {"learning_gain": cfg.w_gain, "completion": cfg.w_completion, "retention": cfg.w_retention}
    available = {k: w for k, w in raw_weights.items() if components[k] is not None and w > 0}
    total_w = sum(available.values())
    weights = {k: w / total_w for k, w in available.items()}
    raw = sum(weights[k] * components[k] for k in weights)  # type: ignore[operator]

    penalty = 0.0
    if raw < cfg.failure_threshold and consecutive_prior_failures > 0:
        penalty = min(cfg.max_penalty, cfg.repeat_penalty * consecutive_prior_failures)
        notes.append(
            f"Penalty {penalty:.2f}: this activity has now failed {consecutive_prior_failures + 1} times in a row for this topic."
        )
    reward = max(0.0, min(1.0, raw - penalty))
    return RewardBreakdown(round(reward, 4), round(raw, 4), components, {k: round(v, 4) for k, v in weights.items()},
                           round(penalty, 4), signed_gain, True, None, notes)
