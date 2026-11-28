"""Hybrid retrieval: full-text + vector, fused with reciprocal rank fusion, then reranked."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kita.models import RagChunk, RagDocument
from kita.rag.models import embed, rerank_scores

CANDIDATES = 30
RRF_K = 60


@dataclass(frozen=True)
class Passage:
    chunk_id: UUID
    slug: str
    title: str
    heading: str
    text: str
    source_url: str | None
    score: float

    @property
    def ref(self) -> str:
        return f"doc:{self.slug}#{self.heading or 'intro'}"


def _fts(db: Session, query: str) -> list[UUID]:
    q = func.websearch_to_tsquery("english", query)
    rows = db.execute(
        select(RagChunk.id).where(RagChunk.tsv.op("@@")(q))
        .order_by(func.ts_rank_cd(RagChunk.tsv, q).desc()).limit(CANDIDATES)
    ).all()
    if rows:
        return [r[0] for r in rows]
    # Nothing matched every word: fall back to any-word matching.
    words = [w for w in "".join(c if c.isalnum() else " " for c in query).split() if len(w) > 2]
    if not words:
        return []
    anyq = func.to_tsquery("english", " | ".join(words))
    return [r[0] for r in db.execute(
        select(RagChunk.id).where(RagChunk.tsv.op("@@")(anyq))
        .order_by(func.ts_rank_cd(RagChunk.tsv, anyq).desc()).limit(CANDIDATES)
    ).all()]


def _vector(db: Session, query: str) -> list[UUID]:
    vectors = embed([query])
    if not vectors:
        return []
    return [r[0] for r in db.execute(
        select(RagChunk.id).where(RagChunk.embedding.is_not(None))
        .order_by(RagChunk.embedding.cosine_distance(vectors[0])).limit(CANDIDATES)
    ).all()]


def fuse(*rankings: list[UUID], k: int = RRF_K) -> list[tuple[UUID, float]]:
    scores: dict[UUID, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores.items(), key=lambda t: -t[1])


def search(db: Session, query: str, k: int = 5, use_rerank: bool = True) -> list[Passage]:
    fused = fuse(_fts(db, query), _vector(db, query))[:CANDIDATES]
    if not fused:
        return []
    ids = [cid for cid, _ in fused]
    rows = {
        c.id: (c, d)
        for c, d in db.execute(
            select(RagChunk, RagDocument).join(RagDocument, RagDocument.id == RagChunk.document_id)
            .where(RagChunk.id.in_(ids))
        ).all()
    }
    passages = [
        Passage(cid, rows[cid][1].slug, rows[cid][1].title, rows[cid][0].heading,
                rows[cid][0].text, rows[cid][1].source_url, score)
        for cid, score in fused if cid in rows
    ]
    if use_rerank:
        scores = rerank_scores(query, [f"{p.heading}\n{p.text}" for p in passages])
        if scores:
            passages = [
                Passage(p.chunk_id, p.slug, p.title, p.heading, p.text, p.source_url, s)
                for p, s in sorted(zip(passages, scores, strict=True), key=lambda t: -t[1])
            ]
    return passages[:k]
