"""Document ingestion and hybrid retrieval tests."""
from __future__ import annotations

import pymupdf as fitz
import pytest
from bson import ObjectId

from app.core.errors import ValidationFailed
from app.database import collections as C
from app.rag.extraction import chunk_pages, clean_text, extract_pdf_pages
from app.rag.ingestion import delete_document_data, ingest_document, validate_upload
from app.rag.retriever import HybridRetriever, tokenize
from app.utils.common import utcnow


def make_pdf(pages: list[str]) -> bytes:
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(50, 50, 550, 800), text, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


PAGE1 = ("Gradient descent minimises the cost function by moving parameters opposite to the gradient. "
         "The learning rate controls the step size. Mean squared error is the usual cost for linear regression.")
PAGE2 = ("Decision trees split nodes using Gini impurity or entropy. Pruning reduces overfitting by removing "
         "branches that do not improve validation accuracy.")


def test_pdf_extraction_and_chunking():
    pages = extract_pdf_pages(make_pdf([PAGE1, PAGE2]))
    assert len(pages) == 2 and "Gradient" in pages[0].text
    chunks = chunk_pages(pages, chunk_size=120, overlap=20)
    assert len(chunks) >= 2
    assert {c.page for c in chunks} == {1, 2}


def test_clean_text_dehyphenates_and_drops_page_numbers():
    assert clean_text("learn-\ning rate\n\n12\n\nnext") == "learning rate\n\nnext"


def test_upload_validation():
    assert validate_upload("notes.pdf", make_pdf(["hello world text"])) == "pdf"
    assert validate_upload("notes.md", b"# heading\ntext") == "text"
    with pytest.raises(ValidationFailed):
        validate_upload("evil.exe", b"MZ...")
    with pytest.raises(ValidationFailed):
        validate_upload("fake.pdf", b"not a pdf at all")
    with pytest.raises(ValidationFailed):
        validate_upload("empty.txt", b"")


def _ingest(db, subject_id: str, pages: list[str], title="Notes") -> ObjectId:
    doc_id = db[C.UPLOADED_DOCUMENTS].insert_one({"subject_id": ObjectId(subject_id), "title": title, "status": "processing",
                                                  "uploaded_by": ObjectId(), "created_at": utcnow()}).inserted_id
    ingest_document(db, doc_id, make_pdf(pages), "pdf")
    return doc_id


def test_ingestion_and_hybrid_retrieval_with_citations(db):
    subject = str(ObjectId())
    doc_id = _ingest(db, subject, [PAGE1, PAGE2])
    d = db[C.UPLOADED_DOCUMENTS].find_one({"_id": doc_id})
    assert d["status"] == "ready" and d["chunk_count"] >= 2 and d["page_count"] == 2

    hits = HybridRetriever(db).retrieve(subject, "how does gini impurity split a decision tree", top_k=2)
    assert hits and "Gini" in hits[0].text
    assert hits[0].page == 2 and hits[0].bm25_rank is not None and hits[0].tfidf_rank is not None
    cite = hits[0].citation()
    assert cite["document_title"] == "Notes" and cite["page"] == 2


def test_retrieval_is_subject_scoped_and_delete_removes_chunks(db):
    a, b = str(ObjectId()), str(ObjectId())
    doc_a = _ingest(db, a, [PAGE1])
    assert HybridRetriever(db).retrieve(b, "gradient descent learning rate") == []
    assert HybridRetriever(db).retrieve(a, "gradient descent learning rate")
    delete_document_data(db, doc_a, a)
    assert db[C.DOCUMENT_CHUNKS].count_documents({"document_id": doc_a}) == 0
    assert HybridRetriever(db).retrieve(a, "gradient descent learning rate") == []


def test_failed_ingestion_is_recorded(db):
    doc_id = db[C.UPLOADED_DOCUMENTS].insert_one({"subject_id": ObjectId(), "title": "blank", "status": "processing",
                                                  "uploaded_by": ObjectId(), "created_at": utcnow()}).inserted_id
    ingest_document(db, doc_id, make_pdf([""]), "pdf")
    d = db[C.UPLOADED_DOCUMENTS].find_one({"_id": doc_id})
    assert d["status"] == "failed" and "No extractable text" in d["error"]


def test_tokenize_removes_stopwords():
    assert tokenize("What is the Gini impurity?") == ["gini", "impurity"]


def test_retrieval_survives_restart_from_mongodb_only(db):
    """Nothing but MongoDB is needed: wiping the in-memory index (= a process restart) loses nothing."""
    from app.rag.retriever import bm25_cache
    subject = str(ObjectId())
    _ingest(db, subject, [PAGE1, PAGE2])
    before = [h.chunk_id for h in HybridRetriever(db).retrieve(subject, "gini impurity pruning")]
    bm25_cache.invalidate()  # simulate restart: in-memory index gone
    after = [h.chunk_id for h in HybridRetriever(db).retrieve(subject, "gini impurity pruning")]
    assert before and before == after


def test_off_topic_question_retrieves_nothing(db):
    subject = str(ObjectId())
    _ingest(db, subject, [PAGE1, PAGE2])
    assert HybridRetriever(db).retrieve(subject, "Who won the 2018 football world cup?") == []


def test_stemming_matches_word_forms(db):
    subject = str(ObjectId())
    _ingest(db, subject, [PAGE2])
    hits = HybridRetriever(db).retrieve(subject, "how are branches pruned and nodes splitting")
    assert hits and "Pruning" in hits[0].text
