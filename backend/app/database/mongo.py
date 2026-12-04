"""MongoDB connection management (PyMongo - the officially maintained driver).

`get_db()` is a FastAPI dependency; tests override it with a mongomock database.
"""
from __future__ import annotations

import logging

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.core.config import get_settings

log = logging.getLogger("app.db")

_client: MongoClient | None = None
_db_override: Database | None = None


def get_client() -> MongoClient:
    global _client
    if _client is None:
        s = get_settings()
        _client = MongoClient(s.mongodb_uri, serverSelectionTimeoutMS=5000, tz_aware=True, uuidRepresentation="standard")
    return _client


def get_database() -> Database:
    if _db_override is not None:
        return _db_override
    return get_client()[get_settings().mongodb_db]


def set_database_override(db: Database | None) -> None:
    """Used by tests and scripts to inject an alternative database."""
    global _db_override
    _db_override = db


def get_db() -> Database:
    return get_database()


def ping() -> bool:
    try:
        get_database().command("ping")
        return True
    except PyMongoError as exc:  # pragma: no cover - depends on environment
        log.error("MongoDB ping failed: %s", exc)
        return False


def close_client() -> None:
    global _client
    if _client is not None:
        _client.close()
        _client = None
