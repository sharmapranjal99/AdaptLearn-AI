"""The action space: learning activities the bandit can recommend."""
from __future__ import annotations

ACTIONS: list[dict] = [
    {"key": "conceptual_explanation", "code": "A", "label": "Conceptual Explanation",
     "description": "A RAG-grounded explanation of the topic followed by a short understanding check."},
    {"key": "guided_practice", "code": "B", "label": "Guided Practice",
     "description": "A worked example with step-by-step guidance, then practice problems with hints."},
    {"key": "mcq_quiz", "code": "C", "label": "MCQ Quiz",
     "description": "A focused multiple-choice quiz with instant feedback."},
    {"key": "practical_coding", "code": "D", "label": "Practical Coding Exercise",
     "description": "Hands-on implementation tasks evaluated against a rubric."},
    {"key": "assignment", "code": "E", "label": "Assignment",
     "description": "A mixed assignment (MCQ, descriptive and practical) on the topic."},
    {"key": "revision_session", "code": "F", "label": "Revision Session",
     "description": "A concise recap of key points and common mistakes, then a retrieval-practice check."},
]

ACTION_KEYS: list[str] = [a["key"] for a in ACTIONS]
ACTION_BY_KEY: dict[str, dict] = {a["key"]: a for a in ACTIONS}


def available_actions(topic: dict | None) -> list[str]:
    """Filter the action set for the topic (e.g. no coding exercise for theory-only topics)."""
    keys = list(ACTION_KEYS)
    if topic is not None and not topic.get("has_practical", True):
        keys.remove("practical_coding")
    return keys
