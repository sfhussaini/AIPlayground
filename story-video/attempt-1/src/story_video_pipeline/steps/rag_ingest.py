"""Stage 1b: rag-ingest (LLM batch authoring + ingestion, no review).

Consumes the CSV queue written by ``rag-prep``
(``<story>/rag_docs/to_be_ingested.txt``) for one story: each pending row is
authored into an action+outfit Markdown document by the LLM (saved to
``<story>/rag_docs/<doc>.md``) and ingested into the shared RAG store
(``data/chroma_rag`` by default: Chroma + BM25, override with
``RAG_CHROMA_DIR``/``--chroma-dir``) via the regular ingest path with the
validator disabled, matching ``ingest_by_llm`` but without the human review
loop. The store is the one story-related artifact kept outside the story
folder. Rows already carrying a ``doc_name`` whose file exists are reused.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.config import DEFAULT_MODEL
from story_video_pipeline.rag.batch_ingest import BatchIngestResult, batch_ingest_csv
from story_video_pipeline.rag.config import default_chroma_dir, story_rag_docs_dir
from story_video_pipeline.rag_entries import entries_csv_path


class RagIngestInput(BaseModel):
    """Inputs for the rag-ingest step."""

    story_short_name: str = Field(description="Story folder/slug, e.g. 'rice-fields'.")
    content_rating: str = "sfw"  # unused; rows carry their own rating
    base_dir: Path = Field(description="Workspace root containing the story folder.")
    docs_dir: Path | None = Field(
        default=None,
        description="Override for the RAG docs dir (default: <story>/rag_docs).",
    )
    chroma_dir: Path | None = Field(
        default=None,
        description="Override for the shared RAG store dir (default: RAG_CHROMA_DIR or ./data/chroma_rag).",
    )
    model: str = DEFAULT_MODEL
    base_url: str | None = None
    api_key: str | None = None
    force: bool = False
    limit: int | None = None


@dataclass
class RagIngestResult:
    story_short_name: str
    output_path: Path
    batch: BatchIngestResult


def ingest_rag_entries(inp: RagIngestInput) -> RagIngestResult:
    """Author + ingest pending CSV rows into the shared RAG store."""
    story_dir = Path(inp.base_dir) / inp.story_short_name
    docs_dir = Path(inp.docs_dir) if inp.docs_dir else story_rag_docs_dir(story_dir)
    chroma_dir = Path(inp.chroma_dir) if inp.chroma_dir else default_chroma_dir()
    batch = batch_ingest_csv(
        entries_csv_path(docs_dir),
        story_short_name=inp.story_short_name,
        docs_dir=docs_dir,
        chroma_dir=chroma_dir,
        model=inp.model,
        base_url=inp.base_url,
        api_key=inp.api_key,
        force=inp.force,
        limit=inp.limit,
    )
    return RagIngestResult(
        story_short_name=inp.story_short_name,
        output_path=batch.csv_path,
        batch=batch,
    )
