"""ChromaDB-backed vector store wrapper (Locus SDK integration).

Wraps :class:`locus.rag.stores.chroma.ChromaVectorStore` with an
on-disk persistent client, chunk upsert with explicit embeddings, and
co-located BM25 index persistence (spec §7: hybrid vector + BM25).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Coroutine

from locus.rag.stores import ChromaVectorStore
from locus.rag.stores.base import Document, SearchResult

from .bm25 import BM25Entry, BM25Index, tokenize
from .config import (
    BM25_INDEX_FILENAME,
    COLLECTION_NAME,
    default_chroma_dir,
)
from .models import ChunkRecord


def _run(coro: Coroutine[str | Any, Any, Any]) -> Any:
    """Drive a Locus async store method from the synchronous CLI/pipeline."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    raise RuntimeError("RagStore must be used outside a running event loop")


class RagStore:
    """Persistent action+outfit RAG store (Chroma vectors + BM25 index)."""

    def __init__(self, chroma_dir: str | Path | None = None):
        self.chroma_dir = Path(chroma_dir) if chroma_dir else default_chroma_dir()
        self.chroma_dir.mkdir(parents=True, exist_ok=True)
        self._store = ChromaVectorStore(
            collection_name=COLLECTION_NAME,
            distance_metric="cosine",
            persist_directory=str(self.chroma_dir),
        )
        self.bm25_path = self.chroma_dir / BM25_INDEX_FILENAME

    # -- write path -----------------------------------------------------------

    def upsert_chunks(self, chunks: list[ChunkRecord], embeddings: list[list[float]]) -> int:
        """Delete any existing chunks with these IDs, then add fresh ones.

        Chunk IDs are deterministic (``name::rating::mode``), so re-ingesting
        an updated document replaces it instead of duplicating.
        """
        if len(chunks) != len(embeddings):
            raise ValueError(f"{len(chunks)} chunks but {len(embeddings)} embeddings")
        for chunk in chunks:
            try:
                _run(self._store.delete(chunk.chunk_id))
            except Exception:
                pass  # id not present yet
        documents = [
            Document(
                id=chunk.chunk_id,
                content=chunk.content,
                embedding=embedding,
                metadata=chunk.metadata,
            )
            for chunk, embedding in zip(chunks, embeddings)
        ]
        if documents:
            _run(self._store.add_batch(documents))
        return len(documents)

    def save_bm25(self, index: BM25Index) -> None:
        index.save(self.bm25_path)

    def build_bm25(self, chunks: list[ChunkRecord]) -> BM25Index:
        """Merge chunk entries into the persisted BM25 index.

        Entries whose chunk IDs are being replaced are dropped first, so
        re-ingesting one document never duplicates or loses other docs.
        """
        existing = self.load_bm25()
        replaced = {chunk.chunk_id for chunk in chunks}
        kept = [e for e in existing.entries if e.chunk_id not in replaced]
        kept.extend(
            BM25Entry(
                chunk_id=chunk.chunk_id,
                rating=chunk.rating or "all",
                mode=chunk.mode or "all",
                chunk_type=chunk.chunk_type,
                tokens=tokenize(chunk.embedding_text),
            )
            for chunk in chunks
        )
        index = BM25Index(kept)
        self.save_bm25(index)
        return index

    # -- read path -------------------------------------------------------------

    def search(
        self,
        query_embedding: list[float],
        *,
        limit: int = 10,
        rating: str | None = None,
        mode: str | None = None,
    ) -> list[SearchResult]:
        metadata_filter: dict[str, str] = {}
        if rating:
            metadata_filter["rating"] = rating
        if mode:
            metadata_filter["mode"] = mode
        return _run(
            self._store.search(
                query_embedding,
                limit=limit,
                metadata_filter=metadata_filter or None,
            )
        )

    def get(self, chunk_id: str) -> Document | None:
        return _run(self._store.get(chunk_id))

    def count(self) -> int:
        try:
            return _run(self._store.count())
        except Exception:
            return 0

    def load_bm25(self) -> BM25Index:
        return BM25Index.load(self.bm25_path)