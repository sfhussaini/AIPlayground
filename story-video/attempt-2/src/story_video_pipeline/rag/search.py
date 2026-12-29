"""Hybrid retrieval (spec §7): vector + BM25, RRF fusion, parent expansion.

* ``rating`` / ``mode`` metadata filters narrow candidates *before* vector
  ranking (passed to Chroma as an equality ``where`` filter) and before
  BM25 scoring (candidate-set filtering).
* The two ranked channels are fused with reciprocal rank fusion
  (``1 / (RRF_K + rank)``).
* Small-to-big: after fusion, each hit's parent document (the full
  authored markdown) is loaded from ``source_path`` so the generator sees
  outfit layers + all mode blocks, not just the retrieved slice.

Note on RRF behavior: reciprocal rank fusion discards raw channel scores
and keeps only ranks, so near-tied chunks can swap positions regardless of
how large a channel's score margin was (e.g. BM25's 2x margin over the
runner-up collapses to a ~1% RRF delta). This is inherent to RRF and is
accepted per spec §7; downstream generation consumes the whole fused set
plus parent expansion, not just the top-1.
"""

from __future__ import annotations

from pathlib import Path

from .bm25 import BM25Index
from .config import CANDIDATE_POOL_FACTOR, RRF_K, default_chroma_dir
from .embedders import embed_query
from .models import ParentDocument, RetrievedChunk, SearchResponse
from .store import RagStore


def _rrf_fuse(
    vector_ids: list[str], bm25_ids: list[str], k: int
) -> list[tuple[str, float, list[str]]]:
    """Fuse two ranked ID lists with reciprocal rank fusion."""
    scores: dict[str, float] = {}
    sources: dict[str, list[str]] = {}
    for channel, ids in (("vector", vector_ids), ("bm25", bm25_ids)):
        for rank, chunk_id in enumerate(ids):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank + 1)
            sources.setdefault(chunk_id, []).append(channel)
    fused = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [(cid, score, sources[cid]) for cid, score in fused[:k]]


def hybrid_search(
    query: str,
    *,
    rating: str | None = None,
    mode: str | None = None,
    k: int = 5,
    expand: bool = True,
    store: RagStore | None = None,
) -> SearchResponse:
    """Run a hybrid, metadata-filtered search and return grounded results."""
    store = store or RagStore()
    response = SearchResponse(query=query, rating=rating, mode=mode)

    pool = max(k * CANDIDATE_POOL_FACTOR, k)

    # Channel 1: vector search (metadata filter applied pre-ranking).
    vector_ids: list[str] = []
    chunk_docs: dict[str, object] = {}
    try:
        embedding = embed_query(query)
        for hit in store.search(embedding, limit=pool, rating=rating, mode=mode):
            vector_ids.append(hit.document.id)
            chunk_docs[hit.document.id] = hit.document
    except Exception:
        pass  # vector channel unavailable; BM25 still answers

    # Channel 2: BM25 over the co-located index (filters pre-scoring).
    bm25_index: BM25Index = store.load_bm25()
    bm25_ids = [cid for cid, _ in bm25_index.search(query, limit=pool, rating=rating, mode=mode)]

    fused = _rrf_fuse(vector_ids, bm25_ids, k)
    if not fused and not chunk_docs:
        return response

    for chunk_id, score, sources in fused:
        document = chunk_docs.get(chunk_id)
        if document is None:
            document = store.get(chunk_id)
        if document is None:
            continue
        meta = document.metadata or {}
        response.chunks.append(
            RetrievedChunk(
                chunk_id=document.id,
                doc_name=str(meta.get("name", "")),
                source_path=str(meta.get("source_path", "")),
                chunk_type=str(meta.get("chunk_type", "")),
                rating=None if meta.get("rating") == "all" else str(meta.get("rating", "")),
                mode=None if meta.get("mode") == "all" else str(meta.get("mode", "")),
                heading_path=str(meta.get("heading_path", "")).split(" > ")
                if meta.get("heading_path")
                else [],
                content=document.content,
                score=round(score, 6),
                sources=sources,
                metadata=meta,
            )
        )

    # Small-to-big: expand every hit to its full parent document (§6.2).
    if expand:
        seen: dict[str, ParentDocument] = {}
        cache: dict[str, str] = {}
        for chunk in response.chunks:
            path = chunk.source_path
            if not path or path in seen:
                continue
            if path in cache:
                text = cache[path]
            else:
                try:
                    text = Path(path).read_text(encoding="utf-8")
                except OSError:
                    continue
                cache[path] = text
            seen[path] = ParentDocument(
                doc_name=chunk.doc_name, source_path=path, text=text
            )
        response.parents = list(seen.values())

    return response