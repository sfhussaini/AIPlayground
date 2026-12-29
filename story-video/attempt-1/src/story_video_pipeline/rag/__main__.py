"""CLI for the action+outfit RAG store.

Usage::

    python -m story_video_pipeline.rag author --gender GENDER --action ACTION
        --clothing CLOTHING --rating sfw|nsfw [--yes] [...]
    python -m story_video_pipeline.rag ingest [PATH ...]
    python -m story_video_pipeline.rag validate [PATH ...]
    python -m story_video_pipeline.rag search QUERY [--rating sfw|nsfw]
        [--mode teasing] [--k 5] [--no-expand]
    python -m story_video_pipeline.rag stats

PATH defaults to the configured docs dir (``RAG_DOCS_DIR`` or ``./data/rag_docs``).
Storage defaults to ``RAG_CHROMA_DIR`` or ``./data/chroma_rag``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ..config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_REQUEST_TIMEOUT,
)
from .batch_ingest import batch_ingest_csv
from .config import default_chroma_dir, default_docs_dir
from .ingest import discover_documents, ingest_paths
from .parser import ParserError, load_document
from .search import hybrid_search
from .store import RagStore
from .validation import validate_document


def _reconfigure_stdout() -> None:
    # Authored documents contain unicode arrows (->); keep the console safe.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _resolve_paths(paths: list[str]) -> list[str]:
    return paths or [str(default_docs_dir())]


def cmd_ingest(args: argparse.Namespace) -> int:
    store = RagStore(args.chroma_dir)
    result = ingest_paths(_resolve_paths(args.paths), store=store)
    for name in result.ingested:
        print(f"  ingested {name} ({result.chunk_counts[name]} chunks)")
    for path, errors in result.failed.items():
        print(f"  FAILED {path}")
        for error in errors:
            print(f"    - {error}")
    print(f"total: {len(result.ingested)} documents, {result.total_chunks} chunks")
    return 1 if result.failed else 0


def cmd_validate(args: argparse.Namespace) -> int:
    failures = 0
    for path_value in _resolve_paths(args.paths):
        for doc_path in discover_documents(path_value):
            try:
                doc = load_document(doc_path)
            except (ParserError, OSError) as exc:
                print(f"  FAIL {doc_path}: {exc}")
                failures += 1
                continue
            report = validate_document(doc)
            status = "OK" if report.ok else "FAIL"
            print(f"  {status} {doc.name or doc_path}")
            for error in report.errors:
                print(f"    - {error}")
            failures += 0 if report.ok else 1
    return 1 if failures else 0


def cmd_search(args: argparse.Namespace) -> int:
    store = RagStore(args.chroma_dir)
    response = hybrid_search(
        args.query,
        rating=args.rating,
        mode=args.mode,
        k=args.k,
        expand=not args.no_expand,
        store=store,
    )
    if not response.chunks:
        print("no results")
        return 0
    for i, chunk in enumerate(response.chunks, 1):
        channels = "+".join(chunk.sources)
        print(f"{i}. [{chunk.score:.4f}] {chunk.chunk_id} ({channels})")
        preview = " ".join(chunk.content.split())
        print(f"   {preview[:160]}{'...' if len(preview) > 160 else ''}")
    if response.parents:
        print(f"\nparent documents (small-to-big expansion): {len(response.parents)}")
        if args.show_parent:
            for parent in response.parents:
                print(f"\n----- {parent.source_path} -----")
                print(parent.text)
    if args.json:
        print(json.dumps(response.model_dump(), indent=2, default=str))
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    store = RagStore(args.chroma_dir)
    index = store.load_bm25()
    print(f"chroma dir : {store.chroma_dir}")
    print(f"chunks     : {store.count()} (vector store)")
    print(f"bm25 docs  : {len(index.entries)} (index entries)")
    return 0


def cmd_batch_ingest(args: argparse.Namespace) -> int:
    result = batch_ingest_csv(
        Path(args.csv) if args.csv else None,
        story_short_name=args.story,
        docs_dir=Path(args.docs_dir) if args.docs_dir else None,
        chroma_dir=args.chroma_dir,
        model=args.model,
        base_url=args.base_url,
        api_key=args.api_key,
        timeout=args.timeout,
        max_tokens=args.max_tokens,
        reasoning_effort=args.reasoning_effort,
        force=args.force,
        dry_run=args.dry_run,
        limit=args.limit,
    )
    print(f"queue: {result.csv_path}")
    if result.dry_run:
        print(f"would process {len(result.dry_run)} row(s): {', '.join(result.dry_run)}")
        return 0
    for name in result.authored:
        print(f"  authored+ingested {name}")
    for name in result.reused:
        print(f"  reused+ingested   {name}")
    for entry_id, errors in result.failed.items():
        print(f"  FAILED {entry_id}")
        for error in errors:
            print(f"    - {error}")
    print(
        f"total: {len(result.authored)} authored, {len(result.reused)} reused, "
        f"{len(result.failed)} failed"
    )
    return 1 if result.failed else 0


def main(argv: list[str] | None = None) -> int:
    _reconfigure_stdout()
    argv = list(sys.argv[1:] if argv is None else argv)

    if argv[:1] == ["author"]:
        # Delegate everything after the subcommand name to the authoring
        # workflow's own parser. This bypasses argparse subcommand option
        # parsing, which would otherwise reject the workflow's flags
        # (REMAINDER does not capture options directly after a subcommand).
        from .ingest_by_llm import main as author_main

        return author_main(argv[1:])

    parser = argparse.ArgumentParser(
        prog="story_video_pipeline.rag",
        description=(
            "RAG store CLI. Also available: 'author' — LLM-authored document "
            "creation + review + ingest (story_video_pipeline.rag.ingest_by_llm)."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="parse, validate, chunk, embed, store")
    p_ingest.add_argument("paths", nargs="*", help="files/dirs (default: data/rag_docs)")
    p_ingest.add_argument("--chroma-dir", default=None)

    p_validate = sub.add_parser("validate", help="run §9 gates without storing")
    p_validate.add_argument("paths", nargs="*")

    p_search = sub.add_parser("search", help="hybrid vector+BM25 search")
    p_search.add_argument("query")
    p_search.add_argument("--rating", choices=["sfw", "nsfw"], default=None)
    p_search.add_argument("--mode", default=None, help="mode tag, e.g. 'teasing'")
    p_search.add_argument("--k", type=int, default=5)
    p_search.add_argument("--no-expand", action="store_true", help="skip parent expansion")
    p_search.add_argument("--show-parent", action="store_true", help="print full parent docs")
    p_search.add_argument("--json", action="store_true", help="also dump JSON result")
    p_search.add_argument("--chroma-dir", default=None)

    p_stats = sub.add_parser("stats", help="show store statistics")
    p_stats.add_argument("--chroma-dir", default=None)

    p_batch = sub.add_parser(
        "batch-ingest",
        help="author + ingest the Stage 1 CSV queue (data/rag_docs/to_be_ingested.txt), no review",
    )
    p_batch.add_argument("--csv", default=None, help="queue CSV path (default: <docs-dir>/to_be_ingested.txt)")
    p_batch.add_argument("--story", default=None, help="only process rows for this story_short_name")
    p_batch.add_argument("--docs-dir", default=None, help="authored docs dir (default: RAG_DOCS_DIR or ./data/rag_docs)")
    p_batch.add_argument("--chroma-dir", default=None)
    p_batch.add_argument("--model", default=DEFAULT_MODEL)
    p_batch.add_argument("--base-url", default=None)
    p_batch.add_argument("--api-key", default=None)
    p_batch.add_argument("--timeout", type=float, default=DEFAULT_REQUEST_TIMEOUT)
    p_batch.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    p_batch.add_argument("--reasoning-effort", default=DEFAULT_REASONING_EFFORT)
    p_batch.add_argument("--force", action="store_true", help="re-author docs even if doc_name exists")
    p_batch.add_argument("--dry-run", action="store_true", help="list rows that would run, author nothing")
    p_batch.add_argument("--limit", type=int, default=None, help="max number of rows to process")

    args = parser.parse_args(argv)
    return {
        "ingest": cmd_ingest,
        "validate": cmd_validate,
        "search": cmd_search,
        "stats": cmd_stats,
        "batch-ingest": cmd_batch_ingest,
    }[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())