"""Embedding backends for the RAG store.

Two backends, selected by the ``RAG_EMBED_BACKEND`` env var:

* ``chroma`` (default, zero-config, offline after first download):
  ChromaDB's built-in default embedding function (all-MiniLM-L6-v2 via
  ONNX Runtime). Downloads the model once on first use.
* ``openai``: an OpenAI-compatible endpoint through the Locus SDK
  (:class:`locus.rag.embeddings.openai.OpenAIEmbeddings`) — works with
  LM Studio or any ``/v1/embeddings`` server. Set ``RAG_EMBED_BASE_URL``
  and ``RAG_EMBED_MODEL`` (optionally ``RAG_EMBED_API_KEY``).

Both backends are exposed synchronously (:func:`embed_texts`) because the
ingest/search CLIs are synchronous; the async Locus embedder is driven
through ``asyncio.run`` in batches.
"""

from __future__ import annotations

import asyncio
import os
import threading
from typing import Sequence

_LOCK = threading.Lock()
_CHROMA_EF = None


class EmbeddingError(RuntimeError):
    """Raised when the configured embedding backend fails."""


def backend_name() -> str:
    return os.getenv("RAG_EMBED_BACKEND", "chroma").lower()


def _chroma_ef():
    global _CHROMA_EF
    with _LOCK:
        if _CHROMA_EF is None:
            try:
                from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
            except ImportError as exc:  # pragma: no cover
                raise EmbeddingError(
                    "chromadb is not installed; run: pip install chromadb"
                ) from exc
            _CHROMA_EF = DefaultEmbeddingFunction()
        return _CHROMA_EF


def _embed_openai(texts: Sequence[str]) -> list[list[float]]:
    from locus.rag.embeddings.openai import OpenAIEmbeddings

    base_url = os.getenv("RAG_EMBED_BASE_URL")
    model = os.getenv("RAG_EMBED_MODEL", "text-embedding-3-small")
    api_key = os.getenv("RAG_EMBED_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not base_url and not api_key:
        raise EmbeddingError(
            "RAG_EMBED_BACKEND=openai requires RAG_EMBED_BASE_URL "
            "(e.g. http://localhost:1234/v1) or RAG_EMBED_API_KEY"
        )
    embedder = OpenAIEmbeddings(model=model, api_key=api_key or "not-needed", base_url=base_url)

    async def _run() -> list[list[float]]:
        embed = getattr(embedder, "embed_batch", None)
        if embed is not None:
            results = await embed(list(texts))
            return [r.embedding for r in results]
        return [(await embedder.embed(t)).embedding for t in texts]

    try:
        return asyncio.run(_run())
    except EmbeddingError:
        raise
    except Exception as exc:  # pragma: no cover
        raise EmbeddingError(f"OpenAI-compatible embedding failed: {exc}") from exc


def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    """Embed texts with the configured backend; returns vectors in order."""
    texts = list(texts)
    if not texts:
        return []
    backend = backend_name()
    if backend in ("openai", "openai-compatible", "lmstudio"):
        return _embed_openai(texts)
    if backend in ("chroma", "default", "miniLM".lower()):
        ef = _chroma_ef()
        try:
            return [list(map(float, vec)) for vec in ef(texts)]
        except Exception as exc:  # pragma: no cover
            raise EmbeddingError(f"Chroma default embedding failed: {exc}") from exc
    raise EmbeddingError(f"unknown RAG_EMBED_BACKEND {backend!r}")


def embed_query(text: str) -> list[float]:
    vectors = embed_texts([text])
    return vectors[0]