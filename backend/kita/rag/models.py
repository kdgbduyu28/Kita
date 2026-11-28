"""Local embedding and rerank models (fastembed, ONNX on CPU). Loaded lazily, at most once.

If a model can't be loaded (no network on first run, or not enough memory), callers get None
and retrieval falls back to full-text search.
"""

import logging
from functools import lru_cache
from typing import Any

log = logging.getLogger(__name__)
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"


@lru_cache(maxsize=1)
def embedder() -> Any | None:
    try:
        from fastembed import TextEmbedding

        return TextEmbedding(EMBED_MODEL)
    except Exception:  # noqa: BLE001
        log.warning("embedding model unavailable; using full-text search only", exc_info=True)
        return None


@lru_cache(maxsize=1)
def reranker() -> Any | None:
    try:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        return TextCrossEncoder(RERANK_MODEL)
    except Exception:  # noqa: BLE001
        log.warning("rerank model unavailable; using fused ranking only", exc_info=True)
        return None


def embed(texts: list[str]) -> list[list[float]] | None:
    model = embedder()
    if model is None:
        return None
    return [list(map(float, v)) for v in model.embed(texts)]


def rerank_scores(query: str, docs: list[str]) -> list[float] | None:
    model = reranker()
    if model is None or not docs:
        return None
    return [float(s) for s in model.rerank(query, docs)]
