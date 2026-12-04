"""Contextual bandit policies.

Both policies expose the same interface so the service is strategy-agnostic, and a
future Q-Learning / DQN policy can be dropped in by implementing `BanditPolicy`.

LinUCB (disjoint, Li et al. 2010): per action a, keep A_a = I + sum x x^T and
b_a = sum r x. theta_a = A_a^-1 b_a.  score_a(x) = theta_a.x + alpha*sqrt(x^T A_a^-1 x).

Contextual epsilon-greedy: running mean reward per (mastery band, action); explores
with probability epsilon, otherwise exploits (untried arms first).
"""
from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass
class Selection:
    action: str
    scores: dict[str, dict]  # action -> {"expected": .., "ucb"/"bonus": .., "n": ..}
    explored: bool  # True if the chosen action was not the greedy (highest expected reward) one
    reason: str


class BanditPolicy(ABC):
    strategy: str

    @abstractmethod
    def select(self, x: list[float], actions: list[str], band: str, rng: random.Random,
               prior_bonus: dict[str, float] | None = None) -> Selection:
        """prior_bonus: small, temporary selection bonus per action (e.g. a student's stated
        activity preference during cold start). It never alters learned parameters."""

    @abstractmethod
    def update(self, action: str, x: list[float], reward: float, band: str) -> None: ...

    @abstractmethod
    def correct(self, action: str, x: list[float], delta: float, band: str) -> None:
        """Adjust a previously-applied reward by `delta` (used when delayed retention arrives)."""

    @abstractmethod
    def to_state(self) -> dict: ...

    @abstractmethod
    def counts(self) -> dict[str, int]: ...


def _argmax_random(values: dict[str, float], rng: random.Random) -> str:
    best = max(values.values())
    ties = [k for k, v in values.items() if abs(v - best) < 1e-12]
    return rng.choice(sorted(ties))


class LinUCBPolicy(BanditPolicy):
    strategy = "linucb"

    def __init__(self, dim: int, actions: list[str], alpha: float = 1.0, state: dict | None = None) -> None:
        self.dim = dim
        self.alpha = alpha
        self.A: dict[str, np.ndarray] = {}
        self.b: dict[str, np.ndarray] = {}
        self.n: dict[str, int] = {}
        arms = (state or {}).get("arms", {})
        for a in actions:
            self._ensure(a)
            if a in arms and len(arms[a]["b"]) == dim:
                self.A[a] = np.asarray(arms[a]["A"], dtype=np.float64)
                self.b[a] = np.asarray(arms[a]["b"], dtype=np.float64)
                self.n[a] = int(arms[a].get("n", 0))

    def _ensure(self, a: str) -> None:
        if a not in self.A:
            self.A[a] = np.identity(self.dim)
            self.b[a] = np.zeros(self.dim)
            self.n[a] = 0

    def estimate(self, action: str, x: list[float]) -> tuple[float, float]:
        self._ensure(action)
        xv = np.asarray(x, dtype=np.float64)
        A_inv = np.linalg.inv(self.A[action])
        theta = A_inv @ self.b[action]
        mean = float(theta @ xv)
        bonus = float(self.alpha * np.sqrt(max(0.0, xv @ A_inv @ xv)))
        return mean, bonus

    def select(self, x, actions, band, rng, prior_bonus=None) -> Selection:
        prior_bonus = prior_bonus or {}
        scores, ucb, means = {}, {}, {}
        for a in actions:
            mean, bonus = self.estimate(a, x)
            pb = prior_bonus.get(a, 0.0)
            means[a], ucb[a] = mean, mean + bonus + pb
            scores[a] = {"expected": round(mean, 4), "bonus": round(bonus, 4), "prior_bonus": round(pb, 4),
                         "ucb": round(ucb[a], 4), "n": self.n[a]}
        chosen = _argmax_random(ucb, rng)
        greedy = _argmax_random(means, random.Random(0))
        explored = means[chosen] < means[greedy] - 1e-9
        total = sum(self.n[a] for a in actions)
        if total == 0:
            reason = "No feedback has been recorded yet, so every activity has equal uncertainty; the choice is exploratory."
        elif explored:
            reason = f"Exploring: this activity has fewer observations (n={self.n[chosen]}), so its upper confidence bound is highest."
        else:
            reason = f"Exploiting: this activity has the highest estimated reward ({means[chosen]:.2f}) for learners in a similar state."
        return Selection(action=chosen, scores=scores, explored=explored, reason=reason)

    def update(self, action, x, reward, band) -> None:
        self._ensure(action)
        xv = np.asarray(x, dtype=np.float64)
        self.A[action] += np.outer(xv, xv)
        self.b[action] += reward * xv
        self.n[action] += 1

    def correct(self, action, x, delta, band) -> None:
        self._ensure(action)
        self.b[action] += delta * np.asarray(x, dtype=np.float64)

    def to_state(self) -> dict:
        return {"arms": {a: {"A": self.A[a].tolist(), "b": self.b[a].tolist(), "n": self.n[a]} for a in self.A}}

    def counts(self) -> dict[str, int]:
        return dict(self.n)


class EpsilonGreedyPolicy(BanditPolicy):
    strategy = "epsilon_greedy"

    def __init__(self, actions: list[str], epsilon: float = 0.15, state: dict | None = None) -> None:
        self.epsilon = epsilon
        # stats[band][action] = {"n": int, "sum": float}
        self.stats: dict[str, dict[str, dict]] = (state or {}).get("stats", {}) or {}
        self.actions = actions

    def _cell(self, band: str, a: str) -> dict:
        return self.stats.setdefault(band, {}).setdefault(a, {"n": 0, "sum": 0.0})

    def select(self, x, actions, band, rng, prior_bonus=None) -> Selection:
        prior_bonus = prior_bonus or {}
        means, scores = {}, {}
        for a in actions:
            c = self._cell(band, a)
            m = c["sum"] / c["n"] if c["n"] else 0.0
            means[a] = m
            scores[a] = {"expected": round(m, 4), "prior_bonus": round(prior_bonus.get(a, 0.0), 4), "n": c["n"]}
        untried = [a for a in actions if self._cell(band, a)["n"] == 0]
        greedy = _argmax_random(means, random.Random(0))
        if rng.random() < self.epsilon:
            chosen = rng.choice(actions)
            reason = f"Exploring at random (epsilon={self.epsilon})."
        elif untried:
            preferred = [a for a in untried if prior_bonus.get(a, 0) > 0]
            chosen = rng.choice(sorted(preferred or untried))
            reason = "This activity has not been tried for learners at this mastery level yet."
        else:
            chosen = _argmax_random({a: means[a] + prior_bonus.get(a, 0.0) for a in actions}, rng)
            reason = f"Exploiting: highest observed mean reward ({means[chosen]:.2f}) at this mastery level."
        return Selection(action=chosen, scores=scores, explored=chosen != greedy, reason=reason)

    def update(self, action, x, reward, band) -> None:
        c = self._cell(band, action)
        c["n"] += 1
        c["sum"] += reward

    def correct(self, action, x, delta, band) -> None:
        self._cell(band, action)["sum"] += delta

    def to_state(self) -> dict:
        return {"stats": self.stats}

    def counts(self) -> dict[str, int]:
        out = {a: 0 for a in self.actions}
        for band in self.stats.values():
            for a, c in band.items():
                out[a] = out.get(a, 0) + c["n"]
        return out
