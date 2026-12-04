"""Collection creation, JSON-schema validation and indexes.

Validators use validationLevel=moderate so they guard new writes without blocking
legacy documents. mongomock (used in unit tests) does not support validators, so
validator setup is best-effort while index creation always runs.
"""
from __future__ import annotations

import logging

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.database import Database
from pymongo.errors import OperationFailure, PyMongoError

from app.database import collections as C

log = logging.getLogger("app.db.init")

VALIDATORS: dict[str, dict] = {
    C.USERS: {
        "bsonType": "object",
        "required": ["email", "password_hash", "role", "full_name", "created_at"],
        "properties": {
            "email": {"bsonType": "string"},
            "role": {"enum": ["student", "teacher", "admin"]},
            "is_active": {"bsonType": "bool"},
            "enrolled_subject_ids": {"bsonType": "array", "items": {"bsonType": "objectId"}},
        },
    },
    C.SUBJECTS: {
        "bsonType": "object",
        "required": ["name", "code", "topics", "teacher_ids", "created_at"],
        "properties": {
            "topics": {"bsonType": "array"},
            "teacher_ids": {"bsonType": "array", "items": {"bsonType": "objectId"}},
        },
    },
    C.STUDENT_PROFILES: {
        "bsonType": "object",
        "required": ["student_id", "subject_id", "updated_at"],
        "properties": {
            "student_id": {"bsonType": "objectId"},
            "subject_id": {"bsonType": "objectId"},
        },
    },
    C.RL_INTERACTIONS: {
        "bsonType": "object",
        "required": ["student_id", "subject_id", "topic_id", "action", "context_vector", "status", "created_at"],
        "properties": {
            "status": {"enum": ["recommended", "processing_feedback", "completed", "abandoned"]},
            "reward": {"bsonType": ["double", "int", "null"], "minimum": 0, "maximum": 1},
            "reward_valid": {"bsonType": ["bool", "null"]},
        },
    },
    C.ACADEMIC_RECORDS: {
        "bsonType": "object",
        "required": ["student_id", "subject_id", "kind", "verified", "source", "created_at"],
        "properties": {
            "kind": {"enum": ["subject_grade", "topic_grade", "assessment_result", "completed_topic"]},
            "verified": {"bsonType": "bool"},
            "source": {"enum": ["self_reported", "teacher"]},
            "score_percent": {"bsonType": ["double", "int", "null"], "minimum": 0, "maximum": 100},
        },
    },
    C.CONVERSATIONAL_ASSESSMENTS: {
        "bsonType": "object",
        "required": ["student_id", "subject_id", "mode", "status", "turns", "created_at"],
        "properties": {
            "mode": {"enum": ["assessment", "learning_check"]},
            "status": {"enum": ["active", "completed", "abandoned"]},
        },
    },
    C.QUESTIONS: {
        "bsonType": "object",
        "required": ["subject_id", "topic_id", "type", "difficulty", "prompt", "max_points"],
        "properties": {
            "type": {"enum": ["mcq", "conceptual", "scenario", "problem_solving", "coding"]},
            "difficulty": {"enum": ["beginner", "intermediate", "advanced"]},
        },
    },
}

INDEXES: dict[str, list[IndexModel]] = {
    C.USERS: [
        IndexModel([("email", ASCENDING)], unique=True, name="uniq_email"),
        IndexModel([("role", ASCENDING)]),
        IndexModel([("enrolled_subject_ids", ASCENDING)]),
    ],
    C.TEACHERS: [IndexModel([("user_id", ASCENDING)], unique=True)],
    C.SUBJECTS: [
        IndexModel([("code", ASCENDING)], unique=True, name="uniq_code"),
        IndexModel([("teacher_ids", ASCENDING)]),
    ],
    C.STUDENT_PROFILES: [
        IndexModel([("student_id", ASCENDING), ("subject_id", ASCENDING)], unique=True, name="uniq_student_subject"),
    ],
    C.ASSESSMENTS: [IndexModel([("student_id", ASCENDING), ("created_at", DESCENDING)]), IndexModel([("subject_id", ASCENDING)])],
    C.QUESTIONS: [
        IndexModel([("subject_id", ASCENDING), ("topic_id", ASCENDING)]),
        IndexModel([("stem_hash", ASCENDING)]),
    ],
    C.STUDENT_ANSWERS: [
        IndexModel([("student_id", ASCENDING), ("subject_id", ASCENDING), ("created_at", DESCENDING)]),
        IndexModel([("assessment_id", ASCENDING)]),
        IndexModel([("subject_id", ASCENDING), ("source", ASCENDING)]),
        IndexModel([("student_id", ASCENDING), ("topic_id", ASCENDING), ("event_id", ASCENDING)]),
    ],
    C.CONVERSATIONAL_ASSESSMENTS: [
        IndexModel([("student_id", ASCENDING), ("subject_id", ASCENDING), ("created_at", DESCENDING)]),
        IndexModel([("status", ASCENDING)]),
    ],
    C.ACADEMIC_RECORDS: [IndexModel([("student_id", ASCENDING), ("subject_id", ASCENDING)])],
    C.LEARNING_ROADMAPS: [
        IndexModel([("student_id", ASCENDING), ("subject_id", ASCENDING), ("is_current", ASCENDING)]),
        IndexModel([("status", ASCENDING)]),
    ],
    C.ASSIGNMENTS: [IndexModel([("subject_id", ASCENDING), ("status", ASCENDING)]), IndexModel([("student_id", ASCENDING)])],
    C.SUBMISSIONS: [
        IndexModel([("assignment_id", ASCENDING), ("student_id", ASCENDING)], unique=True, name="uniq_submission"),
        IndexModel([("student_id", ASCENDING), ("created_at", DESCENDING)]),
    ],
    C.UPLOADED_DOCUMENTS: [IndexModel([("subject_id", ASCENDING)]), IndexModel([("uploaded_by", ASCENDING)])],
    C.DOCUMENT_CHUNKS: [
        IndexModel([("subject_id", ASCENDING)]),
        IndexModel([("document_id", ASCENDING), ("chunk_index", ASCENDING)]),
        IndexModel([("chunk_id", ASCENDING)]),
    ],
    C.LEARNING_ACTIVITIES: [IndexModel([("student_id", ASCENDING), ("created_at", DESCENDING)])],
    C.RL_INTERACTIONS: [
        IndexModel([("student_id", ASCENDING), ("topic_id", ASCENDING), ("created_at", DESCENDING)]),
        IndexModel([("status", ASCENDING)]),
        IndexModel([("action", ASCENDING)]),
    ],
    C.RL_POLICY: [IndexModel([("policy_key", ASCENDING)], unique=True)],
    C.FEEDBACK: [IndexModel([("student_id", ASCENDING), ("created_at", DESCENDING)])],
    C.NOTIFICATIONS: [IndexModel([("user_id", ASCENDING), ("read", ASCENDING), ("created_at", DESCENDING)])],
    C.AI_USAGE_LOGS: [IndexModel([("created_at", DESCENDING)]), IndexModel([("agent", ASCENDING)])],
    C.CHAT_SESSIONS: [IndexModel([("student_id", ASCENDING), ("subject_id", ASCENDING)])],
}


def _apply_validators(db: Database) -> None:
    existing = set(db.list_collection_names())
    for name, schema in VALIDATORS.items():
        try:
            if name in existing:
                db.command("collMod", name, validator={"$jsonSchema": schema}, validationLevel="moderate")
            else:
                db.create_collection(name, validator={"$jsonSchema": schema}, validationLevel="moderate")
        except (OperationFailure, NotImplementedError, TypeError) as exc:
            log.debug("Validator not applied to %s: %s", name, exc)
        except PyMongoError as exc:
            log.warning("Validator setup failed for %s: %s", name, exc)


def init_database(db: Database) -> None:
    _apply_validators(db)
    existing = set(db.list_collection_names())
    for name in C.ALL:
        if name not in existing:
            try:
                db.create_collection(name)
            except Exception:  # noqa: BLE001 - created concurrently / mongomock quirks
                pass
    for name, models in INDEXES.items():
        db[name].create_indexes(models)
    log.info("Database initialised (%d collections)", len(C.ALL))
