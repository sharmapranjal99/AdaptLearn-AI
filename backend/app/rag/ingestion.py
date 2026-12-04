"""Document ingestion: upload validation -> extract -> clean -> chunk -> store in MongoDB.

Chunk text is stored in MongoDB (`document_chunks`) and is the only retrieval data: the BM25 and
TF-IDF indexes are rebuilt from it in memory on demand, so everything survives restarts without a
disk, vector database or embedding model. The original file is not kept (only its text is needed).
Status transitions: processing -> ready | failed.
"""
from __future__ import annotations

import logging
from pathlib import Path

from bson import ObjectId
from pymongo.database import Database

from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.database import collections as C
from app.rag.extraction import chunk_pages, extract_pdf_pages, extract_text_pages
from app.rag.retriever import bm25_cache
from app.utils.common import utcnow

log = logging.getLogger("app.rag.ingestion")

ALLOWED_EXTENSIONS = {".pdf": "pdf", ".txt": "text", ".md": "text"}


def validate_upload(filename: str, data: bytes) -> str:
    """Returns the file kind ('pdf' | 'text') or raises ValidationFailed."""
    s = get_settings()
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationFailed("Only PDF, TXT and MD files are supported")
    if not data:
        raise ValidationFailed("The uploaded file is empty")
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"File exceeds the {s.max_upload_mb} MB limit")
    kind = ALLOWED_EXTENSIONS[ext]
    if kind == "pdf" and not data[:5] == b"%PDF-":
        raise ValidationFailed("File content is not a valid PDF")
    if kind == "text":
        try:
            data[:4096].decode("utf-8")
        except UnicodeDecodeError:
            raise ValidationFailed("Text files must be UTF-8 encoded") from None
    return kind


def ingest_document(db: Database, document_id: ObjectId, data: bytes, kind: str) -> None:
    s = get_settings()
    doc = db[C.UPLOADED_DOCUMENTS].find_one({"_id": document_id})
    if not doc:
        return
    subject_id = str(doc["subject_id"])
    try:
        pages = extract_pdf_pages(data) if kind == "pdf" else extract_text_pages(data)
        chunks = chunk_pages(pages, s.chunk_size, s.chunk_overlap)
        if not chunks:
            raise ValueError("No extractable text found (scanned/image-only PDFs need OCR first)")

        ids = [f"{document_id}:{c.index}" for c in chunks]
        now = utcnow()
        db[C.DOCUMENT_CHUNKS].insert_many(
            [
                {
                    "chunk_id": cid, "document_id": document_id, "subject_id": subject_id, "document_title": doc["title"],
                    "page": c.page, "chunk_index": c.index, "text": c.text, "status": "ready", "created_at": now,
                }
                for cid, c in zip(ids, chunks)
            ]
        )
        db[C.UPLOADED_DOCUMENTS].update_one(
            {"_id": document_id},
            {"$set": {"status": "ready", "page_count": len(pages), "chunk_count": len(chunks), "processed_at": now, "error": None}},
        )
        bm25_cache.invalidate(subject_id)
        log.info("Ingested document %s: %d pages, %d chunks", document_id, len(pages), len(chunks))
    except Exception as exc:  # noqa: BLE001 - record failure on the document
        log.exception("Ingestion failed for %s", document_id)
        db[C.UPLOADED_DOCUMENTS].update_one(
            {"_id": document_id}, {"$set": {"status": "failed", "error": str(exc)[:500], "processed_at": utcnow()}}
        )


def delete_document_data(db: Database, document_id: ObjectId, subject_id: str) -> None:
    db[C.DOCUMENT_CHUNKS].delete_many({"document_id": document_id})
    bm25_cache.invalidate(str(subject_id))
