"""End-to-end API workflow tests: profiling, assessment, curriculum, assignments,
RAG explanation, and the full RL learning loop through the LangGraph orchestrator.

The LLM is the FakeLLM test double; all student answers are SIMULATED test data.
"""
from __future__ import annotations

from bson import ObjectId

from app.database import collections as C
from app.services import profile_service
from app.services.llm_service import set_llm
from app.utils.common import utcnow
from tests.fake_llm import UnavailableLLM
from tests.test_rag import PAGE1, make_pdf


def _answer(q, good=True):
    if q["type"] == "mcq":
        return {"question_id": q["id"], "answer": 1 if good else 0, "confidence": 4}
    return {"question_id": q["id"], "answer": "Uses gradient descent to reduce error" if good else "not sure really", "confidence": 3}


# ------------------------------------------------------------------ profile
def test_profile_unknown_without_evidence(client, setup_class):
    r = client.get(f"/api/students/profile?subject_id={setup_class['subject']['id']}", headers=setup_class["s"])
    assert r.status_code == 200
    p = r.json()
    assert p["dimensions"]["practical_skills"] is None
    assert p["dimensions"]["theoretical_knowledge"] is None
    assert p["overall_mastery"] is None
    assert any("diagnostic" in g for g in p["data_gaps"])


def test_profile_self_reported_fields(client, setup_class):
    subj = setup_class["subject"]
    tid = subj["topics"][0]["id"]
    r = client.put("/api/students/profile", headers=setup_class["s"], json={
        "subject_id": subj["id"], "learning_goals": ["Build ML projects"], "daily_study_minutes": 60,
        "self_assessment": {tid: 4, "not-a-topic": 5}, "prior_academic": {"grade_percent": 78, "notes": "Sem 3"}})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["learning_goals"] == ["Build ML projects"] and p["daily_study_minutes"] == 60
    assert p["self_assessment"] == {tid: 4}
    assert p["prior_academic"]["source"] == "self_reported"
    # self-assessment is compared, never used as measured knowledge
    assert p["self_vs_measured"][0]["measured"] is None


def test_profile_computation_from_answers(db):
    student, subject = ObjectId(), {"_id": ObjectId(), "name": "ML", "topics": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}]}
    ev = ObjectId()
    rows = [("a", "mcq", 1.0, 5), ("a", "mcq", 1.0, 4), ("a", "conceptual", 0.8, 4), ("b", "coding", 0.0, 5), ("b", "mcq", 0.0, 5)]
    db[C.STUDENT_ANSWERS].insert_many([{"student_id": student, "subject_id": subject["_id"], "event_id": ev, "topic_id": t,
                                        "question_type": qt, "score_ratio": r, "confidence": c, "created_at": utcnow()}
                                       for t, qt, r, c in rows])
    p = profile_service.recompute_profile(db, student, subject)
    assert p["topic_scores"]["a"]["score"] == round(100 * 2.8 / 3, 1)
    assert p["topic_scores"]["b"]["score"] == 0.0
    assert p["dimensions"]["practical_skills"] == 0.0
    assert p["dimensions"]["theoretical_knowledge"] == round(100 * 2 / 3, 1)
    assert "A" in p["strengths"] and "B" in p["weaknesses"]
    assert p["confidence"]["overconfident_errors"] == 2
    assert p["confidence"]["calibration_gap"] > 0


# ------------------------------------------------------------------ assessment -> profile -> roadmap
def test_diagnostic_assessment_full_workflow(client, setup_class, db):
    s, subj = setup_class["s"], setup_class["subject"]
    topic_ids = [t["id"] for t in subj["topics"][:2]]
    r = client.post("/api/assessments/generate", headers=s, json={"subject_id": subj["id"], "topic_ids": topic_ids,
                                                                  "questions_per_topic": 3})
    assert r.status_code == 201, r.text
    a = r.json()
    assert len(a["questions"]) == 6
    assert all("answer_key" not in q and "rubric" not in q for q in a["questions"])  # keys hidden

    answers = [_answer(q, good=(q["topic_id"] == topic_ids[0])) for q in a["questions"]]
    r = client.post("/api/assessments/submit", headers=s, json={"assessment_id": a["id"], "answers": answers})
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["status"] == "completed"
    assert rep["result"]["topic_scores"][topic_ids[0]]["score"] == 100.0
    assert rep["result"]["topic_scores"][topic_ids[1]]["score"] < 50
    assert rep["questions"][0]["answer_key"] is not None  # revealed after submission
    assert rep["roadmap_created"] is True
    assert [t["node"] for t in rep["workflow_trace"]][-4:] == ["evaluation_agent", "adaptation_agent", "profiling_agent", "curriculum_agent"]

    prof = client.get(f"/api/students/profile?subject_id={subj['id']}", headers=s).json()
    assert prof["topic_scores"][topic_ids[0]]["score"] == 100.0
    assert prof["analysis"]["summary"]
    assert client.post("/api/assessments/submit", headers=s, json={"assessment_id": a["id"], "answers": answers}).status_code == 409

    cur = client.get(f"/api/curriculum/current?subject_id={subj['id']}", headers=s).json()
    assert cur["roadmap"]["status"] == "pending_review"
    # teacher was notified and can approve
    t = setup_class["t"]
    dash = client.get("/api/teacher/dashboard", headers=t).json()
    assert dash["totals"]["pending_roadmaps"] == 1
    assert dash["topic_gaps"][0]["topic_id"] == topic_ids[1]
    r = client.put(f"/api/teacher/roadmap/{setup_class['student']['id']}/approve", headers=t,
                   json={"subject_id": subj["id"], "decision": "approve", "comment": "Looks good"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    fb = client.get("/api/feedback", headers=s).json()
    assert fb[0]["message"] == "Looks good"


def test_curriculum_generate_and_update(client, setup_class):
    s, subj = setup_class["s"], setup_class["subject"]
    r = client.post("/api/curriculum/generate", headers=s, json={"subject_id": subj["id"], "duration_weeks": 3})
    assert r.status_code == 201, r.text
    rm = r.json()
    assert rm["duration_weeks"] == 3 and rm["version"] == 1
    assert any("assumed" in a for a in rm["assumptions"])  # study time not provided -> explicit assumption
    item = rm["weeks"][0]["items"][0]
    r = client.put("/api/curriculum/update", headers=s, json={"roadmap_id": rm["id"],
                                                              "item_updates": [{"item_id": item["item_id"], "status": "completed"}]})
    assert r.status_code == 200
    assert r.json()["weeks"][0]["items"][0]["status"] == "completed"
    # students cannot restructure; teachers can
    assert client.put("/api/curriculum/update", headers=s, json={"roadmap_id": rm["id"], "weeks": []}).status_code == 403
    r = client.put("/api/curriculum/update", headers=setup_class["t"], json={"roadmap_id": rm["id"], "weeks": [
        {"focus": "Custom", "items": [{"topic_id": subj["topics"][1]["id"], "activity_type": "guided_practice", "title": "T",
                                      "est_minutes": 40}]}]})
    assert r.status_code == 200 and r.json()["weeks"][0]["focus"] == "Custom"


# ------------------------------------------------------------------ assignments
def test_teacher_assignment_review_and_student_submission(client, setup_class):
    t, s, subj = setup_class["t"], setup_class["s"], setup_class["subject"]
    r = client.post("/api/assignments/generate", headers=t, json={"subject_id": subj["id"], "topic_ids": [subj["topics"][0]["id"]],
                                                                  "difficulty": "intermediate", "question_count": 4,
                                                                  "question_types": ["mcq", "conceptual"]})
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["status"] == "draft" and a["questions"][0]["answer_key"] is not None  # teacher sees keys
    assert client.get(f"/api/assignments/{a['id']}", headers=s).status_code == 404  # drafts hidden

    assert client.put(f"/api/assignments/{a['id']}/review", headers=t, json={"action": "publish"}).json()["status"] == "published"
    sv = client.get(f"/api/assignments/{a['id']}", headers=s).json()
    assert all("answer_key" not in q for q in sv["questions"])
    r = client.post("/api/assignments/submit", headers=s, json={"assignment_id": a["id"],
                                                                "answers": [_answer(q) for q in sv["questions"]]})
    assert r.status_code == 200, r.text
    assert r.json()["submission"]["result"]["overall_score"] == 100.0
    assert client.post("/api/assignments/submit", headers=s, json={"assignment_id": a["id"], "answers": []}).status_code == 409
    lst = client.get("/api/assignments", headers=t).json()
    assert lst[0]["submission_count"] == 1 and lst[0]["average_score"] == 100.0


def test_student_personal_assignment_avoids_repeats(client, setup_class, db):
    s, subj = setup_class["s"], setup_class["subject"]
    body = {"subject_id": subj["id"], "topic_ids": [subj["topics"][0]["id"]], "question_count": 3, "question_types": ["mcq"]}
    a = client.post("/api/assignments/generate", headers=s, json=body).json()
    assert a["status"] == "personal"
    client.post("/api/assignments/submit", headers=s, json={"assignment_id": a["id"], "answers": [_answer(q) for q in a["questions"]]})
    b = client.post("/api/assignments/generate", headers=s, json=body).json()
    assert {q["prompt"] for q in a["questions"]}.isdisjoint({q["prompt"] for q in b["questions"]})


# ------------------------------------------------------------------ RAG explanation
def test_explain_and_ask_are_grounded_in_uploaded_material(client, setup_class, db):
    t, s, subj = setup_class["t"], setup_class["s"], setup_class["subject"]
    r = client.post("/api/documents/upload", headers=t, data={"subject_id": subj["id"], "title": "LR Notes"},
                    files={"file": ("notes.pdf", make_pdf([PAGE1]), "application/pdf")})
    assert r.status_code == 202, r.text
    docs = client.get(f"/api/documents?subject_id={subj['id']}", headers=s).json()
    assert docs[0]["status"] == "ready"  # background task ran in TestClient
    assert "uploaded_by" not in docs[0]

    r = client.post("/api/ai/explain", headers=s, json={"subject_id": subj["id"], "topic_id": subj["topics"][0]["id"]})
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["grounded"] is True and e["sources"][0]["document_title"] == "LR Notes"

    r = client.post("/api/ai/ask", headers=s, json={"subject_id": subj["id"], "question": "What does the learning rate control?"})
    assert r.status_code == 200
    assert r.json()["answered_from_material"] is True and r.json()["sources"]

    # other teachers cannot delete it; owner can
    other, _ = __import__("tests.conftest", fromlist=["register"]).register(client, "t2@test.edu", "teacher")
    assert client.delete(f"/api/documents/{docs[0]['id']}", headers=other).status_code == 403
    assert client.delete(f"/api/documents/{docs[0]['id']}", headers=t).status_code == 200


def test_explain_without_material_is_labelled_ungrounded(client, setup_class):
    s, subj = setup_class["s"], setup_class["subject"]
    e = client.post("/api/ai/explain", headers=s, json={"subject_id": subj["id"], "topic_id": subj["topics"][1]["id"]}).json()
    assert e["grounded"] is False and e["material_coverage"] == "none"
    assert "NOT grounded" in e["coverage_note"]
    a = client.post("/api/ai/ask", headers=s, json={"subject_id": subj["id"], "question": "What is pruning?"}).json()
    assert a["answered_from_material"] is False


def test_ai_unavailable_returns_503_not_fake_content(client, setup_class):
    set_llm(UnavailableLLM())
    s, subj = setup_class["s"], setup_class["subject"]
    r = client.post("/api/ai/explain", headers=s, json={"subject_id": subj["id"], "topic_id": subj["topics"][0]["id"]})
    assert r.status_code == 503 and r.json()["error"]["code"] == "ai_unavailable"
    r = client.post("/api/assessments/generate", headers=s, json={"subject_id": subj["id"], "topic_ids": [subj["topics"][0]["id"]]})
    assert r.status_code == 503


# ------------------------------------------------------------------ RL learning loop
def test_rl_learning_loop_end_to_end(client, setup_class, db):
    s, subj = setup_class["s"], setup_class["subject"]
    topic = subj["topics"][0]["id"]
    stats0 = client.get("/api/rl/policy-stats", headers=s).json()
    assert stats0["global"]["has_learned"] is False

    rec = client.post("/api/rl/recommend", headers=s, json={"subject_id": subj["id"], "topic_id": topic}).json()
    assert rec["status"] == "recommended" and rec["explanation"]["disclaimer"]
    assert rec["pre_score"] is None and rec["baseline_status"] == "missing"  # brand-new student: no measured baseline
    # cannot submit before the activity is delivered
    assert client.post("/api/rl/feedback", headers=s, json={"interaction_id": rec["id"], "answers": []}).status_code == 422

    # optional, non-MCQ baseline check establishes a measured pre-score
    b = client.post(f"/api/activities/{rec['activity_id']}/baseline", headers=s).json()
    assert b["needed"] is True and {q["type"] for q in b["questions"]} <= {"conceptual", "scenario", "problem_solving"}
    br = client.post(f"/api/activities/{rec['activity_id']}/baseline/submit", headers=s,
                     json={"answers": [{"question_id": q["id"], "answer": "not sure really"} for q in b["questions"]]})
    assert br.status_code == 200, br.text
    assert br.json()["pre_score"] < 50
    assert client.post(f"/api/activities/{rec['activity_id']}/baseline/submit", headers=s,
                       json={"answers": []}).status_code == 409  # idempotent: one baseline per activity
    assert db.student_answers.count_documents({"source": "baseline_check"}) == len(b["questions"])

    act = client.post(f"/api/activities/{rec['activity_id']}/content", headers=s)
    assert act.status_code == 200, act.text
    content = act.json()["content"]
    assert content["action"] == rec["action"] and content["questions"]

    r = client.post("/api/rl/feedback", headers=s, json={"interaction_id": rec["id"],
                                                         "answers": [_answer(q) for q in content["questions"]]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["interaction"]["status"] == "completed"
    assert out["interaction"]["reward_valid"] is True and out["interaction"]["policy_updated"] is True
    assert 0 <= out["interaction"]["reward"] <= 1
    assert out["interaction"]["reward_components"]["completion"] == 1.0
    assert out["interaction"]["reward_components"]["learning_gain"] > 0  # baseline < post
    assert out["next_recommendation"] is not None
    nodes = [t["node"] for t in out["workflow_trace"]]
    assert nodes[:2] == ["evaluation_agent", "adaptation_agent"] and nodes[-1] == "rl_policy"

    stats1 = client.get("/api/rl/policy-stats", headers=s).json()
    assert stats1["global"]["has_learned"] is True and stats1["global"]["total_feedback_events"] == 1
    arm = next(a for a in stats1["mine"]["actions"] if a["action"] == rec["action"])
    assert arm["observed"] == 1
    hist = client.get("/api/rl/history", headers=s).json()
    assert {h["status"] for h in hist} == {"completed", "recommended"}
    assert client.post("/api/rl/feedback", headers=s, json={"interaction_id": rec["id"], "answers": []}).status_code == 409

    dash = client.get("/api/students/dashboard", headers=s).json()
    assert dash["completed_activities"] == 1 and dash["recommendations"]
    prog = client.get("/api/students/progress", headers=s).json()
    assert prog["activity_rewards"][0]["reward"] == out["interaction"]["reward"]


def test_admin_dashboard_reflects_real_data(client, setup_class, db):
    from app.core.security import hash_password

    db.users.insert_one({"email": "adm@test.edu", "password_hash": hash_password("Passw0rd!"), "full_name": "Admin",
                         "role": "admin", "is_active": True, "enrolled_subject_ids": [], "created_at": utcnow()})
    tok = client.post("/api/auth/login", json={"email": "adm@test.edu", "password": "Passw0rd!"}).json()["access_token"]
    d = client.get("/api/admin/dashboard", headers={"Authorization": f"Bearer {tok}"}).json()
    assert d["users"]["students"] == 1 and d["users"]["teachers"] == 1 and d["users"]["admins"] == 1
    assert d["subjects"]["total"] == 1
    assert d["health"]["groq_configured"] is False
