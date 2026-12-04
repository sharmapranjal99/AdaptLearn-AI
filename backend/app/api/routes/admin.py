from __future__ import annotations

import re
from datetime import timedelta

from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.deps import admin_only, public_user
from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationFailed
from app.database import collections as C
from app.database.mongo import get_db
from app.reinforcement_learning import service as rl
from app.schemas.requests import AdminUserUpdate
from app.utils.common import oid, serialize, utcnow

router = APIRouter(prefix="/api/admin", tags=["Admin"], dependencies=[Depends(admin_only)])


def _health(db: Database) -> dict:
    s = get_settings()
    try:
        db.command("ping")
        mongo = "ok"
    except Exception as exc:  # noqa: BLE001
        mongo = f"error: {exc}"[:200]
    try:  # retrieval index = BM25/TF-IDF built in memory from MongoDB chunks
        indexed_chunks = db[C.DOCUMENT_CHUNKS].count_documents({"status": "ready"})
        retrieval = "ok"
    except Exception as exc:  # noqa: BLE001
        indexed_chunks, retrieval = None, f"error: {exc}"[:200]
    since = utcnow() - timedelta(hours=1)
    recent = db[C.AI_USAGE_LOGS].count_documents({"created_at": {"$gte": since}})
    recent_fail = db[C.AI_USAGE_LOGS].count_documents({"created_at": {"$gte": since}, "success": False})
    return {"mongodb": mongo, "retrieval": retrieval, "indexed_chunks": indexed_chunks,
            "groq_configured": s.groq_configured, "groq_model": s.groq_model,
            "ai_calls_last_hour": recent, "ai_failures_last_hour": recent_fail,
            "documents_processing": db[C.UPLOADED_DOCUMENTS].count_documents({"status": "processing"}),
            "documents_failed": db[C.UPLOADED_DOCUMENTS].count_documents({"status": "failed"}),
            "rl_strategy": s.rl_strategy}


def _ai_stats(db: Database, days: int = 14) -> dict:
    since = utcnow() - timedelta(days=days)
    by_agent = list(db[C.AI_USAGE_LOGS].aggregate([
        {"$group": {"_id": "$agent", "calls": {"$sum": 1}, "failures": {"$sum": {"$cond": ["$success", 0, 1]}},
                    "avg_latency": {"$avg": "$latency_ms"}, "tokens": {"$sum": {"$ifNull": ["$total_tokens", 0]}}}},
        {"$sort": {"calls": -1}}]))
    daily = list(db[C.AI_USAGE_LOGS].aggregate([
        {"$match": {"created_at": {"$gte": since}}},
        {"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d", "date": "$created_at"}}, "calls": {"$sum": 1},
                    "failures": {"$sum": {"$cond": ["$success", 0, 1]}}, "tokens": {"$sum": {"$ifNull": ["$total_tokens", 0]}}}},
        {"$sort": {"_id": 1}}]))
    total = sum(a["calls"] for a in by_agent)
    fails = sum(a["failures"] for a in by_agent)
    return {"total_calls": total, "failures": fails,
            "success_rate": round(100 * (total - fails) / total, 1) if total else None,
            "total_tokens": sum(a["tokens"] for a in by_agent),
            "by_agent": [{"agent": a["_id"], "calls": a["calls"], "failures": a["failures"],
                          "avg_latency_ms": round(a["avg_latency"] or 0), "tokens": a["tokens"]} for a in by_agent],
            "daily": [{"date": d["_id"], "calls": d["calls"], "failures": d["failures"], "tokens": d["tokens"]} for d in daily]}


@router.get("/dashboard")
def admin_dashboard(db: Database = Depends(get_db)):
    users = {r["_id"]: r["n"] for r in db[C.USERS].aggregate([{"$group": {"_id": "$role", "n": {"$sum": 1}}}])}
    docs = {r["_id"]: r["n"] for r in db[C.UPLOADED_DOCUMENTS].aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    since = utcnow() - timedelta(days=14)
    signups = list(db[C.USERS].aggregate([
        {"$match": {"created_at": {"$gte": since}}},
        {"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d", "date": "$created_at"}}, "n": {"$sum": 1}}},
        {"$sort": {"_id": 1}}]))
    stats = rl.policy_stats(db, None)
    return serialize({
        "users": {"total": sum(users.values()), "students": users.get("student", 0), "teachers": users.get("teacher", 0),
                  "admins": users.get("admin", 0), "active": db[C.USERS].count_documents({"is_active": True})},
        "subjects": {"total": db[C.SUBJECTS].count_documents({}), "active": db[C.SUBJECTS].count_documents({"is_active": True})},
        "documents": {"total": sum(docs.values()), "by_status": docs, "chunks": db[C.DOCUMENT_CHUNKS].count_documents({})},
        "learning": {"assessments_completed": db[C.ASSESSMENTS].count_documents({"status": "completed"}),
                     "assignments": db[C.ASSIGNMENTS].count_documents({}), "submissions": db[C.SUBMISSIONS].count_documents({}),
                     "activities_completed": db[C.LEARNING_ACTIVITIES].count_documents({"status": "completed"}),
                     "roadmaps": db[C.LEARNING_ROADMAPS].count_documents({"is_current": True})},
        "rl": {"strategy": stats["strategy"], "feedback_events": stats["total_feedback_events"], "has_learned": stats["has_learned"],
               "actions": [{"label": a["label"], "observed": a["observed"], "avg_reward": a["avg_reward"]} for a in stats["actions"]]},
        "ai": _ai_stats(db),
        "signups": [{"date": s["_id"], "count": s["n"]} for s in signups],
        "health": _health(db),
    })


@router.get("/users")
def users(role: str | None = None, q: str | None = None, db: Database = Depends(get_db)):
    query: dict = {}
    if role:
        query["role"] = role
    if q:
        rx = {"$regex": re.escape(q[:80]), "$options": "i"}
        query["$or"] = [{"email": rx}, {"full_name": rx}]
    return [public_user(u) for u in db[C.USERS].find(query).sort("created_at", DESCENDING).limit(500)]


@router.put("/users/{user_id}")
def update_user(user_id: str, body: AdminUserUpdate, admin: dict = Depends(admin_only), db: Database = Depends(get_db)):
    u = db[C.USERS].find_one({"_id": oid(user_id, "User")})
    if not u:
        raise NotFoundError("User not found")
    if u["_id"] == admin["_id"] and (body.role not in (None, "admin") or body.is_active is False):
        raise ValidationFailed("You cannot demote or deactivate your own account")
    upd = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    if not upd:
        return public_user(u)
    upd["updated_at"] = utcnow()
    db[C.USERS].update_one({"_id": u["_id"]}, {"$set": upd})
    if body.role == "teacher":
        db[C.TEACHERS].update_one({"user_id": u["_id"]}, {"$setOnInsert": {"department": "", "created_at": utcnow()}}, upsert=True)
    return public_user(db[C.USERS].find_one({"_id": u["_id"]}))


@router.get("/ai-usage")
def ai_usage(limit: int = 100, db: Database = Depends(get_db)):
    rows = db[C.AI_USAGE_LOGS].find({}).sort("created_at", DESCENDING).limit(min(limit, 500))
    return {"stats": _ai_stats(db), "recent": serialize(list(rows))}


@router.get("/activity")
def system_activity(db: Database = Depends(get_db)):
    events = []
    for u in db[C.USERS].find({}, {"full_name": 1, "role": 1, "created_at": 1}).sort("created_at", DESCENDING).limit(10):
        events.append({"type": "user_registered", "at": u["created_at"], "text": f"{u['full_name']} registered as {u['role']}"})
    for d in db[C.UPLOADED_DOCUMENTS].find({}, {"title": 1, "status": 1, "created_at": 1}).sort("created_at", DESCENDING).limit(10):
        events.append({"type": "document", "at": d["created_at"], "text": f"Document '{d['title']}' ({d['status']})"})
    for a in db[C.ASSESSMENTS].find({"status": "completed"}, {"title": 1, "completed_at": 1}).sort("completed_at", DESCENDING).limit(10):
        events.append({"type": "assessment", "at": a.get("completed_at"), "text": f"Assessment completed: {a.get('title')}"})
    for i in db[C.RL_INTERACTIONS].find({"status": "completed"}, {"action": 1, "reward": 1, "completed_at": 1}).sort("completed_at", DESCENDING).limit(10):
        events.append({"type": "rl_feedback", "at": i.get("completed_at"), "text": f"RL feedback: {i['action']} reward {i.get('reward')}"})
    events = [e for e in events if e["at"]]
    events.sort(key=lambda e: e["at"], reverse=True)
    return serialize(events[:30])
