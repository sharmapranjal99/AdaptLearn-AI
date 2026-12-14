"""TEST DOUBLE - scripted stand-in for the Groq LLM, used ONLY by automated tests.

It returns schema-valid, deterministic outputs derived from the actual prompts the agents
send (topic ids, question counts, rubric max points), so the real agent code, LangGraph
workflows, validation and persistence are exercised end-to-end without network access.
Its outputs are not "AI" content and are never used by the running application.
"""
from __future__ import annotations

import json
import re

from app.core.errors import LLMUnavailableError
from app.schemas.llm_outputs import (
    AnswerOut, EvaluationBatch, EvaluationSummary, ExplanationOut, GuidedPracticeOut, ProfileAnalysis, QuestionSet,
    RevisionOut, RoadmapOut,
)

TOPIC_SPEC = re.compile(r"topic_id=([\w\-]+) \| .*? \| (\d+) question\(s\) \| difficulty=(\w+)")
ROADMAP_TOPIC = re.compile(r"^([\w\-]+) \| ", re.M)


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.counter = 0

    def complete_text(self, *, agent, system, user, temperature=0.3, max_tokens=2048):
        self.calls.append({"agent": agent})
        return "ok"

    def complete_json(self, *, agent, system, user, schema, temperature=0.3, max_tokens=4096):
        self.calls.append({"agent": agent, "schema": schema.__name__, "user": user})
        return schema.model_validate(getattr(self, f"_{schema.__name__}")(user))

    # ------------------------------------------------------------------ builders
    def _QuestionSet(self, user):
        types = [t.strip() for t in re.search(r"Allowed question types: (.*)", user).group(1).split(",")]
        qs = []
        for tid, n, diff in TOPIC_SPEC.findall(user):
            for i in range(int(n)):
                self.counter += 1
                t = types[(self.counter) % len(types)]
                q = {"topic_id": tid, "type": t, "difficulty": diff,
                     "prompt": f"[{t}] Question {self.counter} about {tid}: explain or choose the right statement #{self.counter}.",
                     "explanation": "Because of the definition.", "source_refs": [1]}
                if t == "mcq":
                    q.update(options=["Option A", "Option B", "Option C", "Option D"], correct_option=1)
                else:
                    q.update(model_answer="A correct answer mentions gradient descent and error.",
                             rubric=[{"criterion": "Key concept", "points": 3}, {"criterion": "Example", "points": 2}])
                qs.append(q)
        return {"questions": qs}

    def _EvaluationBatch(self, user):
        evals = []
        for line in user.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            item = json.loads(line)
            ans = item["student_answer"].lower()
            pts = item["max_points"] if "gradient" in ans else (item["max_points"] * 0.4 if len(ans) > 10 else 0)
            evals.append({"question_id": item["question_id"], "awarded_points": pts, "feedback": "Graded by test double.",
                          "criteria_met": [], "misconception": None if pts else "Confuses the core concept"})
        return {"evaluations": evals}

    def _EvaluationSummary(self, user):
        return {"overall_feedback": "Test summary.", "strengths": [], "improvement_areas": [], "repeated_mistakes": [], "next_steps": []}

    def _ProfileAnalysis(self, user):
        return {"summary": "Test analysis based on measured evidence.", "knowledge_gaps": [], "misconceptions": [],
                "learning_style_observations": [], "recommended_focus": [], "evidence_requests": []}

    def _RoadmapOut(self, user):
        weeks = int(re.search(r"Duration: exactly (\d+) weeks", user).group(1))
        topic_block = user.split("note):")[1].split("Learner profile summary")[0]
        tids = ROADMAP_TOPIC.findall(topic_block)
        out = []
        for w in range(weeks):
            tid = tids[w % len(tids)]
            out.append({"week": w + 1, "focus": f"Week {w + 1} focus", "objectives": ["Objective"],
                        "items": [{"topic_id": tid, "activity_type": "conceptual_explanation", "title": f"Study {tid}",
                                   "description": "d", "est_minutes": 60},
                                  {"topic_id": tid, "activity_type": "mcq_quiz", "title": f"Quiz {tid}", "description": "d",
                                   "est_minutes": 30}]})
        return {"title": "Test roadmap", "rationale": "Based on measured weaknesses.", "weeks": out}

    def _ExplanationOut(self, user):
        has_material = "(no course material retrieved)" not in user
        return {"title": "Explanation", "explanation": "This is a test explanation of the topic with enough length.",
                "key_points": ["k1"], "examples": ["e1"], "practical_illustration": "p",
                "sources_used": [1] if has_material else [], "material_coverage": "full" if has_material else "none",
                "coverage_note": ""}

    def _AnswerOut(self, user):
        return {"answer": "According to the notes, gradient descent updates parameters.", "sources_used": [1],
                "answered_from_material": True, "note": ""}

    def _GuidedPracticeOut(self, user):
        return {"title": "Guided", "worked_example": "Step by step example.", "steps": ["s1", "s2"], "tips": ["t"]}

    def _RevisionOut(self, user):
        return {"title": "Revision", "summary": "Summary.", "key_points": ["k"], "common_mistakes": ["m"]}


    # ------------------------------------------------------------------ conversational assessment
    @staticmethod
    def _conv_q(topic_id, dimension, difficulty, n, follow_up=False):
        return {"topic_id": topic_id, "dimension": dimension, "difficulty": difficulty,
                "question": f"Q{n}: In your own words, explain {topic_id} ({dimension}).", "intent": "probe",
                "model_answer": "Mentions gradient descent reducing error.",
                "rubric": [{"criterion": "Key idea", "points": 2}, {"criterion": "Example", "points": 2}],
                "is_follow_up": follow_up}

    def _ConvStartOut(self, user):
        tid = re.search(r"- topic_id: ([\w\-]+)", user).group(1)
        dim = re.search(r"- dimension: (\w+)", user).group(1)
        diff = re.search(r"- difficulty: (\w+)", user).group(1)
        self.counter += 1
        return {"message": "Hi! Let's chat about what you already know.", "question": self._conv_q(tid, dim, diff, self.counter)}

    def _ConvTurnOut(self, user):
        msg = user.split("Student's latest message:")[1].split("\n1. EVALUATE")[0].strip().lower()
        max_pts = float(re.search(r"max ([\d.]+) points", user).group(1))
        cur_tid = re.search(r"\[topic_id ([\w\-]+)\]", user).group(1)
        cur = re.search(r"dimension (\w+), difficulty (\w+)\):", user)
        is_answer = not (msg.endswith("?") and msg.startswith(("what", "can you", "could you")))
        ratio = 1.0 if "gradient" in msg else (0.0 if "not sure" in msg else 0.5)
        pts = max_pts * ratio if is_answer else 0.0
        self.counter += 1
        nq = None
        if not is_answer:
            rule_a = user.split('(a) If message_type is "help_request" or "unrelated":')[1].split("\n(b)")[0].split("\n(c)")[0]
            if "re-phrasing" in rule_a:
                nq = self._conv_q(cur_tid, cur.group(1), cur.group(2), self.counter, True)
            elif "Do NOT ask that question again" in rule_a:
                m = re.search(r"- topic_id: ([\w\-]+) .*?dimension: (\w+), difficulty: (\w+)", rule_a)
                nq = self._conv_q(m.group(1), m.group(2), m.group(3), self.counter)
        elif "(b) Else" in user and 0.2 <= ratio < 0.7:
            nq = self._conv_q(cur_tid, cur.group(1), cur.group(2), self.counter, True)
        else:
            m = re.search(r"\(c\) Otherwise: Then ask the NEXT question:\n- topic_id: ([\w\-]+) .*?dimension: (\w+), difficulty: (\w+)", user)
            if m:
                nq = self._conv_q(m.group(1), m.group(2), m.group(3), self.counter)
        return {"evaluation": {"message_type": "answer" if is_answer else "help_request", "awarded_points": pts, "feedback": "Test feedback.",
                               "criteria_met": [], "misconception": "Mixes up cost and gradient" if ratio == 0.5 else None,
                               "weak_prerequisite": "Derivatives" if ratio == 0.0 and is_answer else None},
                "message": "Thanks!" if nq else "Thanks, that's all - your summary is ready.", "next_question": nq}

    def _ConvSummaryOut(self, user):
        return {"summary": "Test conversation summary.", "strengths": [], "knowledge_gaps": [], "misconceptions": [],
                "weak_prerequisites": [], "recommended_next_steps": []}

    def _SubjectDescriptionOut(self, user):
        name = re.search(r"Subject name: (.*)", user)
        code = re.search(r"Course code: (.*)", user)
        focus = re.search(r"Selected focus areas: (.*)", user)
        sname = name.group(1).strip() if name else "the subject"
        scode = code.group(1).strip() if code else "COURSE"
        sfocus = focus.group(1).strip() if focus else "core concepts"
        return {
            "description": (
                f"{sname} ({scode}) introduces students to {sfocus.lower()} through structured lessons and practice."
            )
        }


class UnavailableLLM:
    """TEST DOUBLE simulating Groq being unreachable."""

    def complete_json(self, **_):
        raise LLMUnavailableError("The AI service is temporarily unreachable. Please try again shortly.")

    def complete_text(self, **_):
        raise LLMUnavailableError("The AI service is temporarily unreachable. Please try again shortly.")
