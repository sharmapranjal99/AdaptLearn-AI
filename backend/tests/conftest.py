"""Test fixtures. Tests run fully offline:
- MongoDB  -> mongomock (in-memory)
- Groq     -> FakeLLM test double (tests/fake_llm.py)
- Retrieval -> the real BM25 + TF-IDF retriever over the in-memory database (no models needed)
"""
from __future__ import annotations

import os
import uuid

os.environ.update({
    "MONGODB_URI": "mongodb://localhost:27017",
    "MONGODB_DB": "adaptive_learning_test",
    "JWT_SECRET": "test-secret-key-which-is-long-enough-1234567890",
    "GROQ_API_KEY": "",
    "RATE_LIMIT_AUTH": "1000/60",
    "RATE_LIMIT_AI": "1000/60",
    "RL_STRATEGY": "linucb",
})

import mongomock  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.rate_limit import limiter  # noqa: E402
from app.database.indexes import init_database  # noqa: E402
from app.database.mongo import get_db, set_database_override  # noqa: E402
from app.rag.retriever import bm25_cache  # noqa: E402
from app.reinforcement_learning.service import set_rng_seed  # noqa: E402
from app.services.llm_service import set_llm  # noqa: E402
from tests.fake_llm import FakeLLM  # noqa: E402


@pytest.fixture
def db():
    client = mongomock.MongoClient(tz_aware=True)
    database = client["test_" + uuid.uuid4().hex[:8]]
    init_database(database)
    set_database_override(database)
    yield database
    set_database_override(None)


@pytest.fixture(autouse=True)
def offline_ai():
    fake = FakeLLM()
    set_llm(fake)
    bm25_cache.invalidate()
    limiter.reset()
    set_rng_seed(1234)
    yield fake
    set_llm(None)


@pytest.fixture
def client(db):
    from app.main import create_app

    app = create_app(use_lifespan=False)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c


def register(client, email, role="student", name=None, password="Passw0rd!"):
    r = client.post("/api/auth/register", json={"email": email, "password": password, "full_name": name or f"User {email.split('@')[0]}",
                                                "role": role})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["user"]


@pytest.fixture
def setup_class(client):
    """A teacher with one subject and one enrolled student."""
    t_headers, teacher = register(client, "teacher@test.edu", "teacher", "Teacher")
    r = client.post("/api/subjects", headers=t_headers, json={
        "name": "Machine Learning", "code": "ML101", "description": "Intro ML",
        "topics": [{"name": "Linear Regression", "description": "gradient descent, MSE"},
                   {"name": "Decision Trees", "description": "gini entropy pruning"},
                   {"name": "ML Fundamentals", "description": "overfitting", "has_practical": False}],
    })
    assert r.status_code == 201, r.text
    subject = r.json()
    s_headers, student = register(client, "student@test.edu", "student", "Student")
    assert client.post(f"/api/subjects/{subject['id']}/enroll", headers=s_headers).status_code == 200
    return {"t": t_headers, "teacher": teacher, "s": s_headers, "student": student, "subject": subject}
