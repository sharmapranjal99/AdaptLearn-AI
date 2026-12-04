from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.deps import get_current_user, teacher_or_admin
from app.core.config import get_settings
from app.core.errors import ForbiddenError, NotFoundError, ValidationFailed
from app.database import collections as C
from app.database.mongo import get_db
from app.rag.ingestion import delete_document_data, ingest_document, validate_upload
from app.services.access import get_subject, require_subject_manage, require_subject_read, teacher_subject_ids
from app.utils.common import oid, serialize, utcnow

router = APIRouter(prefix="/api/documents", tags=["Documents (RAG)"])
log = logging.getLogger("app.documents")

DOC_TYPES = {"notes", "syllabus", "textbook", "slides", "reference", "other"}


@router.post("/upload", status_code=202)
async def upload(
    background: BackgroundTasks,
    subject_id: str = Form(...),
    title: str = Form("", max_length=200),
    doc_type: str = Form("notes"),
    file: UploadFile = File(...),
    user: dict = Depends(teacher_or_admin),
    db: Database = Depends(get_db),
):
    subject = get_subject(db, subject_id)
    require_subject_manage(user, subject)
    if doc_type not in DOC_TYPES:
        raise ValidationFailed(f"doc_type must be one of {sorted(DOC_TYPES)}")
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    kind = validate_upload(file.filename or "", data)
    safe_name = Path(file.filename or "document").name[:150]
    now = utcnow()
    doc = {"subject_id": subject["_id"], "title": (title or Path(safe_name).stem).strip()[:200], "filename": safe_name,
           "doc_type": doc_type, "file_kind": kind, "size_bytes": len(data), "uploaded_by": user["_id"],
           "status": "processing", "page_count": None, "chunk_count": None, "error": None, "created_at": now}
    doc_id = db[C.UPLOADED_DOCUMENTS].insert_one(doc).inserted_id
    background.add_task(ingest_document, db, doc_id, data, kind)
    doc["_id"] = doc_id
    return serialize(doc)


@router.get("")
def list_documents(subject_id: str | None = None, user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    q: dict = {}
    if subject_id:
        subject = get_subject(db, subject_id)
        require_subject_read(user, subject)
        q["subject_id"] = subject["_id"]
    elif user["role"] == "teacher":
        q["subject_id"] = {"$in": teacher_subject_ids(db, user)}
    elif user["role"] == "student":
        q["subject_id"] = {"$in": user.get("enrolled_subject_ids", [])}
    if user["role"] == "student":
        q["status"] = "ready"
    rows = list(db[C.UPLOADED_DOCUMENTS].find(q).sort("created_at", DESCENDING).limit(500))
    names = {s["_id"]: s["name"] for s in db[C.SUBJECTS].find({"_id": {"$in": list({r["subject_id"] for r in rows})}}, {"name": 1})}
    out = []
    for r in rows:
        item = serialize(r)
        item["subject_name"] = names.get(r["subject_id"])
        if user["role"] == "student":
            item.pop("uploaded_by", None)
        out.append(item)
    return out


@router.delete("/{document_id}")
def delete(document_id: str, user: dict = Depends(teacher_or_admin), db: Database = Depends(get_db)):
    doc = db[C.UPLOADED_DOCUMENTS].find_one({"_id": oid(document_id, "Document")})
    if not doc:
        raise NotFoundError("Document not found")
    subject = get_subject(db, doc["subject_id"])
    if user["role"] != "admin" and doc["uploaded_by"] != user["_id"]:
        require_subject_manage(user, subject)
        if doc["uploaded_by"] != user["_id"]:
            raise ForbiddenError("Only the uploader or an admin can delete this document")
    delete_document_data(db, doc["_id"], str(subject["_id"]))
    db[C.UPLOADED_DOCUMENTS].delete_one({"_id": doc["_id"]})
    return {"deleted": True}
