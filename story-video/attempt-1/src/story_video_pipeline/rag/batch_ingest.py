"""Batch author + ingest of the Stage 1 CSV queue (no human review).

``ingest_by_llm`` requires a human at the review prompt. This module consumes
``data/rag_docs/to_be_ingested.txt`` row by row instead: the reviewed CSV is
the specification, the LLM authors each Markdown document, structural parse
errors fail only that row, and valid documents go straight through
``ingest_document(..., validate=False)`` into Chroma + BM25. Rows whose
``doc_name`` already points at an existing Markdown file are re-ingested
without calling the LLM again (set ``force=True`` to regenerate them).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_REQUEST_TIMEOUT,
)
from ..rag_entries import entries_csv_path, read_entries_csv, write_entries_csv
from .config import default_docs_dir
from .ingest import ingest_document
from .ingest_by_llm import (
    PROMPT_NAME,
    GenerationInputs,
    document_short_name,
    generate_document,
)
from .parser import ParserError, load_document
from .store import RagStore


@dataclass
class BatchIngestResult:
    """Outcome of one batch ingest run."""

    csv_path: Path
    authored: list[str] = field(default_factory=list)  # docs generated + ingested
    reused: list[str] = field(default_factory=list)  # existing docs re-ingested
    failed: dict[str, list[str]] = field(default_factory=dict)  # entry_id -> errors
    dry_run: list[str] = field(default_factory=list)  # entry_ids that would run


def batch_ingest_csv(
    csv_path: Path | None = None,
    *,
    story_short_name: str | None = None,
    docs_dir: Path | None = None,
    chroma_dir: str | Path | None = None,
    model: str = DEFAULT_MODEL,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout: float = DEFAULT_REQUEST_TIMEOUT,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    reasoning_effort: str | None = DEFAULT_REASONING_EFFORT,
    prompt_name: str = PROMPT_NAME,
    force: bool = False,
    dry_run: bool = False,
    limit: int | None = None,
) -> BatchIngestResult:
    """Author + ingest every pending CSV row (optionally filtered by story)."""
    resolved_docs_dir = Path(docs_dir) if docs_dir else default_docs_dir()
    resolved_csv = Path(csv_path) if csv_path else entries_csv_path(resolved_docs_dir)
    result = BatchIngestResult(csv_path=resolved_csv)

    all_entries = read_entries_csv(resolved_csv)
    targets = [
        entry
        for entry in all_entries
        if story_short_name is None or entry.story_short_name == story_short_name
    ]
    if limit is not None:
        targets = targets[: max(0, limit)]
    if not targets:
        return result
    if dry_run:
        result.dry_run = [entry.entry_id for entry in targets]
        return result

    resolved_docs_dir.mkdir(parents=True, exist_ok=True)
    store = RagStore(chroma_dir)

    def save_csv() -> None:
        write_entries_csv(resolved_csv, all_entries)

    for entry in targets:
        # 1. Existing authored document: re-ingest it, skip the LLM call.
        if not force and entry.doc_name:
            existing_path = resolved_docs_dir / f"{entry.doc_name}.md"
            if existing_path.exists():
                ingested = ingest_document(existing_path, store, validate=False)
                if ingested.failed:
                    result.failed[entry.entry_id] = ingested.failed.get(
                        str(existing_path), ["ingest failed"]
                    )
                elif ingested.ingested:
                    result.reused.append(ingested.ingested[0])
                continue

        # 2. Author with the LLM (no interactive review: the CSV is the spec).
        inputs = GenerationInputs(
            gender=entry.gender,
            action=entry.action,
            clothing=entry.clothing,
            rating=entry.rating,
            mode=getattr(entry, "mode", ""),
        )
        try:
            inputs.validate()
            markdown = generate_document(
                inputs,
                model,
                prompt_name,
                request_timeout=timeout,
                max_tokens=max_tokens,
                base_url=base_url,
                api_key=api_key,
                reasoning_effort=reasoning_effort,
            )
        except Exception as exc:  # noqa: BLE001 - one bad row never aborts the batch
            result.failed[entry.entry_id] = [f"LLM generation failed: {exc}"]
            continue

        short_name = document_short_name(markdown, inputs)
        out_path = resolved_docs_dir / f"{short_name}.md"
        out_path.write_text(markdown, encoding="utf-8")

        # 3. Structural parse gate (zone-vocabulary gates stay disabled, as in ingest_by_llm).
        try:
            load_document(out_path)
        except (ParserError, OSError, UnicodeDecodeError) as exc:
            result.failed[entry.entry_id] = [
                f"generated document did not parse ({out_path}): {exc}"
            ]
            continue

        # 4. Ingest into Chroma + BM25.
        ingested = ingest_document(out_path, store, validate=False)
        if ingested.failed:
            result.failed[entry.entry_id] = ingested.failed.get(
                str(out_path), ["ingest failed"]
            )
            continue

        entry.doc_name = short_name
        save_csv()
        result.authored.append(short_name)

    return result
