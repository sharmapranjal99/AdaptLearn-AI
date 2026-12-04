"""LangGraph orchestration of the six agents.

Graphs
------
assessment_graph   evaluate -> record_and_profile -> analyze_profile -> [plan_curriculum] -> END
learning_loop      evaluate -> adapt(reward + RL update + profile) -> [adjust_curriculum] -> recommend_next -> END
delivery_graph     deliver -> validate -> (retry deliver once | END)
assignment_graph   retrieve -> generate -> validate -> (retry generate once | END)
explanation_graph  retrieve -> explain -> END

State is a TypedDict passed between nodes. Fatal errors (e.g. evaluation impossible
because Groq is down) propagate so nothing half-finished is persisted; non-fatal
errors (e.g. the narrative analysis failing) are collected in state["errors"] and
the workflow continues with deterministic results.
"""
from __future__ import annotations

import logging
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.adaptation_agent import FeedbackAdaptationAgent
from app.agents.assignment_agent import AssignmentGenerationAgent
from app.agents.curriculum_agent import CurriculumPlanningAgent
from app.agents.evaluation_agent import AssessmentEvaluationAgent
from app.agents.explanation_agent import ExplanationAgent
from app.agents.profiling_agent import StudentProfilingAgent
from app.core.errors import AppError, LLMUnavailableError
from app.database import collections as C
from app.reinforcement_learning import service as rl
from app.services.llm_service import get_llm

log = logging.getLogger("app.orchestrator")


class WorkflowState(TypedDict, total=False):
    db: Any
    student_id: Any
    subject: dict
    topic: dict
    kind: str
    event_id: Any
    event_type: str
    questions: list
    answers: dict
    previous_scores: dict
    result: Any
    summary: dict
    profile: dict
    analysis: dict
    roadmap: dict
    plan_if_missing: bool
    interaction: dict
    activity: dict
    replan: bool
    replan_reason: str
    next_recommendation: dict
    delivery: dict
    attempts: int
    # assignment / explanation
    topics: list
    difficulty: str
    count: int
    types: list
    purpose: str
    chunks: list
    generated: list
    level: str
    focus: str
    explanation: dict
    conversation: dict
    abandoned: bool
    topic_results: dict
    conversation_summary: dict
    trace: list
    errors: list


def _trace(state: WorkflowState, node: str, **info) -> list:
    return (state.get("trace") or []) + [{"node": node, **info}]


def _err(state: WorkflowState, node: str, exc: Exception) -> list:
    msg = exc.message if isinstance(exc, AppError) else str(exc)
    log.warning("Non-fatal error in %s: %s", node, msg)
    return (state.get("errors") or []) + [{"node": node, "message": msg}]


# =========================================================== shared nodes
def node_evaluate(state: WorkflowState) -> dict:
    agent = AssessmentEvaluationAgent(get_llm())
    result = agent.evaluate(state["questions"], state["answers"])  # fatal on failure
    summary = agent.summarize(state.get("kind", "assessment"), result, state.get("previous_scores") or {})
    return {"result": result, "summary": summary,
            "trace": _trace(state, "evaluation_agent", score=result.overall_score, items=result.total)}


# =========================================================== assessment graph
def node_record_and_profile(state: WorkflowState) -> dict:
    db, sid, subject, result = state["db"], state["student_id"], state["subject"], state["result"]
    AssessmentEvaluationAgent.record_answers(db, sid, subject["_id"], state["event_id"], state["event_type"], result)
    profile, retained = FeedbackAdaptationAgent().update_profile_and_retention(db, sid, subject, result.topic_scores)
    return {"profile": profile, "trace": _trace(state, "adaptation_agent", profile_updated=True, retention_updates=retained)}


def node_analyze_profile(state: WorkflowState) -> dict:
    try:
        analysis = StudentProfilingAgent(get_llm()).analyze(state["db"], state["student_id"], state["subject"], state["profile"])
        return {"analysis": analysis, "trace": _trace(state, "profiling_agent", analysed=True)}
    except LLMUnavailableError as exc:
        return {"errors": _err(state, "profiling_agent", exc), "trace": _trace(state, "profiling_agent", analysed=False)}


def route_after_profile(state: WorkflowState) -> str:
    if not state.get("plan_if_missing"):
        return "end"
    existing = state["db"][C.LEARNING_ROADMAPS].find_one(
        {"student_id": state["student_id"], "subject_id": state["subject"]["_id"], "is_current": True})
    return "end" if existing else "plan"


def node_plan_curriculum(state: WorkflowState) -> dict:
    try:
        rm = CurriculumPlanningAgent(get_llm()).plan(state["db"], student_id=state["student_id"], subject=state["subject"],
                                                    profile=state["profile"], mode="initial")
        return {"roadmap": rm, "trace": _trace(state, "curriculum_agent", roadmap_version=rm["version"])}
    except AppError as exc:
        return {"errors": _err(state, "curriculum_agent", exc)}


def build_assessment_graph():
    g = StateGraph(WorkflowState)
    g.add_node("evaluate", node_evaluate)
    g.add_node("record_and_profile", node_record_and_profile)
    g.add_node("analyze_profile", node_analyze_profile)
    g.add_node("plan_curriculum", node_plan_curriculum)
    g.add_edge(START, "evaluate")
    g.add_edge("evaluate", "record_and_profile")
    g.add_edge("record_and_profile", "analyze_profile")
    g.add_conditional_edges("analyze_profile", route_after_profile, {"plan": "plan_curriculum", "end": END})
    g.add_edge("plan_curriculum", END)
    return g.compile()


# =========================================================== learning loop (RL)
def node_adapt(state: WorkflowState) -> dict:
    db, sid, subject, result = state["db"], state["student_id"], state["subject"], state["result"]
    interaction, activity = state["interaction"], state["activity"]
    agent = FeedbackAdaptationAgent()
    AssessmentEvaluationAgent.record_answers(db, sid, subject["_id"], activity["_id"], "activity", result)
    topic_score = result.topic_scores.get(interaction["topic_id"], {}).get("score", result.overall_score)
    updated = agent.apply_rl_outcome(db, interaction, topic_score, result.completion, attempted=result.attempted)
    profile, retained = agent.update_profile_and_retention(db, sid, subject, result.topic_scores, exclude_interaction=interaction["_id"])
    item = agent.mark_roadmap_progress(db, sid, subject["_id"], interaction["topic_id"], interaction["action"])
    replan, reason = agent.needs_replan(db, sid, subject["_id"], profile, interaction["topic_id"])
    agent.notify_outcome(db, sid, updated)
    return {"interaction": updated, "profile": profile, "replan": replan, "replan_reason": reason,
            "trace": _trace(state, "adaptation_agent", reward=updated["reward"], reward_valid=updated.get("reward_valid"),
                            policy_updated=updated.get("policy_updated"), retention_updates=retained,
                            roadmap_item_completed=item, replan=replan)}


def route_after_adapt(state: WorkflowState) -> str:
    return "adjust" if state.get("replan") else "next"


def node_adjust_curriculum(state: WorkflowState) -> dict:
    try:
        rm = CurriculumPlanningAgent(get_llm()).plan(state["db"], student_id=state["student_id"], subject=state["subject"],
                                                    profile=state["profile"], mode=f"adjustment: {state.get('replan_reason')}")
        return {"roadmap": rm, "trace": _trace(state, "curriculum_agent", adjusted=True, version=rm["version"])}
    except AppError as exc:
        return {"errors": _err(state, "curriculum_agent", exc)}


def node_recommend_next(state: WorkflowState) -> dict:
    try:
        nxt = rl.recommend(state["db"], state["student_id"], state["subject"])
        return {"next_recommendation": nxt, "trace": _trace(state, "rl_policy", next_action=nxt["action"])}
    except AppError as exc:
        return {"errors": _err(state, "rl_policy", exc)}


def build_learning_loop_graph():
    g = StateGraph(WorkflowState)
    g.add_node("evaluate", node_evaluate)
    g.add_node("adapt", node_adapt)
    g.add_node("adjust_curriculum", node_adjust_curriculum)
    g.add_node("recommend_next", node_recommend_next)
    g.add_edge(START, "evaluate")
    g.add_edge("evaluate", "adapt")
    g.add_conditional_edges("adapt", route_after_adapt, {"adjust": "adjust_curriculum", "next": "recommend_next"})
    g.add_edge("adjust_curriculum", "recommend_next")
    g.add_edge("recommend_next", END)
    return g.compile()


# =========================================================== activity delivery
def node_deliver(state: WorkflowState) -> dict:
    attempts = state.get("attempts", 0) + 1
    try:
        d = CurriculumPlanningAgent(get_llm()).deliver(state["db"], activity=state["activity"], subject=state["subject"],
                                                      topic=state["topic"], profile=state.get("profile"))
        return {"delivery": d, "attempts": attempts, "trace": _trace(state, "curriculum_agent", delivered=state["activity"]["action"])}
    except LLMUnavailableError:
        raise
    except AppError as exc:
        return {"delivery": None, "attempts": attempts, "errors": _err(state, "curriculum_agent", exc)}


def route_after_deliver(state: WorkflowState) -> str:
    if state.get("delivery"):
        return "done"
    return "retry" if state.get("attempts", 0) < 2 else "done"


def build_delivery_graph():
    g = StateGraph(WorkflowState)
    g.add_node("deliver", node_deliver)
    g.add_edge(START, "deliver")
    g.add_conditional_edges("deliver", route_after_deliver, {"retry": "deliver", "done": END})
    return g.compile()


# =========================================================== assignment generation
def node_retrieve_for_assignment(state: WorkflowState) -> dict:
    chunks = AssignmentGenerationAgent(get_llm()).retrieve_context(state["db"], state["subject"], state["topics"])
    return {"chunks": chunks, "trace": _trace(state, "retriever", chunks=len(chunks))}


def node_generate_questions(state: WorkflowState) -> dict:
    have = state.get("generated") or []
    need = state["count"] - len(have)
    qs = AssignmentGenerationAgent(get_llm()).generate(
        state["db"], subject=state["subject"], topics=state["topics"], difficulty=state["difficulty"], count=need,
        types=state["types"], purpose=state["purpose"], student_id=state.get("student_id"), profile=state.get("profile"),
        chunks=state["chunks"],
    )
    return {"generated": have + qs, "attempts": state.get("attempts", 0) + 1,
            "trace": _trace(state, "assignment_agent", generated=len(qs))}


def route_after_generate(state: WorkflowState) -> str:
    if len(state.get("generated") or []) >= state["count"] or state.get("attempts", 0) >= 2:
        return "done"
    return "retry"


def build_assignment_graph():
    g = StateGraph(WorkflowState)
    g.add_node("retrieve", node_retrieve_for_assignment)
    g.add_node("generate", node_generate_questions)
    g.add_edge(START, "retrieve")
    g.add_edge("retrieve", "generate")
    g.add_conditional_edges("generate", route_after_generate, {"retry": "generate", "done": END})
    return g.compile()


# =========================================================== explanation
def node_retrieve_for_explanation(state: WorkflowState) -> dict:
    t = state["topic"]
    q = f"{t['name']} {t.get('description', '')} {state.get('focus') or ''}"
    chunks = ExplanationAgent(get_llm()).retrieve(state["db"], state["subject"]["_id"], q, top_k=5)
    return {"chunks": chunks, "trace": _trace(state, "retriever", chunks=len(chunks))}


def node_explain(state: WorkflowState) -> dict:
    exp = ExplanationAgent(get_llm()).explain(
        subject=state["subject"], topic=state["topic"], level=state["level"], chunks=state["chunks"],
        focus=state.get("focus") or "", misconceptions=(state.get("profile") or {}).get("misconceptions", []),
    )
    return {"explanation": exp, "trace": _trace(state, "explanation_agent", grounded=exp["grounded"])}


def build_explanation_graph():
    g = StateGraph(WorkflowState)
    g.add_node("retrieve", node_retrieve_for_explanation)
    g.add_node("explain", node_explain)
    g.add_edge(START, "retrieve")
    g.add_edge("retrieve", "explain")
    g.add_edge("explain", END)
    return g.compile()


# =========================================================== conversational assessment finish
def node_conv_profile(state: WorkflowState) -> dict:
    """Evidence was recorded turn-by-turn; consolidate it into the profile and retention signals."""
    from app.services.conversational_service import evaluated_turns

    db, sid, subject, session = state["db"], state["student_id"], state["subject"], state["conversation"]
    turns = evaluated_turns(session)
    by_topic: dict[str, list] = {}
    for t in turns:
        by_topic.setdefault(t["topic_id"], []).append(t)
    topic_results = {}
    for tid, items in by_topic.items():
        a = sum(i["awarded_points"] for i in items)
        m = sum(i["max_points"] or 0 for i in items)
        dims: dict[str, list] = {}
        for i in items:
            dims.setdefault(i["dimension"], []).append(i["ratio"])
        topic_results[tid] = {"name": items[0]["topic_name"], "score": round(100 * a / m, 1) if m else 0.0, "answers": len(items),
                              "dimensions": {d: round(100 * sum(v) / len(v), 1) for d, v in dims.items()}}
    profile, retained = FeedbackAdaptationAgent().update_profile_and_retention(db, sid, subject, topic_results)
    return {"profile": profile, "topic_results": topic_results,
            "trace": _trace(state, "adaptation_agent", graded_answers=len(turns), retention_updates=retained)}


def node_conv_summarize(state: WorkflowState) -> dict:
    from app.agents.conversational_agent import ConversationalAssessmentAgent
    from app.services.conversational_service import evaluated_turns

    turns = evaluated_turns(state["conversation"])
    results = state.get("topic_results") or {}
    if not turns:
        return {"conversation_summary": {"summary": "The conversation ended before any answers were graded, so no knowledge "
                                                    "evidence was recorded. Your mastery stays Unknown.",
                                         "strengths": [], "knowledge_gaps": [], "misconceptions": [], "weak_prerequisites": [],
                                         "recommended_next_steps": [], "generated_by": "rules"},
                "trace": _trace(state, "conversational_agent", summarized=False)}
    try:
        s = ConversationalAssessmentAgent(get_llm()).summarize(
            state["subject"], turns, {v["name"]: v["score"] for v in results.values()})
        return {"conversation_summary": {**s.model_dump(), "generated_by": "llm"},
                "trace": _trace(state, "conversational_agent", summarized=True)}
    except LLMUnavailableError as exc:
        strong = [v["name"] for v in results.values() if v["score"] >= 70]
        weak = [v["name"] for v in results.values() if v["score"] < 50]
        return {"conversation_summary": {
            "summary": "AI-written summary unavailable; this summary is computed from your graded answers.",
            "strengths": strong, "knowledge_gaps": weak,
            "misconceptions": list(dict.fromkeys(t["misconception"] for t in turns if t.get("misconception"))),
            "weak_prerequisites": [], "recommended_next_steps": [f"Review {w}" for w in weak], "generated_by": "rules"},
            "errors": _err(state, "conversational_agent", exc)}


def build_conversation_finish_graph():
    g = StateGraph(WorkflowState)
    g.add_node("profile", node_conv_profile)
    g.add_node("summarize", node_conv_summarize)
    g.add_edge(START, "profile")
    g.add_edge("profile", "summarize")
    g.add_edge("summarize", END)
    return g.compile()


_graphs: dict[str, Any] = {}


def graph(name: str):
    if name not in _graphs:
        builders = {"assessment": build_assessment_graph, "learning_loop": build_learning_loop_graph,
                    "delivery": build_delivery_graph, "assignment": build_assignment_graph,
                    "explanation": build_explanation_graph, "conversation_finish": build_conversation_finish_graph}
        _graphs[name] = builders[name]()
    return _graphs[name]


def run(name: str, state: WorkflowState) -> WorkflowState:
    state.setdefault("errors", [])
    state.setdefault("trace", [])
    return graph(name).invoke(state)
