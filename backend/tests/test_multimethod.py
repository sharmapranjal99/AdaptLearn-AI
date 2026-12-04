"""Multi-method, learning-first assessment tests.

All student data here is SIMULATED test data in an isolated in-memory database (mongomock);
the LLM is the scripted FakeLLM test double. Real student records are never touched.
"""
from __future__ import annotations

import numpy as np
import pytest
from bson import ObjectId

from app.database import collections as C
from app.reinforcement_learning import service as rl
from app.reinforcement_learning.actions import ACTION_KEYS
from app.reinforcement_learning.state import DIM, FEATURE_NAMES, LEGACY_FEATURE_NAMES_V1, build_state
from app.services import profile_service
from app.utils.common import utcnow
from tests.conftest import register


def _subject_doc(db, subj):
    return db.subjects.find_one({"code": subj["code"]})


# ======================================================================== conversational assessment
def test_conversational_assessment_without_mcq_builds_measured_profile(client, setup_class, db):
    s, subj = setup_class["s"], setup_class["subject"]
    t1 = subj["topics"][0]["id"]
    r = client.post("/api/conversational/sessions", headers=s, json={
        "subject_id": subj["id"], "topic_ids": [t1], "difficulties": "I get lost in gradient descent maths"})
    assert r.status_code == 201, r.text
    sess = r.json()
    assert sess["status"] == "active" and sess["pending_question"]["question"]
    assert "model_answer" not in sess["pending_question"] and "rubric" not in sess["pending_question"]  # hidden
    sid = sess["id"]

    # a help request is NOT evidence; the agent re-asks
    r = client.post(f"/api/conversational/sessions/{sid}/reply", headers=s, json={"message": "What does gradient mean?"})
    assert r.status_code == 200, r.text
    assert db.student_answers.count_documents({"source": "conversational"}) == 0
    assert r.json()["turns"][-1]["evaluation"]["counted"] is False

    # partial answer -> graded with partial credit -> one follow-up on the same topic
    r = client.post(f"/api/conversational/sessions/{sid}/reply", headers=s, json={"message": "It is about errors I think", "confidence": 3})
    body = r.json()
    ev = body["turns"][-1]["evaluation"]
    assert ev["counted"] is True and ev["ratio"] == 0.5
    assert body["pending_question"]["is_follow_up"] is True and body["pending_question"]["topic_id"] == t1

    # keep answering until the agent decides evidence is sufficient
    for _ in range(8):
        if body["status"] != "active":
            break
        body = client.post(f"/api/conversational/sessions/{sid}/reply", headers=s,
                           json={"message": "Gradient descent moves parameters to reduce error"}).json()
    assert body["status"] == "completed"
    assert body["summary"]["summary"] and body["topic_results"][t1]["answers"] >= 2

    rows = list(db.student_answers.find({"source": "conversational"}))
    assert rows and all(r["question_type"] == "conversational" and r["event_id"] == ObjectId(sid) for r in rows)
    assert db.student_answers.count_documents({"question_type": "mcq"}) == 0  # no MCQ anywhere
    prof = client.get(f"/api/students/profile?subject_id={subj['id']}", headers=s).json()
    assert prof["topic_scores"][t1]["score"] is not None
    assert prof["topic_estimates"][t1]["status"] == "measured"
    assert prof["topic_scores"][t1]["event_count"] == 1  # one conversation = one evidence event (no double counting)
    assert prof["evidence_by_method"]["conversational"]["answers"] == len(rows)
    assert "Mixes up cost and gradient" in prof["misconceptions"]

    # finishing again is idempotent; replies after completion are rejected
    assert client.post(f"/api/conversational/sessions/{sid}/finish", headers=s).status_code == 200
    assert client.post(f"/api/conversational/sessions/{sid}/reply", headers=s, json={"message": "x"}).status_code == 409


def test_conversation_can_be_skipped_and_learning_check_mode(client, setup_class, db):
    s, subj = setup_class["s"], setup_class["subject"]
    sid = client.post("/api/conversational/sessions", headers=s, json={"subject_id": subj["id"]}).json()["id"]
    out = client.post(f"/api/conversational/sessions/{sid}/finish?abandon=true", headers=s).json()
    assert out["status"] == "abandoned" and "Unknown" in out["summary"]["summary"]
    prof = client.get(f"/api/students/profile?subject_id={subj['id']}", headers=s).json()
    assert prof["overall_mastery"] is None  # no evidence -> unknown, not an arbitrary score

    lc = client.post("/api/conversational/sessions", headers=s, json={
        "subject_id": subj["id"], "topic_ids": [subj["topics"][1]["id"]], "mode": "learning_check"}).json()
    done = client.post(f"/api/conversational/sessions/{lc['id']}/reply", headers=s,
                       json={"message": "gradient based splits reduce impurity"}).json()
    assert done["status"] == "completed"
    assert db.student_answers.count_documents({"source": "learning_check"}) == 1

    # ordinary tutor questions are help-seeking, not evidence
    before = db.student_answers.count_documents({})
    client.post("/api/ai/ask", headers=s, json={"subject_id": subj["id"], "question": "What is pruning?"})
    assert db.student_answers.count_documents({}) == before


def test_other_students_cannot_read_a_conversation(client, setup_class):
    s, subj = setup_class["s"], setup_class["subject"]
    sid = client.post("/api/conversational/sessions", headers=s, json={"subject_id": subj["id"]}).json()["id"]
    s2, _ = register(client, "peer@test.edu")
    client.post(f"/api/subjects/{subj['id']}/enroll", headers=s2)
    assert client.get(f"/api/conversational/sessions/{sid}", headers=s2).status_code == 404
    assert client.post(f"/api/conversational/sessions/{sid}/reply", headers=s2, json={"message": "hi"}).status_code == 404
    other_t, _ = register(client, "otherteacher@test.edu", "teacher")
    assert client.get(f"/api/conversational/sessions/{sid}", headers=other_t).status_code == 403
    assert client.get(f"/api/conversational/sessions/{sid}", headers=setup_class["t"]).status_code == 200


# ======================================================================== self-assessment priors
def test_self_assessment_priors_stay_separate_and_drive_cold_start(client, setup_class, db):
    s, subj = setup_class["s"], setup_class["subject"]
    t_lr, t_dt = subj["topics"][0]["id"], subj["topics"][1]["id"]
    r = client.put("/api/students/profile", headers=s, json={
        "subject_id": subj["id"], "daily_study_minutes": 40, "learning_goals": ["Pass the exam"],
        "self_assessment": {t_lr: 5},
        "self_report": {"familiarity": 3, "confidence": 4, "struggling_topics": [t_dt], "studied_topics": [t_lr],
                        "preferred_activities": ["guided_practice"], "practical_experience": 2, "theory_experience": 3,
                        "difficulties": "maths heavy parts"}})
    assert r.status_code == 200, r.text
    p = r.json()
    # measured knowledge untouched; priors live only in topic_estimates
    assert p["topic_scores"][t_lr]["score"] is None and p["overall_mastery"] is None
    assert p["topic_estimates"][t_lr]["status"] == "estimated" and p["topic_estimates"][t_lr]["estimate"] > 60
    assert p["topic_estimates"][t_dt]["estimate"] < 40
    assert p["self_report"]["source"] == "self_reported"

    prof = db.student_profiles.find_one({"subject_id": ObjectId(subj["id"])})
    st = build_state(prof, t_dt, [], 0.3)
    assert st.status == "estimated" and st.features["topic_mastery_estimated"] == 1.0
    assert st.features["topic_mastery_unknown"] == 0.0 and st.features["evidence_strength"] == 0.0
    assert st.topic_score is None  # priors are never a baseline

    # cold-start recommendation targets the weakest estimated topic and applies the preference prior
    rec = client.post("/api/rl/recommend", headers=s, json={"subject_id": subj["id"]}).json()
    assert rec["topic_id"] == t_dt and rec["mastery_status"] == "estimated" and rec["pre_score"] is None
    assert rec["preference_bonus"] == {"guided_practice": rl.PREFERENCE_BONUS}
    assert rec["action"] == "guided_practice"

    # personalised curriculum without any quiz; planner sees estimates + preferences
    rm = client.post("/api/curriculum/generate", headers=s, json={"subject_id": subj["id"]})
    assert rm.status_code == 201, rm.text
    from app.services.llm_service import get_llm
    prompt = [c for c in get_llm().calls if c.get("schema") == "RoadmapOut"][-1]["user"]
    assert "ESTIMATED" in prompt and "guided_practice" in prompt and "maths heavy parts" in prompt
    assert db.student_answers.count_documents({}) == 0


def test_measured_evidence_outweighs_priors(db):
    subject = {"_id": ObjectId(), "name": "ML", "topics": [{"id": "a", "name": "A"}]}
    sid = ObjectId()
    db.student_profiles.insert_one({"student_id": sid, "subject_id": subject["_id"], "self_assessment": {"a": 5},
                                    "updated_at": utcnow()})
    p0 = profile_service.recompute_profile(db, sid, subject)
    assert p0["topic_estimates"]["a"]["estimate"] == 100.0
    ev = ObjectId()
    db.student_answers.insert_many([{"student_id": sid, "subject_id": subject["_id"], "event_id": ev, "topic_id": "a",
                                     "question_type": "conceptual", "score_ratio": 0.2, "created_at": utcnow()} for _ in range(6)])
    p1 = profile_service.recompute_profile(db, sid, subject)
    assert p1["topic_scores"]["a"]["score"] == 20.0
    # prior weight 1 vs 6 measured answers -> estimate dominated by measurement
    assert p1["topic_estimates"]["a"]["status"] == "measured"
    assert p1["topic_estimates"]["a"]["estimate"] == pytest.approx((1 * 100 + 6 * 20) / 7, abs=0.1)


# ======================================================================== academic records
def test_academic_records_self_reported_vs_teacher_verified(client, setup_class, db):
    s, t, subj = setup_class["s"], setup_class["t"], setup_class["subject"]
    t_lr = subj["topics"][0]["id"]
    sid = setup_class["student"]["id"]
    r = client.post("/api/academic-records", headers=s, json={"subject_id": subj["id"], "kind": "subject_grade",
                                                               "title": "Semester 3 ML", "score_percent": 80})
    assert r.status_code == 201 and r.json()["verified"] is False and r.json()["source"] == "self_reported"
    r = client.post("/api/academic-records", headers=t, json={"subject_id": subj["id"], "student_id": sid,
                                                              "kind": "topic_grade", "title": "LR unit test",
                                                              "topic_ids": [t_lr], "score_percent": 30})
    assert r.status_code == 201 and r.json()["verified"] is True
    verified_id = r.json()["id"]
    # topic grade without topics / grade without score are rejected
    assert client.post("/api/academic-records", headers=s, json={"subject_id": subj["id"], "kind": "topic_grade",
                                                                 "title": "x y", "score_percent": 50}).status_code == 422
    assert client.post("/api/academic-records", headers=s, json={"subject_id": subj["id"], "kind": "subject_grade",
                                                                 "title": "x y"}).status_code == 422

    p = client.get(f"/api/students/profile?subject_id={subj['id']}", headers=s).json()
    lr, dt = p["topic_estimates"][t_lr], p["topic_estimates"][subj["topics"][1]["id"]]
    assert lr["status"] == "estimated" and lr["prior"]["has_verified"] is True
    # verified topic-specific 30% (w=3) dominates the self-reported subject-level 80% (w=0.5) for LR only
    assert lr["estimate"] == pytest.approx((3 * 30 + 0.5 * 80) / 3.5, abs=0.1)
    assert dt["estimate"] == 80.0  # other topics only get the weak subject-level prior
    assert p["topic_scores"][t_lr]["score"] is None  # never measured mastery

    # students cannot delete verified records; unrelated teachers cannot add or read
    assert client.delete(f"/api/academic-records/{verified_id}", headers=s).status_code == 403
    other_t, _ = register(client, "stranger@test.edu", "teacher")
    assert client.post("/api/academic-records", headers=other_t, json={"subject_id": subj["id"], "student_id": sid,
                                                                       "kind": "subject_grade", "title": "Fake",
                                                                       "score_percent": 99}).status_code in (403, 404)
    assert client.get(f"/api/academic-records?student_id={sid}", headers=other_t).status_code == 403
    assert len(client.get(f"/api/academic-records?student_id={sid}", headers=t).json()) == 2


# ======================================================================== start learning directly + RL validity
def test_start_learning_directly_without_baseline_does_not_update_policy(client, setup_class, db):
    s, subj = setup_class["s"], setup_class["subject"]
    rec = client.post("/api/rl/recommend", headers=s, json={"subject_id": subj["id"]}).json()
    assert rec["mastery_status"] == "unknown" and rec["explanation"]["disclaimer"]
    assert client.post(f"/api/activities/{rec['activity_id']}/baseline/skip", headers=s).json()["skipped"] is True
    content = client.post(f"/api/activities/{rec['activity_id']}/content", headers=s).json()["content"]
    out = client.post("/api/rl/feedback", headers=s, json={"interaction_id": rec["id"], "answers": [
        {"question_id": q["id"], "answer": 1 if q["type"] == "mcq" else "gradient descent"} for q in content["questions"]]}).json()
    it = out["interaction"]
    assert it["status"] == "completed" and it["reward_valid"] is False and it["invalid_reason"] == "no_baseline"
    assert it["reward"] is None and it["policy_updated"] is False
    assert db.rl_policy.count_documents({}) == 0  # policy untouched (no version bump)
    stats = client.get("/api/rl/policy-stats", headers=s).json()
    assert stats["global"]["total_feedback_events"] == 0 and stats["mine"]["outcomes_not_used"] == {"no_baseline": 1}
    # ...but the activity's answers still became measured evidence
    prof = client.get(f"/api/students/profile?subject_id={subj['id']}", headers=s).json()
    assert prof["topic_scores"][rec["topic_id"]]["score"] is not None
    assert prof["evidence_by_source"].get("activity_check")

    # next activity on that topic now HAS a measured baseline -> valid outcome -> policy version 1
    rec2 = client.post("/api/rl/recommend", headers=s, json={"subject_id": subj["id"], "topic_id": rec["topic_id"]}).json()
    assert rec2["pre_score"] is not None and rec2["baseline_status"] == "available"
    c2 = client.post(f"/api/activities/{rec2['activity_id']}/content", headers=s).json()["content"]
    out2 = client.post("/api/rl/feedback", headers=s, json={"interaction_id": rec2["id"], "answers": [
        {"question_id": q["id"], "answer": 1 if q["type"] == "mcq" else "gradient descent"} for q in c2["questions"]]}).json()
    assert out2["interaction"]["reward_valid"] is True and out2["interaction"]["policy_updated"] is True
    pol = db.rl_policy.find_one({})
    assert pol["version"] == 1 and pol["total_updates"] == 1 and pol["feature_names"] == FEATURE_NAMES


def test_topic_experience_counts_distinct_events_across_methods(db):
    subject = {"_id": ObjectId(), "name": "ML", "topics": [{"id": "a", "name": "A"}]}
    sid = ObjectId()
    rows = []
    for src, ev, n in (("diagnostic", ObjectId(), 4), ("conversational", ObjectId(), 3), ("practical", ObjectId(), 1)):
        rows += [{"student_id": sid, "subject_id": subject["_id"], "event_id": ev, "source": src, "topic_id": "a",
                  "question_type": "conceptual", "score_ratio": 0.6, "created_at": utcnow()} for _ in range(n)]
    db.student_answers.insert_many(rows)
    p = profile_service.recompute_profile(db, sid, subject)
    assert p["topic_scores"]["a"]["evidence_count"] == 8 and p["topic_scores"]["a"]["event_count"] == 3
    st = build_state(p, "a", [], 0.3)
    assert st.features["topic_experience"] == pytest.approx(3 / 8)
    assert st.features["evidence_strength"] == pytest.approx(0.8)


# ======================================================================== backward compatibility
def test_legacy_policy_is_migrated_by_feature_name(db):
    old_dim = len(LEGACY_FEATURE_NAMES_V1)
    A = np.identity(old_dim) * 3.0
    b = np.arange(old_dim, dtype=float)
    db.rl_policy.insert_one({"policy_key": rl.policy_key(), "version": 4, "strategy": "linucb", "total_updates": 2,
                             "state": {"arms": {"mcq_quiz": {"A": A.tolist(), "b": b.tolist(), "n": 2}}}})  # no feature_names (v1)
    policy, version = rl.load_policy(db)
    assert version == 4 and policy.counts()["mcq_quiz"] == 2 and policy.dim == DIM
    for name in LEGACY_FEATURE_NAMES_V1:
        i_new, i_old = FEATURE_NAMES.index(name), LEGACY_FEATURE_NAMES_V1.index(name)
        assert policy.b["mcq_quiz"][i_new] == b[i_old] and policy.A["mcq_quiz"][i_new, i_new] == 3.0
    for name in ("topic_mastery_estimated", "evidence_strength"):
        i = FEATURE_NAMES.index(name)
        assert policy.A["mcq_quiz"][i, i] == 1.0 and policy.b["mcq_quiz"][i] == 0.0  # identity prior for new features
    rl._mutate_policy(db, lambda p: p.update("mcq_quiz", [1.0] * DIM, 0.5, "low"))
    doc = db.rl_policy.find_one({})
    assert doc["version"] == 5 and doc["feature_names"] == FEATURE_NAMES and len(doc["migrations"]) == 1


def test_legacy_records_remain_usable(db):
    """Answers/profiles/interactions written before provenance & priors existed keep working."""
    subject = {"_id": ObjectId(), "name": "ML", "topics": [{"id": "a", "name": "A"}]}
    db.subjects.insert_one({**subject, "code": "LEG", "teacher_ids": [], "created_at": utcnow()})
    sid = ObjectId()
    db.student_answers.insert_one({"student_id": sid, "subject_id": subject["_id"], "event_id": ObjectId(),
                                   "event_type": "submission", "topic_id": "a", "question_type": "mcq",
                                   "score_ratio": 1.0, "created_at": utcnow()})  # no source / dimension fields
    db.student_profiles.insert_one({"student_id": sid, "subject_id": subject["_id"], "updated_at": utcnow(),
                                    "topic_scores": {"a": {"name": "A", "score": 100.0}}})  # pre-v2 profile
    p = profile_service.ensure_profile(db, sid, subject)  # upgrades transparently
    assert p["evidence_by_source"] == {"assignment": 1} and p["dimensions"]["theoretical_knowledge"] == 100.0
    assert p["topic_estimates"]["a"]["status"] == "measured"
    legacy_vec = [1.0] * len(LEGACY_FEATURE_NAMES_V1)
    it = {"context_features": dict(zip(LEGACY_FEATURE_NAMES_V1, legacy_vec)), "context_vector": legacy_vec}
    assert len(rl.interaction_vector(it)) == DIM


# ======================================================================== teacher insights + authorisation
def test_teacher_insights_are_real_and_scoped(client, setup_class, db):
    s, t, subj = setup_class["s"], setup_class["t"], setup_class["subject"]
    empty = client.get("/api/teacher/insights", headers=t).json()
    assert empty["methods"] == [] and empty["rl"]["valid_outcomes"] == 0  # no fabricated analytics

    sid = client.post("/api/conversational/sessions", headers=s, json={"subject_id": subj["id"],
                                                                      "topic_ids": [subj["topics"][0]["id"]]}).json()["id"]
    body = {"status": "active"}
    while body["status"] == "active":
        body = client.post(f"/api/conversational/sessions/{sid}/reply", headers=s,
                           json={"message": "gradient descent reduces error"}).json()
    client.put("/api/students/profile", headers=s, json={"subject_id": subj["id"],
                                                          "self_assessment": {subj["topics"][1]["id"]: 2}})

    ins = client.get("/api/teacher/insights", headers=t).json()
    methods = {m["method"]: m for m in ins["methods"]}
    assert methods["conversational"]["answers"] >= 2 and methods["conversational"]["avg_score"] == 100.0
    assert ins["conversational_sessions"] == {"completed": 1}
    lr = next(x for x in ins["topics"] if x["topic_id"] == subj["topics"][0]["id"])
    assert lr["avg_current"] == 100.0 and lr["status"]["measured"] == 1
    dt = next(x for x in ins["topics"] if x["topic_id"] == subj["topics"][1]["id"])
    assert dt["avg_current"] is None and dt["avg_self_reported_prior"] == 25.0 and dt["status"]["estimated"] == 1
    assert ins["students"][0]["evidence_by_method"]["conversational"] >= 2

    # another teacher sees nothing of this class and cannot request its subject
    other_t, _ = register(client, "other@test.edu", "teacher")
    o = client.get("/api/teacher/insights", headers=other_t).json()
    assert o["scope"]["students"] == 0 and o["methods"] == [] and o["students"] == []
    assert client.get(f"/api/teacher/insights?subject_id={subj['id']}", headers=other_t).status_code == 403
    assert client.get("/api/teacher/insights", headers=s).status_code == 403  # students cannot call it


def test_student_dashboard_onboarding_status(client, setup_class):
    s, subj = setup_class["s"], setup_class["subject"]
    d = client.get("/api/students/dashboard", headers=s).json()
    sub = d["subjects"][0]
    assert sub["onboarding"] == {"conversational": 0, "diagnostic": 0, "self_assessment": False,
                                 "academic_records": 0, "activities": 0}
    assert sub["knowledge_status"]["unknown"] == len(subj["topics"])


def test_conversation_does_not_repeat_a_question_endlessly(client, setup_class, db):
    """Regression (seen with the live model): after one re-phrase, an unanswered question is skipped
    and the teacher moves to a different dimension instead of repeating it."""
    s, subj = setup_class["s"], setup_class["subject"]
    sess = client.post("/api/conversational/sessions", headers=s, json={"subject_id": subj["id"],
                                                                         "topic_ids": [subj["topics"][0]["id"]]}).json()
    first = sess["pending_question"]
    r1 = client.post(f"/api/conversational/sessions/{sess['id']}/reply", headers=s, json={"message": "What does that mean?"}).json()
    assert r1["pending_question"]["dimension"] == first["dimension"]  # one re-phrase allowed
    r2 = client.post(f"/api/conversational/sessions/{sess['id']}/reply", headers=s, json={"message": "Could you explain it?"}).json()
    assert r2["status"] == "active"
    assert r2["pending_question"]["dimension"] != first["dimension"]  # moved on, not asked a third time
    assert db.student_answers.count_documents({"source": "conversational"}) == 0  # help requests never scored


@pytest.mark.parametrize("message_type,message,expected", [
    ("answer", "I don't know", True),
    ("help_request", "What do you mean by that?", False),
    ("help_request", "Sorry, can you explain what that means?", False),
    # live-model regression: an on-topic statement mislabelled as a help request must still be graded
    ("help_request", "A decision tree asks yes/no questions about features and each leaf gives a prediction.", True),
    ("unrelated", "I like football and pizza on weekends with my friends", False),
])
def test_conversation_answer_classification_safety_net(message_type, message, expected):
    from app.agents.conversational_agent import counts_as_answer
    assert counts_as_answer(message_type, message) is expected


# ======================================================================== Practical Lab removal
def test_practical_lab_removed_but_legacy_evidence_preserved(client, setup_class, db):
    s, subj = setup_class["s"], setup_class["subject"]
    for method, path in (("get", "/api/practical/capabilities"), ("post", "/api/practical/tasks"), ("post", "/api/practical/submit")):
        assert getattr(client, method)(path, headers=s).status_code == 404
    assert "practical_submissions" not in db.list_collection_names()  # no longer created for new installs

    # Evidence written by the old Practical Lab keeps counting toward practical_skills and the profile.
    me = client.get("/api/auth/me", headers=s).json()
    db.practical_submissions.insert_one({"student_id": ObjectId(me["id"]), "subject_id": ObjectId(subj["id"]), "score_percent": 70.0})
    db.student_answers.insert_one({"student_id": ObjectId(me["id"]), "subject_id": ObjectId(subj["id"]), "event_id": ObjectId(),
                                   "event_type": "practical", "source": "practical", "dimension": "practical_skills",
                                   "topic_id": subj["topics"][0]["id"], "question_type": "coding", "score_ratio": 0.7,
                                   "created_at": utcnow()})
    prof = client.get(f"/api/students/profile?subject_id={subj['id']}", headers=s).json()
    prof = client.put("/api/students/profile", headers=s, json={"subject_id": subj["id"], "daily_study_minutes": 30}).json()
    assert prof["dimensions"]["practical_skills"] == 70.0 and prof["evidence_by_source"] == {"practical": 1}
    assert db.practical_submissions.count_documents({}) == 1  # legacy records untouched
    d = client.get("/api/students/dashboard", headers=s).json()
    assert "practical" not in d["subjects"][0]["onboarding"]
    assert "practical_submissions" not in client.get("/api/teacher/insights", headers=setup_class["t"]).json()
