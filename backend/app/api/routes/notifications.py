from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.deps import get_current_user
from app.database import collections as C
from app.database.mongo import get_db
from app.utils.common import oid, serialize

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("")
def list_notifications(user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    rows = list(db[C.NOTIFICATIONS].find({"user_id": user["_id"]}).sort("created_at", DESCENDING).limit(50))
    return {"items": serialize(rows), "unread": db[C.NOTIFICATIONS].count_documents({"user_id": user["_id"], "read": False})}


@router.post("/{notification_id}/read")
def mark_read(notification_id: str, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    db[C.NOTIFICATIONS].update_one({"_id": oid(notification_id, "Notification"), "user_id": user["_id"]}, {"$set": {"read": True}})
    return {"ok": True}


@router.post("/read-all")
def mark_all(user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    db[C.NOTIFICATIONS].update_many({"user_id": user["_id"], "read": False}, {"$set": {"read": True}})
    return {"ok": True}
