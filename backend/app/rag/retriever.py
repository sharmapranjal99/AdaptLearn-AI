"""Lightweight hybrid retrieval over MongoDB-stored chunks (free-tier friendly, no ML models).

    BM25+ keyword ranking  +  TF-IDF cosine ranking  ->  Reciprocal Rank Fusion   (one compact inverted index)
                         ->  query-coverage rerank  ->  relevance gate

* All chunk text lives in MongoDB (`document_chunks`), so retrieval data survives restarts
  and needs no disk, no vector database and no embedding model (~0 MB of model RAM).
* Both rankers are pure Python/NumPy and are built per subject on first use, then cached in
  memory and invalidated when a document is added or removed.
* A light suffix-stripping stemmer makes "errors"/"error", "splitting"/"split" match.
* The relevance gate drops passages that share too little vocabulary with the question, so
  off-topic questions retrieve nothing and the agents say the material does not cover them.

Retrieval is always scoped to a single subject; callers enforce enrolment/ownership.
"""
from __future__ import annotations

import logging
import math
import re
import threading
from array import array
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
from pymongo.database import Database

from app.database import collections as C

log = logging.getLogger("app.rag.retriever")

STOPWORDS = set(
    "a an the and or of to in on for with is are was were be been by as at it its this that these those from "
    "into than then there their what which who whom how why when where do does did can could should would "
    "will shall may might must not no yes i you he she we they me my your our us them".split()
)
MIN_COVERAGE = 0.34  # share of distinct query terms a passage must contain to be considered relevant


def _stem(tok: str) -> str:
    for suf, rep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if len(tok) > len(suf) + 2 and tok.endswith(suf):
            return tok[: -len(suf)] + rep
    return tok


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS and len(t) > 1]


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    document_title: str
    page: int
    text: str
    bm25_rank: int | None = None
    tfidf_rank: int | None = None
    rrf_score: float = 0.0
    coverage: float = 0.0
    extra: dict = field(default_factory=dict)

    def citation(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "document_title": self.document_title,
            "page": self.page,
            "excerpt": self.text[:280],
        }


BM25_K1, BM25_B, BM25_DELTA = 1.5, 0.75, 1.0  # BM25+ (delta keeps rare-term IDF useful in small corpora)


@dataclass
class _SubjectIndex:
    """Compact inverted index: term -> (chunk positions, term frequencies) as NumPy arrays.
    Chunk text is NOT held in memory; the top results are fetched from MongoDB by chunk_id."""
    chunk_ids: list[str]
    postings: dict[str, tuple[np.ndarray, np.ndarray]]  # term -> (int32 positions, float32 tf)
    doc_len: np.ndarray  # float32 tokens per chunk
    tfidf_norm: np.ndarray  # float32 L2 norm of each chunk's TF-IDF vector
    idf_tfidf: dict[str, float]
    idf_bm25: dict[str, float]

    @property
    def size(self) -> int:
        return len(self.chunk_ids)


def _build_index(rows) -> _SubjectIndex:
    """`rows` is an iterable of {chunk_id, text}; streamed so peak memory stays near the final index size."""
    chunk_ids: list[str] = []
    lens = array("f")
    post_pos: dict[str, array] = {}
    post_tf: dict[str, array] = {}
    for i, r in enumerate(rows):
        toks = tokenize(r["text"])
        chunk_ids.append(r["chunk_id"])
        lens.append(float(len(toks)))
        for t, c in Counter(toks).items():
            if t not in post_pos:
                post_pos[t], post_tf[t] = array("i"), array("f")
            post_pos[t].append(i)
            post_tf[t].append(float(c))
    n = len(chunk_ids)
    postings, idf_t, idf_b = {}, {}, {}
    sq_norm = np.zeros(n, dtype=np.float64)
    for t in list(post_pos):
        pos = np.frombuffer(post_pos.pop(t), dtype=np.int32)
        tf = np.frombuffer(post_tf.pop(t), dtype=np.float32)
        df = len(pos)
        idf_t[t] = math.log((n + 1) / (df + 1)) + 1.0
        idf_b[t] = math.log((n + 1) / df)  # BM25+ idf, always > 0
        w = (1.0 + np.log(tf)) * idf_t[t]
        np.add.at(sq_norm, pos, w.astype(np.float64) ** 2)
        postings[t] = (pos, tf)
    norm = np.sqrt(sq_norm).astype(np.float32)
    norm[norm == 0] = 1.0
    return _SubjectIndex(chunk_ids, postings, np.frombuffer(lens, dtype=np.float32) if n else np.zeros(0, np.float32),
                         norm, idf_t, idf_b)


class _IndexCache:
    def __init__(self) -> None:
        self._data: dict[str, _SubjectIndex] = {}
        self._lock = threading.Lock()
        self._build_lock = threading.Lock()  # one index build at a time keeps peak memory bounded

    def get(self, db: Database, subject_id: str) -> _SubjectIndex:
        with self._lock:
            if subject_id in self._data:
                return self._data[subject_id]
        with self._build_lock:
            with self._lock:
                if subject_id in self._data:
                    return self._data[subject_id]
            rows = db[C.DOCUMENT_CHUNKS].find({"subject_id": subject_id, "status": "ready"},
                                              {"text": 1, "chunk_id": 1, "_id": 0}).sort([("document_id", 1), ("chunk_index", 1)])
            idx = _build_index(rows)
            with self._lock:
                self._data[subject_id] = idx
            log.info("Built retrieval index for subject %s: %d chunks, %d terms", subject_id, idx.size, len(idx.postings))
            return idx

    def invalidate(self, subject_id: str | None = None) -> None:
        with self._lock:
            if subject_id is None:
                self._data.clear()
            else:
                self._data.pop(subject_id, None)


bm25_cache = _IndexCache()  # name kept for callers that invalidate after ingestion/deletion


class HybridRetriever:
    def __init__(self, db: Database, rrf_k: int = 60, candidates: int = 20, min_coverage: float = MIN_COVERAGE) -> None:
        self.db = db
        self.rrf_k = rrf_k
        self.candidates = candidates
        self.min_coverage = min_coverage

    def retrieve(self, subject_id: str, query: str, top_k: int = 5) -> list[RetrievedChunk]:
        idx = bm25_cache.get(self.db, str(subject_id))
        q = tokenize(query)
        if idx.size == 0 or not q:
            return []
        qtf = Counter(q)
        terms = [t for t in qtf if t in idx.postings]
        if not terms:
            return []
        n = idx.size
        avgdl = float(idx.doc_len.mean()) or 1.0
        bm = np.zeros(n, dtype=np.float32)
        dot = np.zeros(n, dtype=np.float32)
        cover = np.zeros(n, dtype=np.float32)
        q_total = sum(idx.idf_tfidf.get(t, 1.0) for t in qtf) or 1.0  # unknown query terms count against coverage
        qv = {t: (1 + math.log(c)) * idx.idf_tfidf[t] for t, c in qtf.items() if t in idx.postings}
        qn = math.sqrt(sum(x * x for x in qv.values())) or 1.0
        for t in terms:
            pos, tf = idx.postings[t]
            dl = idx.doc_len[pos]
            bm[pos] += idx.idf_bm25[t] * ((tf * (BM25_K1 + 1)) / (tf + BM25_K1 * (1 - BM25_B + BM25_B * dl / avgdl)) + BM25_DELTA)
            dot[pos] += qv[t] * (1.0 + np.log(tf)) * idx.idf_tfidf[t]
            cover[pos] += idx.idf_tfidf[t]
        matched = np.flatnonzero(cover)  # lexical match required
        cos = dot / (idx.tfidf_norm * qn)
        bm_order = matched[np.argsort(-bm[matched], kind="stable")][: self.candidates]
        tf_order = matched[np.argsort(-cos[matched], kind="stable")][: self.candidates]

        fused: dict[int, dict] = {}
        for rank, i in enumerate(bm_order.tolist()):
            f = fused.setdefault(i, {"rrf": 0.0, "bm25_rank": None, "tfidf_rank": None})
            f["bm25_rank"] = rank + 1
            f["rrf"] += 1.0 / (self.rrf_k + rank + 1)
        for rank, i in enumerate(tf_order.tolist()):
            f = fused.setdefault(i, {"rrf": 0.0, "bm25_rank": None, "tfidf_rank": None})
            f["tfidf_rank"] = rank + 1
            f["rrf"] += 1.0 / (self.rrf_k + rank + 1)
        # Lightweight rerank: idf-weighted share of the question each passage covers, then fusion score.
        ranked = sorted(fused, key=lambda i: (float(cover[i]) / q_total, fused[i]["rrf"]), reverse=True)
        keep = [i for i in ranked if float(cover[i]) / q_total >= self.min_coverage][:top_k]
        if not keep:
            return []
        ids = [idx.chunk_ids[i] for i in keep]
        docs = {d["chunk_id"]: d for d in self.db[C.DOCUMENT_CHUNKS].find(
            {"chunk_id": {"$in": ids}}, {"chunk_id": 1, "text": 1, "document_id": 1, "document_title": 1, "page": 1})}
        out = []
        for i in keep:
            d = docs.get(idx.chunk_ids[i])
            if not d:  # deleted since the index was built
                continue
            out.append(RetrievedChunk(
                chunk_id=d["chunk_id"], document_id=str(d["document_id"]), document_title=d.get("document_title", ""),
                page=int(d.get("page", 1)), text=d["text"], bm25_rank=fused[i]["bm25_rank"], tfidf_rank=fused[i]["tfidf_rank"],
                rrf_score=fused[i]["rrf"], coverage=round(float(cover[i]) / q_total, 4),
                extra={"tfidf_cosine": round(float(cos[i]), 4)}))
        return out


def format_context(chunks: list[RetrievedChunk]) -> str:
    if not chunks:
        return "(no course material retrieved)"
    parts = []
    for i, c in enumerate(chunks, start=1):
        parts.append(f"[{i}] Source: {c.document_title} (page {c.page})\n{c.text}")
    return "\n\n".join(parts)
