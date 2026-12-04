from __future__ import annotations

from bson import ObjectId
from pymongo.database import Database

from app.database import collections as C
from app.utils.common import utcnow


def notify(db: Database, user_id: ObjectId, title: str, message: str, kind: str = "info", link: str | None = None) -> None:
    db[C.NOTIFICATIONS].insert_one(
        {"user_id": user_id, "title": title, "message": message, "kind": kind, "link": link, "read": False, "created_at": utcnow()}
    )


def notify_many(db: Database, user_ids: list[ObjectId], title: str, message: str, kind: str = "info", link: str | None = None) -> None:
    if not user_ids:
        return
    now = utcnow()
    db[C.NOTIFICATIONS].insert_many(
        [{"user_id": u, "title": title, "message": message, "kind": kind, "link": link, "read": False, "created_at": now} for u in user_ids]
    )
