"""RAG subsystem: ingest + hybrid search over action+outfit documents.

Implements the consolidated RAG specification: markdown + YAML
frontmatter authoring, §9 validation gates, §8 derived coverage metadata,
§7 heading-aware chunking with the §6.3 anchor rule, ChromaDB vector
storage (via the Locus SDK store), BM25 hybrid channel with RRF fusion,
rating/mode metadata filters, and small-to-big parent expansion.

Public API::

    from story_video_pipeline.rag import RagStore, ingest_paths, hybrid_search
"""

from .batch_ingest import BatchIngestResult, batch_ingest_csv
from .bm25 import BM25Index
from .chunking import chunk_document
from .config import (
    NSFW_MODES,
    SFW_MODES,
    ZONE_VOCABULARY,
    default_chroma_dir,
    default_docs_dir,
)
from .derived import derive_coverage
from .embedders import embed_query, embed_texts
from .ingest import IngestResult, ingest_document, ingest_paths, ingest_default_dir
from .models import (
    ActionDocument,
    ChunkRecord,
    CoverageStep,
    DerivedCoverage,
    ModeBlock,
    OutfitLayer,
    ParentDocument,
    RetrievedChunk,
    SearchResponse,
)
from .parser import ParserError, load_document, parse_document
from .search import hybrid_search
from .store import RagStore
from .validation import ValidationReport, validate_chunks, validate_document

__all__ = [
    "ActionDocument",
    "BM25Index",
    "BatchIngestResult",
    "ChunkRecord",
    "CoverageStep",
    "DerivedCoverage",
    "IngestResult",
    "ModeBlock",
    "NSFW_MODES",
    "OutfitLayer",
    "ParentDocument",
    "ParserError",
    "RagStore",
    "RetrievedChunk",
    "SFW_MODES",
    "SearchResponse",
    "ValidationReport",
    "ZONE_VOCABULARY",
    "batch_ingest_csv",
    "chunk_document",
    "default_chroma_dir",
    "default_docs_dir",
    "derive_coverage",
    "embed_query",
    "embed_texts",
    "hybrid_search",
    "ingest_default_dir",
    "ingest_document",
    "ingest_paths",
    "load_document",
    "parse_document",
    "validate_chunks",
    "validate_document",
]