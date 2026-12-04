from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.deps import get_current_user, teacher_or_admin
from app.core.errors import ForbiddenError, NotFoundError
from app.database import collections as C
from app.database.mongo import get_db
from app.schemas.requests import RoadmapApproval, TeacherFeedbackCreate
from app.services import dashboard
from app.services.access import get_authorised_student, get_subject, teacher_subject_ids, teaches
from app.services.notifications import notify
from app.utils.common import as_utc, oid, serialize, utcnow

router = APIRouter(prefix="/api/teacher", tags=["Teacher"])
feedback_router = APIRouter(prefix="/api/feedback", tags=["Feedback"])


def _students_in(db: Database, subject_ids: list) -> list[dict]:
    return list(db[C.USERS].find({"role": "student", "enrolled_subject_ids": {"$in": subject_ids}},
                                 {"password_hash": 0}).sort("full_name", 1))


def _support_flags(db: Database, student: dict, profiles: list[dict]) -> list[str]:
    flags = []
    for p in profiles:
        if p.get("overall_mastery") is not None and p["overall_mastery"] < 50:
            flags.append(f"Low mastery ({p['overall_mastery']:.0f}%) in {p.get('subject_name')}")
        if len(p.get("weaknesses", [])) >= 3:
            flags.append(f"{len(p['weaknesses'])} weak areas in {p.get('subject_name')}")
        gap = (p.get("confidence") or {}).get("calibration_gap")
        if gap is not None and gap > 0.25:
            flags.append("Overconfident relative to accuracy")
    last = db[C.STUDENT_ANSWERS].find_one({"student_id": student["_id"]}, sort=[("created_at", DESCENDING)])
    if not last:
        flags.append("Has not taken any assessment")
    elif utcnow() - as_utc(last["created_at"]) > timedelta(days=7):
        flags.append("Inactive for over 7 days")
    return list(dict.fromkeys(flags))


@router.get("/dashboard")
def teacher_dashboard(user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    sids = teacher_subject_ids(db, user)
    subjects = list(db[C.SUBJECTS].find({"_id": {"$in": sids}}))
    students = _students_in(db, sids)
    st_ids = [s["_id"] for s in students]
    profiles = list(db[C.STUDENT_PROFILES].find({"subject_id": {"$in": sids}, "student_id": {"$in": st_ids}}))
    sub_names = {s["_id"]: s["name"] for s in subjects}
    for p in profiles:
        p["subject_name"] = sub_names.get(p["subject_id"])

    performance = []
    for s in subjects:
        ps = [p for p in profiles if p["subject_id"] == s["_id"] and p.get("overall_mastery") is not None]
        dist = {"low": 0, "medium": 0, "high": 0}
        for p in ps:
            m = p["overall_mastery"]
            dist["low" if m < 40 else "medium" if m < 70 else "high"] += 1
        performance.append({"subject_id": str(s["_id"]), "subject_name": s["name"],
                            "students": sum(1 for st in students if s["_id"] in st.get("enrolled_subject_ids", [])),
                            "assessed": len(ps), "avg_mastery": round(sum(p["overall_mastery"] for p in ps) / len(ps), 1) if ps else None,
                            "distribution": dist})

    gaps = []
    for s in subjects:
        for t in s.get("topics", []):
            scores = [((p.get("topic_scores") or {}).get(t["id"]) or {}).get("score") for p in profiles if p["subject_id"] == s["_id"]]
            scores = [x for x in scores if x is not None]
            if scores:
                gaps.append({"subject_name": s["name"], "topic_id": t["id"], "topic_name": t["name"],
                             "avg_score": round(sum(scores) / len(scores), 1), "assessed": len(scores),
                             "struggling": sum(1 for x in scores if x < 50)})
    gaps.sort(key=lambda g: g["avg_score"])

    support = []
    for st in students:
        mine = [p for p in profiles if p["student_id"] == st["_id"]]
        flags = _support_flags(db, st, mine)
        if flags:
            support.append({"student_id": str(st["_id"]), "full_name": st["full_name"], "flags": flags})

    a_rows = list(db[C.ASSIGNMENTS].find({"subject_id": {"$in": sids}, "status": {"$ne": "personal"}}, {"_id": 1, "status": 1}))
    by_status: dict[str, int] = {}
    for a in a_rows:
        by_status[a["status"]] = by_status.get(a["status"], 0) + 1
    sub_stats = list(db[C.SUBMISSIONS].aggregate([
        {"$match": {"assignment_id": {"$in": [a["_id"] for a in a_rows]}}},
        {"$group": {"_id": None, "count": {"$sum": 1}, "avg": {"$avg": "$result.overall_score"}}}]))
    pending = list(db[C.LEARNING_ROADMAPS].find({"subject_id": {"$in": sids}, "is_current": True, "status": "pending_review",
                                                 "student_id": {"$in": st_ids}}, {"weeks": 0}).sort("created_at", 1))
    names = {s["_id"]: s["full_name"] for s in students}
    for r in pending:
        r["student_name"] = names.get(r["student_id"])

    return serialize({
        "totals": {"students": len(students), "subjects": len(subjects),
                   "documents": db[C.UPLOADED_DOCUMENTS].count_documents({"subject_id": {"$in": sids}}),
                   "documents_ready": db[C.UPLOADED_DOCUMENTS].count_documents({"subject_id": {"$in": sids}, "status": "ready"}),
                   "pending_roadmaps": len(pending)},
        "performance": performance, "topic_gaps": gaps[:15], "needs_support": support[:20],
        "assignment_stats": {"by_status": by_status, "submissions": sub_stats[0]["count"] if sub_stats else 0,
                             "avg_score": round(sub_stats[0]["avg"], 1) if sub_stats and sub_stats[0]["avg"] is not None else None},
        "pending_roadmaps": pending,
    })


@router.get("/students")
def students(subject_id: str | None = None, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    sids = teacher_subject_ids(db, user)
    if subject_id:
        s = oid(subject_id, "Subject")
        if s not in sids:
            raise ForbiddenError("You do not teach this subject")
        sids = [s]
    rows = _students_in(db, sids)
    profiles = list(db[C.STUDENT_PROFILES].find({"student_id": {"$in": [r["_id"] for r in rows]}, "subject_id": {"$in": sids}},
                                                {"student_id": 1, "subject_id": 1, "overall_mastery": 1, "weaknesses": 1, "evidence_count": 1}))
    sub_names = {s["_id"]: s["name"] for s in db[C.SUBJECTS].find({"_id": {"$in": sids}}, {"name": 1})}
    out = []
    for r in rows:
        mine = [p for p in profiles if p["student_id"] == r["_id"]]
        masteries = [p["overall_mastery"] for p in mine if p.get("overall_mastery") is not None]
        last = db[C.STUDENT_ANSWERS].find_one({"student_id": r["_id"]}, sort=[("created_at", DESCENDING)], projection={"created_at": 1})
        out.append({
            "id": str(r["_id"]), "full_name": r["full_name"], "email": r["email"],
            "subjects": [sub_names[s] for s in r.get("enrolled_subject_ids", []) if s in sub_names],
            "avg_mastery": round(sum(masteries) / len(masteries), 1) if masteries else None,
            "weaknesses": sorted({w for p in mine for w in p.get("weaknesses", [])}),
            "evidence_count": sum(p.get("evidence_count", 0) for p in mine),
            "last_active": serialize(last["created_at"]) if last else None,
        })
    return out


@router.get("/students/{student_id}")
def student_detail(student_id: str, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    student = get_authorised_student(db, user, student_id)
    allowed = set(teacher_subject_ids(db, user))
    scoped = {**student, "enrolled_subject_ids": [s for s in student.get("enrolled_subject_ids", []) if s in allowed]}
    overview = dashboard.student_overview(db, scoped)
    overview.pop("unread_notifications", None)
    profiles = list(db[C.STUDENT_PROFILES].find({"student_id": student["_id"], "subject_id": {"$in": scoped["enrolled_subject_ids"]}},
                                                {"history": 0}))
    roadmaps = list(db[C.LEARNING_ROADMAPS].find({"student_id": student["_id"], "subject_id": {"$in": scoped["enrolled_subject_ids"]},
                                                  "is_current": True}))
    fb = list(db[C.FEEDBACK].find({"student_id": student["_id"]}).sort("created_at", DESCENDING).limit(20))
    rl_hist = list(db[C.RL_INTERACTIONS].find({"student_id": student["_id"], "subject_id": {"$in": scoped["enrolled_subject_ids"]}},
                                              {"context_vector": 0}).sort("created_at", DESCENDING).limit(20))
    return serialize({"student": {"id": student["_id"], "full_name": student["full_name"], "email": student["email"]},
                      "overview": overview, "profiles": profiles, "roadmaps": roadmaps, "feedback": fb, "rl_history": rl_hist,
                      "progress": dashboard.student_progress(db, student["_id"], None) if user["role"] == "admin" else None})


@router.post("/feedback", status_code=201)
def give_feedback(body: TeacherFeedbackCreate, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    student = get_authorised_student(db, user, body.student_id)
    subject_id = None
    if body.subject_id:
        subject = get_subject(db, body.subject_id)
        if not teaches(user, subject):
            raise ForbiddenError("You do not teach this subject")
        subject_id = subject["_id"]
    doc = {"student_id": student["_id"], "teacher_id": user["_id"], "teacher_name": user["full_name"], "subject_id": subject_id,
           "message": body.message.strip(), "related_type": body.related_type,
           "related_id": oid(body.related_id, "Related item") if body.related_id else None, "read": False, "created_at": utcnow()}
    doc["_id"] = db[C.FEEDBACK].insert_one(doc).inserted_id
    notify(db, student["_id"], f"Feedback from {user['full_name']}", body.message[:200], kind="feedback", link="/student/feedback")
    return serialize(doc)


@router.put("/roadmap/{student_id}/approve")
def approve_roadmap(student_id: str, body: RoadmapApproval, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    student = get_authorised_student(db, user, student_id)
    subject = get_subject(db, body.subject_id)
    if not teaches(user, subject):
        raise ForbiddenError("You do not teach this subject")
    rm = db[C.LEARNING_ROADMAPS].find_one({"student_id": student["_id"], "subject_id": subject["_id"], "is_current": True})
    if not rm:
        raise NotFoundError("This student has no current roadmap for the subject")
    status = "approved" if body.decision == "approve" else "changes_requested"
    review = {"by": user["_id"], "by_name": user["full_name"], "decision": body.decision, "comment": body.comment, "at": utcnow()}
    db[C.LEARNING_ROADMAPS].update_one({"_id": rm["_id"]}, {"$set": {"status": status, "review": review, "updated_at": utcnow()}})
    if body.comment:
        db[C.FEEDBACK].insert_one({"student_id": student["_id"], "teacher_id": user["_id"], "teacher_name": user["full_name"],
                                   "subject_id": subject["_id"], "message": body.comment, "related_type": "roadmap",
                                   "related_id": rm["_id"], "read": False, "created_at": utcnow()})
    title = "Roadmap approved" if status == "approved" else "Roadmap changes requested"
    notify(db, student["_id"], title, f"{subject['name']}: {body.comment or title}", kind="success" if status == "approved" else "action",
           link="/student/roadmap")
    return serialize(db[C.LEARNING_ROADMAPS].find_one({"_id": rm["_id"]}))


@feedback_router.get("")
def list_feedback(user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    q = {"student_id": user["_id"]} if user["role"] == "student" else {"teacher_id": user["_id"]}
    rows = list(db[C.FEEDBACK].find(q).sort("created_at", DESCENDING).limit(100))
    subj = {s["_id"]: s["name"] for s in db[C.SUBJECTS].find({}, {"name": 1})}
    names = {u["_id"]: u["full_name"] for u in db[C.USERS].find({"_id": {"$in": [r["student_id"] for r in rows]}}, {"full_name": 1})}
    out = []
    for r in rows:
        item = serialize(r)
        item["subject_name"] = subj.get(r.get("subject_id"))
        item["student_name"] = names.get(r["student_id"])
        out.append(item)
    if user["role"] == "student":
        db[C.FEEDBACK].update_many({"student_id": user["_id"], "read": False}, {"$set": {"read": True}})
    return out


@router.get("/insights")
def insights(subject_id: str | None = None, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    """Assessment-method and RL analytics, scoped at query level to the caller's subjects and their enrolled students."""
    from collections import defaultdict

    from app.models.domain import EVIDENCE_SOURCES, METHOD_LABELS, evidence_source, method_group
    from app.reinforcement_learning import service as rl

    sids = teacher_subject_ids(db, user)
    if subject_id:
        s = oid(subject_id, "Subject")
        if s not in sids:
            raise ForbiddenError("You do not teach this subject")
        sids = [s]
    students = _students_in(db, sids)
    st_ids = [s["_id"] for s in students]
    names = {s["_id"]: s["full_name"] for s in students}
    scope = {"subject_id": {"$in": sids}, "student_id": {"$in": st_ids}}

    # ---- measured evidence by assessment method / source
    methods = defaultdict(lambda: {"answers": 0, "sum": 0.0, "students": set()})
    sources = defaultdict(lambda: {"answers": 0, "sum": 0.0, "events": set()})
    per_student_methods = defaultdict(lambda: defaultdict(int))
    for a in db[C.STUDENT_ANSWERS].find(scope, {"source": 1, "event_type": 1, "question_type": 1, "score_ratio": 1,
                                                "student_id": 1, "event_id": 1}):
        m, src = method_group(a), evidence_source(a)
        methods[m]["answers"] += 1
        methods[m]["sum"] += a["score_ratio"]
        methods[m]["students"].add(a["student_id"])
        sources[src]["answers"] += 1
        sources[src]["sum"] += a["score_ratio"]
        sources[src]["events"].add(a.get("event_id"))
        per_student_methods[a["student_id"]][m] += 1
    method_rows = [{"method": k, "label": METHOD_LABELS[k], "answers": v["answers"], "students": len(v["students"]),
                    "avg_score": round(100 * v["sum"] / v["answers"], 1)} for k, v in methods.items()]
    source_rows = [{"source": k, "label": EVIDENCE_SOURCES.get(k, k), "answers": v["answers"], "events": len(v["events"]),
                    "avg_score": round(100 * v["sum"] / v["answers"], 1)} for k, v in sources.items()]

    # ---- initial vs current measured knowledge, self-reported vs measured, knowledge status
    topic_agg = defaultdict(lambda: {"initial": [], "current": [], "prior": [], "measured_n": 0, "estimated_n": 0,
                                     "unknown_n": 0, "name": ""})
    student_rows = []
    for p in db[C.STUDENT_PROFILES].find(scope):
        firsts, currents = [], []
        for tid, ts in (p.get("topic_scores") or {}).items():
            agg = topic_agg[(str(p["subject_id"]), tid)]
            agg["name"] = ts.get("name", tid)
            e = (p.get("topic_estimates") or {}).get(tid) or {}
            status = e.get("status") or ("measured" if ts.get("score") is not None else "unknown")
            agg[f"{status}_n"] += 1
            if ts.get("score") is not None:
                first = ts.get("first_score", (ts.get("history") or [{}])[0].get("score"))
                if first is not None:
                    agg["initial"].append(first)
                    firsts.append(first)
                agg["current"].append(ts["score"])
                currents.append(ts["score"])
            if (e.get("prior") or {}).get("score") is not None:
                agg["prior"].append(e["prior"]["score"])
        outcomes = list(db[C.RL_INTERACTIONS].find({"student_id": p["student_id"], "subject_id": p["subject_id"],
                                                    "status": "completed"}, {"reward": 1, "reward_valid": 1}))
        valid = [o["reward"] for o in outcomes if o.get("reward_valid") is not False and o.get("reward") is not None]
        student_rows.append({
            "student_id": str(p["student_id"]), "full_name": names.get(p["student_id"]), "subject_id": str(p["subject_id"]),
            "initial_mastery": round(sum(firsts) / len(firsts), 1) if firsts else None,
            "current_mastery": p.get("overall_mastery"), "estimated_only": p.get("overall_mastery") is None and p.get("overall_estimate") is not None,
            "evidence_by_method": dict(per_student_methods.get(p["student_id"], {})),
            "rl_outcomes": len(outcomes), "rl_valid_outcomes": len(valid),
            "avg_reward": round(sum(valid) / len(valid), 3) if valid else None,
        })
    mean = lambda xs: round(sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    topic_rows = [{"topic_id": tid, "topic_name": v["name"], "students_measured": len(v["current"]),
                   "avg_initial": mean(v["initial"]), "avg_current": mean(v["current"]),
                   "avg_improvement": (round(mean(v["current"]) - mean(v["initial"]), 1) if v["initial"] and v["current"] else None),
                   "avg_self_reported_prior": mean(v["prior"]), "students_with_prior": len(v["prior"]),
                   "status": {"measured": v["measured_n"], "estimated": v["estimated_n"], "unknown": v["unknown_n"]}}
                  for (_, tid), v in topic_agg.items()]
    topic_rows.sort(key=lambda r: (r["avg_current"] is None, r["avg_current"] or 0))

    stats = rl.policy_stats(db, None, match_extra=scope)
    gains = [a["avg_learning_gain"] for a in stats["actions"] if a["avg_learning_gain"] is not None]
    conv = list(db[C.CONVERSATIONAL_ASSESSMENTS].aggregate([
        {"$match": scope}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]))
    return serialize({
        "scope": {"subjects": len(sids), "students": len(st_ids)},
        "methods": sorted(method_rows, key=lambda r: -r["answers"]),
        "sources": sorted(source_rows, key=lambda r: -r["answers"]),
        "topics": topic_rows,
        "students": sorted(student_rows, key=lambda r: (r["full_name"] or "")),
        "conversational_sessions": {r["_id"]: r["n"] for r in conv},
        "rl": stats,
        "rl_avg_learning_gain": round(sum(gains) / len(gains), 4) if gains else None,
        "notes": {
            "measured": "Measured = graded responses from any assessment method.",
            "self_reported": "Self-reported priors come from student self-assessment and academic records; they are "
                             "low-weight starting estimates, never measured mastery.",
            "policy": "Policy version and policy updates describe the shared global policy; outcome analytics are limited "
                      "to your students and subjects.",
        },
    })
