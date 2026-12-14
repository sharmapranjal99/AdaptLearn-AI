"""Authentication and API authorisation tests."""
from __future__ import annotations

import pytest
from bson import ObjectId

from tests.conftest import register


def test_register_login_me(client):
    headers, user = register(client, "a@test.edu", "student", "Alice")
    assert user["role"] == "student"
    r = client.post("/api/auth/login", json={"email": "A@test.edu", "password": "Passw0rd!"})
    assert r.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == "a@test.edu"
    assert "password_hash" not in me.json()


def test_password_is_hashed(client, db):
    register(client, "h@test.edu")
    stored = db.users.find_one({"email": "h@test.edu"})
    assert stored["password_hash"].startswith("$2") and "Passw0rd!" not in stored["password_hash"]


def test_duplicate_and_invalid_registration(client):
    register(client, "dup@test.edu")
    assert client.post("/api/auth/register", json={"email": "dup@test.edu", "password": "Passw0rd!", "full_name": "Xavier"}).status_code == 409
    assert client.post("/api/auth/register", json={"email": "w@test.edu", "password": "password", "full_name": "Xavier"}).status_code == 422
    # admins cannot self-register
    assert client.post("/api/auth/register", json={"email": "adm@test.edu", "password": "Passw0rd!", "full_name": "Xavier",
                                                   "role": "admin"}).status_code == 422


def test_wrong_password_and_missing_token(client):
    register(client, "b@test.edu")
    assert client.post("/api/auth/login", json={"email": "b@test.edu", "password": "Wrong1234"}).status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_deactivated_user_rejected(client, db):
    headers, _ = register(client, "c@test.edu")
    db.users.update_one({"email": "c@test.edu"}, {"$set": {"is_active": False}})
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_role_based_access(client, setup_class):
    s, t = setup_class["s"], setup_class["t"]
    assert client.get("/api/teacher/dashboard", headers=s).status_code == 403
    assert client.get("/api/admin/dashboard", headers=t).status_code == 403
    assert client.get("/api/students/dashboard", headers=t).status_code == 403
    assert client.post("/api/subjects", headers=s, json={"name": "X", "code": "X1", "topics": [{"name": "Topic"}]}).status_code == 403


def test_teacher_cannot_see_students_outside_their_subjects(client, setup_class):
    other_t, _ = register(client, "other-teacher@test.edu", "teacher")
    sid = setup_class["student"]["id"]
    assert client.get(f"/api/teacher/students/{sid}", headers=other_t).status_code == 403
    assert client.get(f"/api/teacher/students/{sid}", headers=setup_class["t"]).status_code == 200
    assert client.get("/api/teacher/students", headers=other_t).json() == []


def test_student_cannot_access_another_students_data(client, setup_class, db):
    s2, _ = register(client, "student2@test.edu")
    client.post(f"/api/subjects/{setup_class['subject']['id']}/enroll", headers=s2)
    r = client.post("/api/assessments/generate", headers=setup_class["s"], json={
        "subject_id": setup_class["subject"]["id"], "topic_ids": [setup_class["subject"]["topics"][0]["id"]],
        "questions_per_topic": 2})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert client.get(f"/api/assessments/{aid}", headers=s2).status_code == 403
    assert client.post("/api/assessments/submit", headers=s2, json={"assessment_id": aid, "answers": []}).status_code == 404


def test_unenrolled_student_blocked_from_subject_ai(client, setup_class):
    s3, _ = register(client, "student3@test.edu")
    subj = setup_class["subject"]
    r = client.post("/api/ai/explain", headers=s3, json={"subject_id": subj["id"], "topic_id": subj["topics"][0]["id"]})
    assert r.status_code == 403


def test_admin_cannot_demote_self(client, db):
    from app.core.security import hash_password
    from app.utils.common import utcnow

    db.users.insert_one({"email": "root@test.edu", "password_hash": hash_password("Passw0rd!"), "full_name": "Root",
                         "role": "admin", "is_active": True, "enrolled_subject_ids": [], "created_at": utcnow()})
    tok = client.post("/api/auth/login", json={"email": "root@test.edu", "password": "Passw0rd!"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    me = client.get("/api/auth/me", headers=h).json()
    assert client.put(f"/api/admin/users/{me['id']}", headers=h, json={"role": "student"}).status_code == 422
    assert client.get("/api/admin/dashboard", headers=h).status_code == 200


def test_register_returns_503_when_database_unreachable(client, db, monkeypatch):
    """If MongoDB is down, registration must return a meaningful 503, not a generic 500."""
    from pymongo.errors import ServerSelectionTimeoutError

    def down(*_a, **_k):
        raise ServerSelectionTimeoutError("localhost:27017: [WinError 10061] connection refused")

    monkeypatch.setattr(db.users, "insert_one", down)
    r = client.post("/api/auth/register", json={"email": "down@test.edu", "password": "Passw0rd!", "full_name": "Down Test"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "database_unavailable"


def test_register_teacher_creates_teacher_profile(client, db):
    _, user = register(client, "newteacher@test.edu", "teacher", "New Teacher")
    assert user["role"] == "teacher"
    assert db.teachers.find_one({"user_id": ObjectId(user["id"])}) is not None


def test_teacher_enrolls_and_removes_students(client, setup_class, db):
    t, subj = setup_class["t"], setup_class["subject"]
    s2, s2_user = register(client, "newstudent@test.edu", "student", "New Student")
    r = client.post(f"/api/subjects/{subj['id']}/students", headers=t, json={"email": "NewStudent@test.edu"})
    assert r.status_code == 201 and r.json()["already_enrolled"] is False
    assert any(x["email"] == "newstudent@test.edu" for x in client.get(f"/api/subjects/{subj['id']}/students", headers=t).json())
    assert client.get("/api/subjects?scope=mine", headers=s2).json()[0]["id"] == subj["id"]  # student now sees it
    assert db.notifications.count_documents({"title": "Enrolled in a subject"}) == 1
    assert client.post(f"/api/subjects/{subj['id']}/students", headers=t, json={"email": "newstudent@test.edu"}).json()["already_enrolled"]
    # unknown email / teacher account / other teacher / student caller are all refused
    assert client.post(f"/api/subjects/{subj['id']}/students", headers=t, json={"email": "nobody@test.edu"}).status_code == 404
    assert client.post(f"/api/subjects/{subj['id']}/students", headers=t, json={"email": "teacher@test.edu"}).status_code == 404
    other, _ = register(client, "other-t@test.edu", "teacher")
    assert client.post(f"/api/subjects/{subj['id']}/students", headers=other, json={"email": "newstudent@test.edu"}).status_code == 403
    assert client.post(f"/api/subjects/{subj['id']}/students", headers=s2, json={"email": "student@test.edu"}).status_code == 403
    assert client.delete(f"/api/subjects/{subj['id']}/students/{s2_user['id']}", headers=t).status_code == 200
    assert client.get("/api/subjects?scope=mine", headers=s2).json() == []


def test_new_accounts_get_empty_states_not_errors(client):
    s, _ = register(client, "fresh-s@test.edu")
    t, _ = register(client, "fresh-t@test.edu", "teacher")
    d = client.get("/api/students/dashboard", headers=s)
    assert d.status_code == 200 and d.json()["subjects"] == [] and d.json()["overall_mastery"] is None
    td = client.get("/api/teacher/dashboard", headers=t)
    assert td.status_code == 200 and td.json()["totals"]["subjects"] == 0 and td.json()["pending_roadmaps"] == []
    for path in ("/api/students/progress", "/api/assignments", "/api/assessments/history", "/api/activities",
                 "/api/conversational/sessions", "/api/feedback", "/api/notifications", "/api/rl/policy-stats"):
        assert client.get(path, headers=s).status_code == 200, path
    ins = client.get("/api/teacher/insights", headers=t)
    assert ins.status_code == 200 and ins.json()["methods"] == [] and ins.json()["students"] == []
    assert client.get("/api/subjects", headers=s).json() == []  # no demo courses exist


@pytest.mark.parametrize("raw", [
    "http://localhost:5173,https://adapt-learn-ai.vercel.app/",          # trailing slash
    "http://localhost:5173,https://adapt-learn-ai.vercel.app/login",     # pasted page URL
    'http://localhost:5173, "https://adapt-learn-ai.vercel.app"',        # quoted
    "http://localhost:5173 HTTPS://Adapt-Learn-AI.vercel.app",           # space-separated, capitalised
])
def test_cors_origins_tolerate_copy_paste_variants(raw, db, monkeypatch):
    """Regression: a deployed frontend was blocked ("Cannot reach the server") because CORS matching is exact."""
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.database.mongo import get_db
    from app.main import create_app

    monkeypatch.setattr(get_settings(), "cors_origins", raw)
    app = create_app(use_lifespan=False)
    app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app)
    pre = c.options("/api/auth/login", headers={"Origin": "https://adapt-learn-ai.vercel.app",
                                                "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
    assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == "https://adapt-learn-ai.vercel.app"
    bad = c.options("/api/auth/login", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert bad.status_code == 400


def test_generate_subject_description(client):
    s, _ = register(client, "desc-s@test.edu")
    t, _ = register(client, "desc-t@test.edu", "teacher")

    # Students cannot use teacher AI description generation
    assert client.post("/api/subjects/generate-description", headers=s, json={
        "name": "Data Structures",
        "code": "CS201",
        "focus_areas": ["Theory & Core Concepts"],
    }).status_code == 403

    # At least one focus checkbox must be selected
    assert client.post("/api/subjects/generate-description", headers=t, json={
        "name": "Data Structures",
        "code": "CS201",
        "focus_areas": [],
    }).status_code == 422

    res = client.post("/api/subjects/generate-description", headers=t, json={
        "name": "Data Structures",
        "code": "CS201",
        "focus_areas": ["Theory & Core Concepts", "Hands-on Coding & Labs"],
        "topics": ["Arrays", "Trees"],
        "semester": 3,
        "max_words": 40,
    })
    assert res.status_code == 200
    body = res.json()
    assert "Data Structures" in body["description"] and "CS201" in body["description"]
    assert len(body["description"].split()) <= 40
