"""Database-driven dashboard aggregations (no hard-coded numbers)."""
from __future__ import annotations

from datetime import timedelta

from bson import ObjectId
from pymongo import DESCENDING
from pymongo.database import Database

from app.database import collections as C
from app.reinforcement_learning.actions import ACTION_BY_KEY
from app.utils.common import serialize, utcnow


def roadmap_progress(rm: dict | None) -> dict | None:
    if not rm:
        return None
    items = [i for w in rm.get("weeks", []) for i in w.get("items", [])]
    done = sum(1 for i in items if i.get("status") == "completed")
    nxt = [i for i in items if i.get("status") in ("pending", "in_progress")][:5]
    return {"roadmap_id": str(rm["_id"]), "title": rm.get("title"), "status": rm.get("status"), "version": rm.get("version"),
            "total_items": len(items), "completed_items": done,
            "percent": round(100 * done / len(items), 1) if items else 0.0, "next_items": nxt}


def pending_assignments(db: Database, student: dict) -> list[dict]:
    subs = student.get("enrolled_subject_ids", [])
    q = {"$or": [{"status": "published", "subject_id": {"$in": subs}}, {"status": "personal", "student_id": student["_id"]}]}
    submitted = set(db[C.SUBMISSIONS].distinct("assignment_id", {"student_id": student["_id"]}))
    out = []
    for a in db[C.ASSIGNMENTS].find(q, {"question_ids": 0}).sort("created_at", DESCENDING).limit(50):
        if a["_id"] not in submitted:
            out.append(serialize(a))
    return out


def student_overview(db: Database, student: dict) -> dict:
    sid = student["_id"]
    subjects = list(db[C.SUBJECTS].find({"_id": {"$in": student.get("enrolled_subject_ids", [])}}))
    per_subject = []
    for s in subjects:
        p = db[C.STUDENT_PROFILES].find_one({"student_id": sid, "subject_id": s["_id"]}) or {}
        rm = db[C.LEARNING_ROADMAPS].find_one({"student_id": sid, "subject_id": s["_id"], "is_current": True})
        est = p.get("topic_estimates") or {}
        onboarding = {
            "conversational": db[C.CONVERSATIONAL_ASSESSMENTS].count_documents(
                {"student_id": sid, "subject_id": s["_id"], "mode": "assessment", "status": {"$in": ["completed", "abandoned"]}}),
            "diagnostic": db[C.ASSESSMENTS].count_documents({"student_id": sid, "subject_id": s["_id"], "status": "completed"}),
            "self_assessment": bool(p.get("self_report") or p.get("self_assessment")),
            "academic_records": db[C.ACADEMIC_RECORDS].count_documents({"student_id": sid, "subject_id": s["_id"]}),
            "activities": db[C.LEARNING_ACTIVITIES].count_documents({"student_id": sid, "subject_id": s["_id"], "status": "completed"}),
        }
        status_counts = {"measured": 0, "estimated": 0, "unknown": 0}
        for e in est.values():
            status_counts[e.get("status", "unknown")] = status_counts.get(e.get("status", "unknown"), 0) + 1
        if not est:
            status_counts["unknown"] = len(s.get("topics", []))
        per_subject.append({
            "subject_id": str(s["_id"]), "subject_name": s["name"], "code": s["code"],
            "onboarding": onboarding, "knowledge_status": status_counts, "overall_estimate": p.get("overall_estimate"),
            "overall_mastery": p.get("overall_mastery"), "dimensions": p.get("dimensions"),
            "strengths": p.get("strengths", []), "weaknesses": p.get("weaknesses", []),
            "data_gaps": p.get("data_gaps", ["Take the diagnostic assessment so your knowledge level can be measured."]),
            "evidence_count": p.get("evidence_count", 0),
            "topic_scores": [{"topic_id": k, "name": v["name"], "score": v["score"],
                              "status": (est.get(k) or {}).get("status", "measured" if v["score"] is not None else "unknown"),
                              "estimate": (est.get(k) or {}).get("estimate")}
                             for k, v in (p.get("topic_scores") or {}).items()],
            "roadmap": roadmap_progress(rm),
        })
    masteries = [x["overall_mastery"] for x in per_subject if x["overall_mastery"] is not None]
    rms = [x["roadmap"] for x in per_subject if x["roadmap"]]
    pending_recs = list(db[C.RL_INTERACTIONS].find({"student_id": sid, "status": "recommended"}, {"context_vector": 0})
                        .sort("created_at", DESCENDING).limit(5))
    for r in pending_recs:
        r["action_label"] = ACTION_BY_KEY[r["action"]]["label"]
    recent_assess = list(db[C.ASSESSMENTS].find({"student_id": sid, "status": "completed"},
                                                {"question_ids": 0, "result.items": 0}).sort("completed_at", DESCENDING).limit(5))
    recent_acts = list(db[C.LEARNING_ACTIVITIES].find({"student_id": sid}, {"content": 0, "question_ids": 0, "result.items": 0})
                       .sort("created_at", DESCENDING).limit(8))
    completed_acts = db[C.LEARNING_ACTIVITIES].count_documents({"student_id": sid, "status": "completed"})
    return serialize({
        "overall_mastery": round(sum(masteries) / len(masteries), 1) if masteries else None,
        "roadmap_percent": round(sum(r["percent"] for r in rms) / len(rms), 1) if rms else None,
        "subjects": per_subject,
        "recommendations": pending_recs,
        "pending_assignments": pending_assignments(db, student)[:6],
        "recent_assessments": recent_assess,
        "recent_activities": recent_acts,
        "completed_activities": completed_acts,
        "unread_notifications": db[C.NOTIFICATIONS].count_documents({"user_id": sid, "read": False}),
    })


def student_progress(db: Database, student_id: ObjectId, subject_id: ObjectId | None) -> dict:
    pq: dict = {"student_id": student_id}
    if subject_id:
        pq["subject_id"] = subject_id
    series = []
    for p in db[C.STUDENT_PROFILES].find(pq, {"history": 1, "subject_id": 1}):
        subj = db[C.SUBJECTS].find_one({"_id": p["subject_id"]}, {"name": 1})
        series.append({"subject_id": str(p["subject_id"]), "subject_name": (subj or {}).get("name"),
                       "points": [{"at": h["at"], "overall_mastery": h.get("overall_mastery"), **(h.get("dimensions") or {}),
                                   "topics": h.get("topic_scores", {})} for h in p.get("history", [])]})
    aq: dict = {"student_id": student_id, "status": "completed"}
    if subject_id:
        aq["subject_id"] = subject_id
    assessments = [{"at": a.get("completed_at"), "score": a.get("result", {}).get("overall_score"), "kind": a.get("kind"),
                    "title": a.get("title")} for a in db[C.ASSESSMENTS].find(aq, {"result.overall_score": 1, "completed_at": 1, "kind": 1, "title": 1}).sort("completed_at", 1)]
    sq: dict = {"student_id": student_id}
    if subject_id:
        sq["subject_id"] = subject_id
    submissions = [{"at": s["created_at"], "score": s.get("result", {}).get("overall_score"), "title": s.get("assignment_title")}
                   for s in db[C.SUBMISSIONS].find(sq, {"result.overall_score": 1, "created_at": 1, "assignment_title": 1}).sort("created_at", 1)]
    iq: dict = {"student_id": student_id, "status": "completed"}
    if subject_id:
        iq["subject_id"] = subject_id
    rewards = [{"at": i["completed_at"], "reward": i.get("reward"), "action": i["action"], "topic": i.get("topic_name"),
                "pre": i.get("pre_score"), "post": i.get("post_score"),
                "gain": (i.get("reward_components") or {}).get("learning_gain")}
               for i in db[C.RL_INTERACTIONS].find(iq, {"context_vector": 0}).sort("completed_at", 1)]
    since = utcnow() - timedelta(days=30)
    daily = list(db[C.STUDENT_ANSWERS].aggregate([
        {"$match": {"student_id": student_id, "created_at": {"$gte": since}, **({"subject_id": subject_id} if subject_id else {})}},
        {"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d", "date": "$created_at"}}, "answers": {"$sum": 1},
                    "avg": {"$avg": "$score_ratio"}}},
        {"$sort": {"_id": 1}},
    ]))
    return serialize({"mastery_series": series, "assessments": assessments, "submissions": submissions,
                      "activity_rewards": rewards,
                      "daily_activity": [{"date": d["_id"], "answers": d["answers"], "accuracy": round(100 * (d["avg"] or 0), 1)} for d in daily]})
