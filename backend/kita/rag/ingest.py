"""Build the RAG corpus from docs/corpus/*.md.

    uv run --group ingest python -m kita.rag.ingest

LlamaIndex's MarkdownNodeParser splits each guide at its headings; chunks are embedded locally
and written to kita.rag_chunks. Unchanged documents are skipped (content hash).
"""

import hashlib
import re
import sys
from pathlib import Path

from sqlalchemy import delete, select

from kita.db import system_session
from kita.models import RagChunk, RagDocument
from kita.rag.models import embed

CORPUS = Path(__file__).resolve().parents[3] / "docs" / "corpus"
_FRONT = re.compile(r"^---\n(.*?)\n---\n", re.S)


def parse(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    m = _FRONT.match(text)
    if m:
        for line in m[1].splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
        text = text[m.end():]
    return meta, text


def chunk(text: str, slug: str) -> list[tuple[str, str]]:
    """(heading, text) pairs, one per Markdown section."""
    try:
        from llama_index.core import Document
        from llama_index.core.node_parser import MarkdownNodeParser
    except ImportError:
        sys.exit("install the ingest group: uv run --group ingest python -m kita.rag.ingest")
    doc = Document(text=text, metadata={"slug": slug})
    nodes = MarkdownNodeParser().get_nodes_from_documents([doc])
    out = []
    for node in nodes:
        content = node.get_content().strip()
        if not content:
            continue
        first, _, rest = content.partition("\n")
        heading = first.lstrip("# ").strip() if first.startswith("#") else ""
        body = rest.strip() if heading else content
        if body:
            out.append((heading, body))
    return out


def ingest(corpus: Path = CORPUS) -> dict[str, int]:
    stats = {"documents": 0, "chunks": 0, "skipped": 0}
    with system_session() as db:
        for path in sorted(corpus.glob("*.md")):
            meta, text = parse(path)
            slug = path.stem
            digest = hashlib.sha256(text.encode()).hexdigest()
            doc = db.scalar(select(RagDocument).where(RagDocument.slug == slug))
            if doc and doc.content_hash == digest:
                stats["skipped"] += 1
                continue
            if doc is None:
                doc = RagDocument(slug=slug, title=meta.get("title", slug), content_hash=digest,
                                  source_url=meta.get("source"))
                db.add(doc)
            else:
                doc.title, doc.content_hash = meta.get("title", slug), digest
                doc.source_url = meta.get("source")
                db.execute(delete(RagChunk).where(RagChunk.document_id == doc.id))
            db.flush()
            parts = chunk(text, slug)
            vectors = embed([f"{h}\n{t}" for h, t in parts])
            for i, (heading, body) in enumerate(parts):
                db.add(RagChunk(document_id=doc.id, position=i, heading=heading, text=body,
                                embedding=vectors[i] if vectors else None))
            stats["documents"] += 1
            stats["chunks"] += len(parts)
    return stats


if __name__ == "__main__":
    print(ingest())
