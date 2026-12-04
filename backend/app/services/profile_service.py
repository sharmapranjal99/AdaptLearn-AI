"""Multi-dimensional student profiling from *evidence*.

Three kinds of knowledge are kept strictly separate:

* **measured**  - computed deterministically from graded student responses
                  (`student_answers`, every assessment method). Never produced by the LLM.
* **estimated** - a low-weight *prior* from self-reports and academic records, used only
                  while measured evidence is missing or thin (cold start, difficulty choice,
                  curriculum planning). It is never shown or stored as measured mastery.
* **unknown**   - neither exists. Reported as `None` / "Unknown", never as an arbitrary score.

`topic_scores[t].score` (and `overall_mastery`) stay *measured only* - RL pre-scores,
learning gain and dashboards depend on that. `topic_estimates[t]` adds the prior and a
blended estimate whose prior weight is quickly outweighed by measured evidence.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from bson import ObjectId
from pymongo.database import Database

from app.database import collections as C
from app.models.domain import DIMENSIONS, answer_dimension, evidence_source, method_group
from app.utils.common import as_utc, utcnow

EMA_ALPHA = 0.5  # weight of the newest assessment event in a topic score
SELF_REPORTED_FIELDS = ("learning_goals", "daily_study_minutes", "self_assessment", "prior_academic", "self_report")

# ---- prior weights, in "equivalent graded answers". A measured answer weighs 1.0, so a
# topic's measured evidence dominates after a handful of answers.
W_SELF_TOPIC_RATING = 1.0
W_SELF_STRUGGLING = 0.75
W_SELF_STUDIED = 0.5
W_SELF_FAMILIARITY = 0.25  # subject-wide, so deliberately weak per topic
W_RECORD = {  # (verified, topic-specific) -> weight
    (True, True): 3.0, (False, True): 1.5,
    (True, False): 1.0, (False, False): 0.5,
}
MAX_PRIOR_WEIGHT = 4.0
STRUGGLING_PRIOR, STUDIED_PRIOR, COMPLETED_TOPIC_PRIOR = 25.0, 55.0, 60.0


def get_profile(db: Database, student_id: ObjectId, subject_id: ObjectId) -> dict | None:
    return db[C.STUDENT_PROFILES].find_one({"student_id": student_id, "subject_id": subject_id})


def ensure_profile(db: Database, student_id: ObjectId, subject: dict) -> dict:
    existing = get_profile(db, student_id, subject["_id"])
    if existing and "topic_estimates" in existing:
        return existing
    return recompute_profile(db, student_id, subject)  # also upgrades profiles created before priors existed


def update_self_reported(db: Database, student_id: ObjectId, subject: dict, fields: dict) -> dict:
    valid_topics = {t["id"] for t in subject.get("topics", [])}
    if fields.get("self_assessment") is not None:
        fields["self_assessment"] = {k: int(v) for k, v in fields["self_assessment"].items() if k in valid_topics}
    if fields.get("self_report") is not None:
        sr = dict(fields["self_report"])
        for key in ("studied_topics", "struggling_topics"):
            sr[key] = [t for t in sr.get(key) or [] if t in valid_topics]
        sr["source"] = "self_reported"
        sr["updated_at"] = utcnow()
        fields["self_report"] = sr
    update = {k: v for k, v in fields.items() if k in SELF_REPORTED_FIELDS and v is not None}
    if "prior_academic" in update:
        update["prior_academic"] = {**update["prior_academic"], "source": "self_reported", "updated_at": utcnow()}
    db[C.STUDENT_PROFILES].update_one(
        {"student_id": student_id, "subject_id": subject["_id"]},
        {"$set": {**update, "updated_at": utcnow()}, "$setOnInsert": {"created_at": utcnow()}},
        upsert=True,
    )
    return recompute_profile(db, student_id, subject)


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


# ======================================================================== priors
def compute_priors(db: Database, student_id: ObjectId, subject: dict, existing: dict) -> dict[str, dict]:
    """Per-topic low-weight priors from self-reports and academic records (never measured evidence)."""
    topic_ids = [t["id"] for t in subject.get("topics", [])]
    contrib: dict[str, list[dict]] = defaultdict(list)

    def add(tids, score, weight, kind, label, verified=False):
        if score is None or weight <= 0:
            return
        for tid in tids:
            contrib[tid].append({"kind": kind, "label": label, "score": round(float(score), 1),
                                 "weight": weight, "verified": verified})

    for tid, rating in (existing.get("self_assessment") or {}).items():
        if tid in topic_ids:
            add([tid], (int(rating) - 1) * 25, W_SELF_TOPIC_RATING, "self_rating", f"Self-rating {rating}/5")
    sr = existing.get("self_report") or {}
    add([t for t in sr.get("struggling_topics") or [] if t in topic_ids], STRUGGLING_PRIOR, W_SELF_STRUGGLING,
        "self_struggling", "Reported struggling with this topic")
    add([t for t in sr.get("studied_topics") or [] if t in topic_ids and t not in (sr.get("struggling_topics") or [])],
        STUDIED_PRIOR, W_SELF_STUDIED, "self_studied", "Reported having studied this topic")
    if sr.get("familiarity"):
        add(topic_ids, (int(sr["familiarity"]) - 1) * 25, W_SELF_FAMILIARITY, "self_familiarity",
            f"Subject familiarity {sr['familiarity']}/5")
    legacy = existing.get("prior_academic") or {}
    if legacy.get("grade_percent") is not None:
        add(topic_ids, legacy["grade_percent"], W_RECORD[(False, False)], "academic_record",
            "Previous subject grade (self-reported)")

    for rec in db[C.ACADEMIC_RECORDS].find({"student_id": student_id, "subject_id": subject["_id"]}):
        verified = bool(rec.get("verified"))
        rec_topics = [t for t in rec.get("topic_ids") or [] if t in topic_ids]
        specific = bool(rec_topics)
        score = rec.get("score_percent")
        if rec.get("kind") == "completed_topic" and score is None:
            score = COMPLETED_TOPIC_PRIOR
        label = f"{rec.get('title') or rec.get('kind')} ({'verified by teacher' if verified else 'self-reported'})"
        add(rec_topics if specific else topic_ids, score, W_RECORD[(verified, specific)], "academic_record", label, verified)

    priors = {}
    for tid, items in contrib.items():
        w = sum(i["weight"] for i in items)
        priors[tid] = {"score": round(sum(i["score"] * i["weight"] for i in items) / w, 1),
                       "weight": round(min(w, MAX_PRIOR_WEIGHT), 2),
                       "has_verified": any(i["verified"] for i in items), "sources": items}
    return priors


def blend(measured: float | None, n_measured: int, prior: dict | None) -> tuple[float | None, str]:
    """Return (estimate, status). Measured evidence outweighs the prior as it accumulates."""
    if measured is not None:
        if prior:
            pw = prior["weight"]
            return round((pw * prior["score"] + n_measured * measured) / (pw + n_measured), 1), "measured"
        return measured, "measured"
    if prior:
        return prior["score"], "estimated"
    return None, "unknown"


# ======================================================================== profile
def recompute_profile(db: Database, student_id: ObjectId, subject: dict) -> dict:
    subject_id = subject["_id"]
    existing = get_profile(db, student_id, subject_id) or {}
    answers = list(db[C.STUDENT_ANSWERS].find({"student_id": student_id, "subject_id": subject_id}).sort("created_at", 1))
    topics = {t["id"]: t["name"] for t in subject.get("topics", [])}

    # ---- measured topic scores: per evaluation event, then EMA over events (recent weighted more)
    events: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    event_time: dict[str, object] = {}
    event_source: dict[str, str] = {}
    for a in answers:
        ev = str(a.get("event_id"))
        events[a["topic_id"]][ev].append(a["score_ratio"])
        event_time[ev] = a["created_at"]
        event_source[ev] = evidence_source(a)
    topic_scores = {}
    for tid, name in topics.items():
        evs = events.get(tid)
        if not evs:
            topic_scores[tid] = {"name": name, "score": None, "evidence_count": 0, "event_count": 0,
                                 "last_assessed_at": None, "history": []}
            continue
        ordered = sorted(evs.items(), key=lambda kv: as_utc(event_time[kv[0]]))
        ema, hist = None, []
        for ev, ratios in ordered:
            s = 100.0 * sum(ratios) / len(ratios)
            ema = s if ema is None else EMA_ALPHA * s + (1 - EMA_ALPHA) * ema
            hist.append({"at": event_time[ev], "score": round(s, 1), "source": event_source[ev]})
        topic_scores[tid] = {
            "name": name, "score": round(ema, 1), "evidence_count": sum(len(r) for r in evs.values()),
            "event_count": len(evs),  # distinct evidence events: one diagnostic/session/activity counts once
            "first_score": hist[0]["score"], "last_assessed_at": event_time[ordered[-1][0]], "history": hist[-20:],
        }

    # ---- measured dimensions (most recent 40 answers per dimension, all methods)
    by_dim: dict[str, list[float]] = defaultdict(list)
    for a in answers:
        by_dim[answer_dimension(a)].append(a["score_ratio"])
    dims = {}
    for d in DIMENSIONS:
        vals = by_dim.get(d, [])[-40:]
        dims[d] = round(100 * sum(vals) / len(vals), 1) if vals else None

    # ---- learning consistency: active days in the last 14 days, among days since first activity
    activity_dates = {as_utc(a["created_at"]).date() for a in answers}
    for act in db[C.LEARNING_ACTIVITIES].find({"student_id": student_id, "subject_id": subject_id, "status": "completed"}, {"completed_at": 1}):
        if act.get("completed_at"):
            activity_dates.add(as_utc(act["completed_at"]).date())
    if len(activity_dates) >= 2:
        today = utcnow().date()
        first = min(activity_dates)
        window = min(14, (today - first).days + 1)
        recent = {d for d in activity_dates if d >= today - timedelta(days=window - 1)}
        dims["learning_consistency"] = round(100 * len(recent) / max(window, 1), 1)
    else:
        dims["learning_consistency"] = None

    # ---- confidence & calibration (confidence is never treated as knowledge)
    conf_pairs = [(a["confidence"], a["score_ratio"]) for a in answers if a.get("confidence")]
    conf_avg = _mean([c for c, _ in conf_pairs])
    calibration_gap = None
    if conf_pairs:
        calibration_gap = round(_mean([(c - 1) / 4 for c, _ in conf_pairs]) - _mean([r for _, r in conf_pairs]), 3)
    overconfident = [a for a in answers if (a.get("confidence") or 0) >= 4 and a["score_ratio"] < 0.5]

    # ---- strengths / weaknesses (measured only, need enough evidence)
    strengths, weaknesses = [], []
    for tid, ts in topic_scores.items():
        if ts["score"] is None:
            continue
        if ts["score"] >= 70 and ts["evidence_count"] >= 3:
            strengths.append(ts["name"])
        elif ts["score"] < 50 and ts["evidence_count"] >= 2:
            weaknesses.append(ts["name"])
    dim_labels = {"theoretical_knowledge": "Theoretical knowledge", "conceptual_understanding": "Conceptual understanding",
                  "practical_skills": "Practical skills"}
    for d, label in dim_labels.items():
        if dims.get(d) is not None and len(by_dim.get(d, [])) >= 3:
            if dims[d] >= 70:
                strengths.append(label)
            elif dims[d] < 50:
                weaknesses.append(label)

    misconceptions, weak_prereqs = [], []
    for a in reversed(answers):
        m = (a.get("misconception") or "").strip()
        if m and m not in misconceptions and len(misconceptions) < 10:
            misconceptions.append(m)
        p = (a.get("weak_prerequisite") or "").strip()
        if p and p not in weak_prereqs and len(weak_prereqs) < 10:
            weak_prereqs.append(p)

    # ---- priors (self-report + academic records) and blended estimates
    priors = compute_priors(db, student_id, subject, existing)
    topic_estimates = {}
    for tid, name in topics.items():
        ts = topic_scores[tid]
        est, status = blend(ts["score"], ts["evidence_count"], priors.get(tid))
        topic_estimates[tid] = {
            "name": name, "status": status, "measured": ts["score"], "evidence_count": ts["evidence_count"],
            "event_count": ts["event_count"], "prior": priors.get(tid), "estimate": est,
            "reliability": "none" if status == "unknown" else "low (self-reported/records only)" if status == "estimated"
            else "moderate" if ts["evidence_count"] < 4 else "high",
        }

    # ---- evidence provenance
    evidence_by_source: dict[str, int] = defaultdict(int)
    evidence_by_method: dict[str, dict] = defaultdict(lambda: {"answers": 0, "ratio_sum": 0.0})
    for a in answers:
        evidence_by_source[evidence_source(a)] += 1
        m = evidence_by_method[method_group(a)]
        m["answers"] += 1
        m["ratio_sum"] += a["score_ratio"]
    method_summary = {k: {"answers": v["answers"], "avg_score": round(100 * v["ratio_sum"] / v["answers"], 1)}
                      for k, v in evidence_by_method.items()}

    self_assessment = existing.get("self_assessment") or {}
    self_vs_measured = []
    for tid, rating in self_assessment.items():
        measured = topic_scores.get(tid, {}).get("score")
        self_vs_measured.append({"topic_id": tid, "topic": topics.get(tid, tid), "self_rating": rating,
                                 "self_estimate": (rating - 1) * 25, "measured": measured})

    known = [ts["score"] for ts in topic_scores.values() if ts["score"] is not None]
    overall = round(sum(known) / len(known), 1) if known else None
    est_known = [e["estimate"] for e in topic_estimates.values() if e["estimate"] is not None]
    overall_estimate = round(sum(est_known) / len(est_known), 1) if est_known else None

    gaps = []
    if not answers:
        gaps.append("No measured evidence yet. Choose any way to show what you know: a short AI conversation, "
                    "a practical task, a diagnostic, or just start learning - activities collect evidence as you go.")
    estimated_only = [e["name"] for e in topic_estimates.values() if e["status"] == "estimated"]
    if estimated_only:
        gaps.append(f"Estimated from self-report/records only (not yet measured): {', '.join(estimated_only[:6])}.")
    untested = [e["name"] for e in topic_estimates.values() if e["status"] == "unknown"]
    if answers and untested:
        gaps.append(f"No evidence yet for: {', '.join(untested[:6])}.")
    if dims["practical_skills"] is None:
        gaps.append("Practical skills unknown - answer a problem-solving, scenario or coding question (diagnostic, assignment or activity).")
    if not existing.get("learning_goals"):
        gaps.append("Add your learning goals.")
    if not existing.get("daily_study_minutes"):
        gaps.append("Set your available daily study time.")
    if not self_assessment and not existing.get("self_report"):
        gaps.append("Complete the self-assessment (optional; used only as a low-weight starting estimate).")
    if not conf_pairs:
        gaps.append("No confidence ratings recorded yet.")

    now = utcnow()
    profile_fields = {
        "dimensions": dims,
        "overall_mastery": overall,
        "overall_estimate": overall_estimate,
        "topic_scores": topic_scores,
        "topic_estimates": topic_estimates,
        "evidence_by_source": dict(evidence_by_source),
        "evidence_by_method": method_summary,
        "confidence": {"average": round(conf_avg, 2) if conf_avg is not None else None, "calibration_gap": calibration_gap,
                       "overconfident_errors": len(overconfident), "ratings_count": len(conf_pairs)},
        "strengths": strengths,
        "weaknesses": weaknesses,
        "misconceptions": misconceptions,
        "weak_prerequisites": weak_prereqs,
        "self_vs_measured": self_vs_measured,
        "evidence_count": len(answers),
        "data_gaps": gaps,
        "updated_at": now,
    }
    snapshot = {"at": now, "overall_mastery": overall, "dimensions": dims,
                "topic_scores": {k: v["score"] for k, v in topic_scores.items()}}
    db[C.STUDENT_PROFILES].update_one(
        {"student_id": student_id, "subject_id": subject_id},
        {"$set": profile_fields, "$setOnInsert": {"created_at": now},
         "$push": {"history": {"$each": [snapshot], "$slice": -60}}},
        upsert=True,
    )
    return get_profile(db, student_id, subject_id)


def topic_estimate(profile: dict | None, topic_id: str) -> float | None:
    """Best available difficulty/planning estimate for a topic (measured, else prior); None if unknown."""
    e = ((profile or {}).get("topic_estimates") or {}).get(topic_id) or {}
    if e.get("estimate") is not None:
        return e["estimate"]
    return (((profile or {}).get("topic_scores") or {}).get(topic_id) or {}).get("score")
