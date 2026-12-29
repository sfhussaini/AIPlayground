"""Ingest pipeline: author markdown -> validated, chunked, indexed RAG store.

Flow per document (spec §7 / §8 / §9)::

    load -> validate (§9 gates) -> derive coverage aggregates (§8)
         -> chunk by heading with anchor rule (§6.3/§7)
         -> validate chunk anchors (§9.8) -> embed -> upsert to Chroma
         -> merge BM25 index

``validate=False`` skips the §9 gates without skipping parsing or chunking;
the LLM authoring workflow uses it because generated zone vocabulary cannot be
constrained to the fixed vocabulary.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .chunking import chunk_document
from .config import default_docs_dir
from .derived import derive_coverage
from .embedders import embed_texts
from .parser import ParserError, load_document
from .store import RagStore
from .validation import validate_chunks, validate_document


@dataclass
class IngestResult:
    """Outcome of one ingest run."""

    ingested: list[str] = field(default_factory=list)  # doc names
    chunk_counts: dict[str, int] = field(default_factory=dict)
    failed: dict[str, list[str]] = field(default_factory=dict)  # path -> errors

    @property
    def total_chunks(self) -> int:
        return sum(self.chunk_counts.values())


def discover_documents(path: str | Path) -> list[Path]:
    """Expand a file or directory into a sorted list of ``*.md`` paths."""
    target = Path(path)
    if target.is_dir():
        return sorted(p for p in target.rglob("*.md") if p.is_file())
    if target.is_file():
        return [target]
    raise FileNotFoundError(f"path does not exist: {target}")


def ingest_document(
    doc_path: Path,
    store: RagStore,
    *,
    validate: bool = True,
) -> IngestResult:
    """Parse, validate, derive, chunk, embed and store one document.

    ``validate=False`` skips the §9 document and chunk-anchor gates (used by
    the LLM authoring workflow, whose generated zone vocabulary cannot be
    constrained to the fixed vocabulary). Parsing and chunk derivation still
    run, so structurally malformed markdown still fails.
    """
    result = IngestResult()
    source = str(doc_path)

    try:
        doc = load_document(doc_path)
    except (ParserError, OSError, UnicodeDecodeError) as exc:
        result.failed[source] = [str(exc)]
        return result

    if validate:
        # §9 gates on the parsed document.
        report = validate_document(doc)
        if not report.ok:
            result.failed[source] = report.errors
            return result

    # §8 derived aggregates + §7 chunking with the anchor rule.
    derived = derive_coverage(doc)
    chunks = chunk_document(doc, derived)

    if validate:
        # §9.8 chunk anchor integrity gate.
        chunk_report = validate_chunks(chunks, doc)
        if not chunk_report.ok:
            result.failed[source] = chunk_report.errors
            return result

    # Embed (description + heading_path + section_text per chunk).
    embeddings = embed_texts([chunk.embedding_text for chunk in chunks])
    store.upsert_chunks(chunks, embeddings)
    store.build_bm25(chunks)

    result.ingested.append(doc.name)
    result.chunk_counts[doc.name] = len(chunks)
    return result


def ingest_paths(
    paths: list[str | Path],
    store: RagStore | None = None,
    *,
    validate: bool = True,
) -> IngestResult:
    """Ingest many documents; one bad document never aborts the run."""
    store = store or RagStore()
    total = IngestResult()
    for path_value in paths:
        for doc_path in discover_documents(path_value):
            single = ingest_document(doc_path, store, validate=validate)
            total.ingested.extend(single.ingested)
            total.chunk_counts.update(single.chunk_counts)
            total.failed.update(single.failed)
    return total


def ingest_default_dir(store: RagStore | None = None, *, validate: bool = True) -> IngestResult:
    """Ingest every markdown document under the configured docs dir."""
    return ingest_paths([default_docs_dir()], store=store, validate=validate)
