"""LLM-driven RAG document authoring + ingest workflow.

Takes the generation inputs required by ``prompts/rag-ingest.md``
(``gender``, ``action``, ``clothing``, ``rating``, ``mode``), asks the
configured LLM to author a spec-compliant action+outfit Markdown document,
saves it to ``data/rag_docs/<short-name>.md``, asks a human to review it,
and — on approval — ingests it into the RAG store through the regular
:func:`~story_video_pipeline.rag.ingest.ingest_document` pipeline with
the §9 validator disabled (§8 derived metadata -> chunking -> embedding ->
Chroma + BM25).  LLM-authored zone vocabulary cannot be constrained to a
fixed vocabulary, so review is parse-only here.

``--short-story-name NAME`` wires the workflow into a story: the docs dir
defaults to ``data/stories/NAME/rag_docs``, and every pending row of that
story's ``to_be_ingested.txt`` queue is processed in order — the LLM
authors each document from the row's ``gender`` / ``action`` /
``clothing``, the review loop runs per document, and each ingested
document stamps its ``doc_name`` back onto its queue row (``--limit N``
caps how many rows one run processes; rerunning resumes where it stopped).

Usage::

    python -m story_video_pipeline.rag.ingest_by_llm --short-story-name the-urge --rating nsfw --mode erotic

    # With explicit generation inputs (overrides the queue row):
    python -m story_video_pipeline.rag.ingest_by_llm --rating nsfw --mode erotic \
        --gender female --action "sits down on chair" --clothing "Telangana silk-cotton saree"

    # Same workflow through the package CLI (args pass through unchanged):
    python -m story_video_pipeline.rag author --rating nsfw --mode erotic ...

    # The default model is the Qwara IQ1_S Magnitude model, served from the
    # LAN Magnitude host; the endpoint/API key resolve via MAGNITUDE_BASE_URL /
    # MAGNITUDE_API_KEY (falling back to the OpenCode config entry for that
    # endpoint). Override per run with --base-url / --api-key, e.g. for a
    # local Magnitude service (no key needed):
    python -m story_video_pipeline.rag.ingest_by_llm --rating nsfw --mode erotic \
        --gender female --action "..." --clothing "..." \
        --base-url http://192.168.0.109/inference/v1

    # A non-Magnitude provider still works (prefix must be a Locus provider):
    python -m story_video_pipeline.rag.ingest_by_llm --rating nsfw --mode erotic ... \
        --model lmstudio:qwen3.5-4b-aggressive

    # Non-interactive (skip the review loop):
    python -m story_video_pipeline.rag.ingest_by_llm --rating nsfw --mode erotic ... --yes

    # Process at most N pending queue rows in one run (default: all):
    python -m story_video_pipeline.rag.ingest_by_llm --short-story-name the-urge \
        --rating nsfw --mode erotic --limit 5

Review loop keys:
    [a] approve the file as-is and ingest it
    [r] regenerate with the LLM (overwrites the file, re-parses it)
    [e] "I edited the file" — re-read it from disk and re-parse it
    [q] quit without ingesting
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from ..config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_REQUEST_TIMEOUT,
    MAGNITUDE_BASE_URL,
)
from ..llm import build_model, run_agent
from ..prompts import load_prompt
from ..rag_entries import (
    RagEntry,
    entries_csv_path,
    read_entries_csv,
    write_entries_csv,
)
from .config import default_docs_dir
from .config import NSFW_MODE_DISPLAY, SFW_MODE_DISPLAY
from .ingest import ingest_document
from .models import ActionDocument
from .parser import ParserError, load_document
from .store import RagStore

# The mode tags the parser accepts (per the §4 taxonomy in .config). The CLI
# derives its --mode choices from this set so it can never disagree with the
# parser, which rejects unknown mode headings at ingest time.
ALL_MODE_TAGS = frozenset(SFW_MODE_DISPLAY) | frozenset(NSFW_MODE_DISPLAY)

PROMPT_NAME = "rag-ingest"
DEFAULT_DOCS_DIR = default_docs_dir()

# Authoring one full 20-mode document is a single long generation (the
# prompt alone is ~5k tokens and the document ~5k tokens out), so the
# defaults here deliberately exceed Locus's agent-friendly 120 s / 4096
# token defaults. Override per run with --timeout / --max-tokens.
REQUEST_TIMEOUT = DEFAULT_REQUEST_TIMEOUT
MAX_TOKENS = DEFAULT_MAX_TOKENS
REASONING_EFFORT = DEFAULT_REASONING_EFFORT

_NAME_RE = re.compile(r"^name:\s*(.+?)\s*$", re.MULTILINE)
_SLUG_RE = re.compile(r"[^a-z0-9]+")


# ---------------------------------------------------------------------------
# Input / prompt construction
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GenerationInputs:
    """The inputs ``prompts/rag-ingest.md`` §I requires.

    ``rating`` and ``mode`` are required; ``gender``, ``action``, and
    ``clothing`` are optional and default to empty strings. ``mode`` must
    be one of the parser's configured mode tags (see :mod:`.config`).
    """

    gender: str = ""
    action: str = ""
    clothing: str = ""
    rating: str = ""
    mode: str = ""

    def validate(self) -> None:
        if self.rating not in ("sfw", "nsfw"):
            raise ValueError(f"rating must be 'sfw' or 'nsfw' (got {self.rating!r})")
        if self.mode not in ALL_MODE_TAGS:
            raise ValueError(
                f"mode must be one of {sorted(ALL_MODE_TAGS)} (got {self.mode!r})"
            )


def build_runtime_input(inp: GenerationInputs, *, story_short_name: str = "") -> str:
    """Build the runtime input block appended to the rag-ingest prompt.

    Mirrors the ``build_*_input`` helpers in ``story_video_pipeline.prompts``.
    """
    lines = ["## Runtime Input\n"]
    if story_short_name:
        lines.append(f"- story_short_name: {story_short_name}")
    if inp.gender:
        lines.append(f"- gender: {inp.gender}")
    if inp.action:
        lines.append(f"- action: {inp.action}")
    if inp.clothing:
        lines.append(f"- clothing: {inp.clothing}")
    lines.append(f"- rating: {inp.rating}")
    lines.append(f"- mode: {inp.mode}")
    lines.append("\nProduce the complete Markdown document defined in **O — Output** now.")
    lines.append("Return only the Markdown document itself (rules R15/G13): no preamble,")
    lines.append("no postscript, no code fences, no commentary.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Story queue integration (--short-story-name)
# ---------------------------------------------------------------------------


def story_docs_dir(story_short_name: str) -> Path:
    """Authored-docs directory of a story (``data/stories/<name>/rag_docs``)."""
    return default_docs_dir().parent / "stories" / story_short_name / "rag_docs"


def pending_story_entries(
    story_short_name: str,
    *,
    docs_dir: Path,
    rating: str = "",
    limit: int | None = None,
) -> tuple[list[RagEntry], Path] | None:
    """All pending rows of the story queue, in order, for ``rating``.

    A row is *pending* when its ``doc_name`` is empty or the document it
    names does not exist in ``docs_dir`` yet. Returns ``(entries, csv_path)``
    (possibly empty) or ``None`` when the queue file is missing.
    """
    csv_path = entries_csv_path(docs_dir)
    if not csv_path.exists():
        return None
    entries: list[RagEntry] = []
    for entry in read_entries_csv(csv_path):
        if entry.story_short_name != story_short_name:
            continue
        if rating and entry.rating and entry.rating != rating:
            continue
        if entry.doc_name and (docs_dir / f"{entry.doc_name}.md").exists():
            continue  # already authored
        entries.append(entry)
    if limit is not None:
        entries = entries[: max(0, limit)]
    return entries, csv_path


def slugify(value: str) -> str:
    return _SLUG_RE.sub("-", value.lower()).strip("-")


def extract_document(text: str) -> str:
    """Strip LLM wrapper noise so only the authored Markdown remains.

    Handles the two deviations models make despite R15/G13: wrapping the
    whole document in ```` ```markdown ```` fences, and prepending a
    one-line preamble before the ``---`` frontmatter delimiter.
    """
    text = text.strip()
    if text.startswith("```"):
        # Drop the opening fence line, then cut everything from the
        # closing fence onwards (documents themselves contain no backticks).
        text = text.split("\n", 1)[1] if "\n" in text else ""
        end = text.rfind("```")
        if end != -1:
            text = text[:end]
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip() == "---":
            return "\n".join(lines[index:]).strip() + "\n"
    return text.strip() + "\n"


def document_short_name(markdown: str, fallback: GenerationInputs) -> str:
    """Derive the document short name from its frontmatter ``name:``.

    Falls back to a slug of the generation inputs when the LLM omits the
    frontmatter name (R6 requires it, but models occasionally skip it).
    """
    match = _NAME_RE.search(markdown)
    if match:
        candidate = slugify(match.group(1))
        if candidate:
            return candidate
    parts = [p for p in (fallback.clothing, fallback.action) if p]
    if not parts:
        parts = [fallback.rating or "document"]
    return "-".join(slugify(part) for part in parts[:2]) or "document"


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def generate_document(
    inp: GenerationInputs,
    model: str,
    prompt_name: str = PROMPT_NAME,
    *,
    request_timeout: float = REQUEST_TIMEOUT,
    max_tokens: int = MAX_TOKENS,
    base_url: str | None = None,
    api_key: str | None = None,
    reasoning_effort: str | None = REASONING_EFFORT,
    story_short_name: str = "",
) -> str:
    """Call the LLM with the rag-ingest RISCOREG prompt; return Markdown.

    ``model`` is a Locus model string (``provider:model``), e.g.
    ``lmstudio:qwen3.5-4b-aggressive``, or a bare Magnitude model id such as
    ``hf:Qwara/...gguf`` (routed through Locus's generic ``openai-compatible``
    provider). ``base_url`` / ``api_key`` override the endpoint/credentials
    resolved by :func:`story_video_pipeline.llm.resolve_model`.
    ``reasoning_effort`` defaults to ``"none"``: Magnitude's default
    ``"high"`` reasoning effort spends the output budget on hidden reasoning
    before the document starts.
    """
    try:
        from locus import Agent
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("locus-sdk is required: pip install locus-sdk") from exc

    model_instance = build_model(
        model,
        base_url=base_url,
        api_key=api_key,
        request_timeout=request_timeout,
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
    )
    agent = Agent(model=model_instance, system_prompt=load_prompt(prompt_name))
    result = run_agent(agent, build_runtime_input(inp, story_short_name=story_short_name))

    message = (getattr(result, "message", "") or "").strip()
    if not message:
        raise RuntimeError(
            "LLM returned an empty response "
            f"(parse_error={getattr(result, 'parse_error', None)!r})"
        )
    return extract_document(message)


# ---------------------------------------------------------------------------
# Review
# ---------------------------------------------------------------------------


def check_file(path: Path) -> tuple[ActionDocument | None, str | None]:
    """Parse a saved file. Returns ``(doc, parse_error)``.

    The §9 validation gates are intentionally skipped for LLM-authored
    documents (the generated zone vocabulary cannot be constrained to the
    fixed vocabulary); only structural parse errors block ingestion.
    """
    try:
        doc = load_document(path)
    except (ParserError, OSError, UnicodeDecodeError) as exc:
        return None, str(exc)
    return doc, None


def _print_report(path: Path, doc: ActionDocument | None, error: str | None) -> None:
    size = path.stat().st_size if path.exists() else 0
    print(f"[saved] {path} ({size:,} bytes)")
    if error:
        print(f"[parse] ERROR: {error}")
        return
    assert doc is not None
    garments = sorted({g for b in doc.all_blocks() for s in b.steps for g in s.after_covered})
    print(
        f"[parse] OK — {len(doc.sfw_blocks)} SFW + {len(doc.nsfw_blocks)} NSFW mode blocks, "
        f"{len(doc.outfit_layers)} outfit layers, garments: {', '.join(garments)}"
    )
    print("[validate] skipped (validator disabled for ingest_by_llm)")


def review_loop(path: Path, regenerate, *, auto_approve: bool) -> bool:
    """Interactive review. Returns True only when the document was approved."""
    if auto_approve:
        doc, error = check_file(path)
        _print_report(path, doc, error)
        if error or doc is None:
            print("[abort] --yes was passed but the document does not parse; fix or regenerate it.")
            return False
        return True

    while True:
        doc, error = check_file(path)
        _print_report(path, doc, error)
        print(
            "\nReview the file (edit it in your editor if you want changes), then choose:\n"
            "  [a] approve and ingest into the RAG store\n"
            "  [r] regenerate with the LLM (overwrites the file)\n"
            "  [e] I edited the file — re-check it\n"
            "  [q] quit without ingesting"
        )
        try:
            choice = input("choice [a/r/e/q]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n[abort] no input; not ingested.")
            return False

        if choice in ("a", "approve"):
            if error or doc is None:
                print(
                    "[blocked] the document does not parse; fix it and choose [e], "
                    "or regenerate with [r]."
                )
                continue
            return True
        if choice in ("r", "regenerate"):
            print("[regenerate] calling the LLM again...")
            regenerate()
            continue
        if choice in ("e", "edit", "recheck"):
            continue  # loop re-reads the file from disk
        if choice in ("q", "quit"):
            print("[abort] not ingested.")
            return False
        print(f"unknown choice {choice!r}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ingest_by_llm",
        description=(
            "Author an action+outfit RAG document with the LLM "
            "(prompts/rag-ingest.md), review it, then ingest it."
        ),
    )
    parser.add_argument("--gender", default="", help="e.g. female / male / non-binary (optional; filled from the story queue when --short-story-name is given)")
    parser.add_argument("--action", default="", help='action verb phrase, e.g. "sits down on chair" (optional; filled from the story queue when --short-story-name is given)')
    parser.add_argument("--clothing", default="", help='clothing set, e.g. "Telangana silk-cotton saree" (optional; filled from the story queue when --short-story-name is given)')
    parser.add_argument(
        "--short-story-name",
        default="",
        help=(
            "story slug (e.g. the-urge): defaults the docs dir to "
            "data/stories/<name>/rag_docs and processes every pending "
            "row of the story's to_be_ingested.txt queue in order"
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="max number of pending queue rows to process in one run (default: all)",
    )
    parser.add_argument("--rating", required=True, choices=["sfw", "nsfw"], help="outfit depth / explicitness input")
    parser.add_argument(
        "--mode",
        required=True,
        choices=sorted(ALL_MODE_TAGS),
        help="movement style / mood taxonomy tag (must be a configured mode; see rag/config.py)",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"LLM model id (default: {DEFAULT_MODEL}; Magnitude model ids are routed through the openai-compatible provider)",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help=(
            "OpenAI-compatible endpoint for the model "
            f"(default: MAGNITUDE_BASE_URL or {MAGNITUDE_BASE_URL}; e.g. a local "
            "http://127.0.0.1:10100/inference/v1)"
        ),
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help=(
            "API key for the endpoint "
            "(default: MAGNITUDE_API_KEY, else the OpenCode config key for the "
            "MAGNITUDE_BASE_URL endpoint, else none)"
        ),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=REQUEST_TIMEOUT,
        help=f"per-request timeout in seconds (default: {REQUEST_TIMEOUT:.0f})",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=MAX_TOKENS,
        help=f"max tokens to generate (default: {MAX_TOKENS})",
    )
    parser.add_argument(
        "--reasoning-effort",
        default=REASONING_EFFORT,
        help=(
            "Magnitude reasoning effort: none/low/medium/high/xhigh, or 'server' "
            f"for the server default (default: {REASONING_EFFORT}; the authoring "
            "prompt is one long generation and the server's default 'high' "
            "spends the output budget on hidden reasoning)"
        ),
    )
    parser.add_argument(
        "--docs-dir",
        default=None,
        help=(
            "output directory for the generated document "
            f"(default: {DEFAULT_DOCS_DIR}, or data/stories/<short-story-name>/rag_docs "
            "when --short-story-name is given)"
        ),
    )
    parser.add_argument("--chroma-dir", default=None, help="RAG store directory (default: RAG_CHROMA_DIR or ./data/chroma_rag)")
    parser.add_argument("--prompt", default=PROMPT_NAME, help=f"RISCOREG prompt name under prompts/ (default: {PROMPT_NAME})")
    parser.add_argument("-y", "--yes", action="store_true", help="skip the review loop and ingest immediately")
    return parser.parse_args(argv)


def _process_document(
    *,
    inp: GenerationInputs,
    out_path: Path,
    model: str,
    prompt_name: str,
    request_timeout: float,
    max_tokens: int,
    base_url: str | None,
    api_key: str | None,
    reasoning_effort: str | None,
    story_short_name: str,
    auto_approve: bool,
) -> tuple[Path, str, bool]:
    """Generate -> save -> review one document.

    Returns ``(out_path, short_name, approved)``; ``out_path`` may differ
    from the input when a review-time regeneration changes the derived
    short name (callers must use the returned path for ingestion).
    ``approved`` is False when the review loop rejected the document
    (user quit, or ``--yes`` with a document that does not parse).
    """
    print(
        f"[generate] model={model} prompt=prompts/{prompt_name}.md "
        f"timeout={request_timeout:.0f}s max_tokens={max_tokens} "
        f"reasoning_effort={reasoning_effort or 'server'}"
    )
    markdown = generate_document(
        inp,
        model,
        prompt_name,
        request_timeout=request_timeout,
        max_tokens=max_tokens,
        base_url=base_url,
        api_key=api_key,
        reasoning_effort=reasoning_effort,
        story_short_name=story_short_name,
    )

    # Save to <docs-dir>/<short-name>.md; the short name is derived from
    # the generated frontmatter, so it may differ from the queued
    # doc_name. Review-time regenerations are re-saved under the fresh
    # short name.
    short_name = document_short_name(markdown, inp)
    out_path = out_path.parent / f"{short_name}.md"
    out_path.write_text(markdown, encoding="utf-8")

    def regenerate() -> None:
        fresh = generate_document(
            inp,
            model,
            prompt_name,
            request_timeout=request_timeout,
            max_tokens=max_tokens,
            base_url=base_url,
            api_key=api_key,
            reasoning_effort=reasoning_effort,
            story_short_name=story_short_name,
        )
        nonlocal short_name
        short_name = document_short_name(fresh, inp)
        out_path.write_text(fresh, encoding="utf-8")
        print(f"[regenerated] {out_path}")

    approved = review_loop(out_path, regenerate, auto_approve=auto_approve)
    if not approved:
        # The file was generated and saved but not approved (rejected in the
        # review loop, or --yes with a document that does not parse). The
        # caller skips ingestion for this document.
        return out_path, short_name, False
    return out_path, short_name, True


def main(argv: list[str] | None = None) -> int:
    # Generated docs and parse messages contain unicode arrows (→).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = parse_args(argv)

    # --short-story-name: process the story queue row by row instead of a
    # single explicit-input document.
    story_short_name = args.short_story_name.strip()
    docs_dir_value = args.docs_dir or (
        str(story_docs_dir(story_short_name)) if story_short_name else str(DEFAULT_DOCS_DIR)
    )
    docs_dir = Path(docs_dir_value)
    docs_dir.mkdir(parents=True, exist_ok=True)

    store = RagStore(args.chroma_dir)
    failed_rows: list[str] = []

    if story_short_name:
        pending = pending_story_entries(
            story_short_name, docs_dir=docs_dir, rating=args.rating, limit=args.limit
        )
        if pending is None:
            print(f"[story] no queue file at {entries_csv_path(docs_dir)}")
            return 1
        entries, csv_path = pending
        if not entries:
            print(f"[story] no pending rows for '{story_short_name}' (rating={args.rating})")
            return 0
        print(f"[story] {len(entries)} pending row(s) for '{story_short_name}' (rating={args.rating})")

        all_entries = read_entries_csv(csv_path)
        for index, entry in enumerate(entries, 1):
            print(
                f"\n[queue] {index}/{len(entries)} row {entry.entry_id}: "
                f"action='{entry.action[:60]}...' clothing='{entry.clothing[:60]}...'"
            )
            row_inp = GenerationInputs(
                gender=entry.gender,
                action=entry.action,
                clothing=entry.clothing,
                rating=entry.rating or args.rating,
                mode=args.mode,
            )
            try:
                row_inp.validate()
                try:
                    out_path, short_name, approved = _process_document(
                        inp=row_inp,
                        out_path=docs_dir / f"{entry.entry_id}.md",
                        model=args.model,
                        prompt_name=args.prompt,
                        request_timeout=args.timeout,
                        max_tokens=args.max_tokens,
                        base_url=args.base_url,
                        api_key=args.api_key,
                        reasoning_effort=args.reasoning_effort,
                        story_short_name=story_short_name,
                        auto_approve=args.yes,
                    )
                except KeyboardInterrupt:
                    print("\n[queue] interrupted; stopping after this row.")
                    break
                if not approved:
                    print(f"[queue] {entry.entry_id}: not approved; not ingested")
                    continue
            except Exception as exc:  # noqa: BLE001 - one bad row never aborts the queue
                print(f"[queue] FAILED {entry.entry_id}: {exc}")
                failed_rows.append(entry.entry_id)
                continue

            # Ingest through the regular ingest.py pipeline (validation disabled).
            result = ingest_document(out_path, store, validate=False)
            for name in result.ingested:
                print(f"[ingest] OK {name} ({result.chunk_counts[name]} chunks)")
            for path, errors in result.failed.items():
                print(f"[ingest] FAILED {path}")
                for message in errors:
                    print(f"    - {message}")
            if result.ingested:
                ingested_any = True

            # Queue bookkeeping: stamp the authored doc_name onto the row
            # that fed this document so later runs skip it.
            if result.ingested:
                for existing in all_entries:
                    if existing.entry_id == entry.entry_id:
                        existing.doc_name = short_name
                        break
                write_entries_csv(csv_path, all_entries)
                print(f"[story] marked {entry.entry_id} ingested (doc_name={short_name})")
        if failed_rows:
            print(f"[queue] failed rows: {', '.join(failed_rows)}")
        return 1 if failed_rows else 0

    # Single-document mode (no --short-story-name): explicit generation
    # inputs, one LLM call, one review loop.
    inp = GenerationInputs(
        gender=args.gender,
        action=args.action,
        clothing=args.clothing,
        rating=args.rating,
        mode=args.mode,
    )
    inp.validate()

    out_path, short_name, approved = _process_document(
        inp=inp,
        out_path=docs_dir / "document.md",
        model=args.model,
        prompt_name=args.prompt,
        request_timeout=args.timeout,
        max_tokens=args.max_tokens,
        base_url=args.base_url,
        api_key=args.api_key,
        reasoning_effort=args.reasoning_effort,
        story_short_name="",
        auto_approve=args.yes,
    )
    if not approved:
        print(f"[abort] {out_path.name} was not approved; not ingested")
        return 1

    # Ingest through the regular ingest.py pipeline (validation disabled).
    result = ingest_document(out_path, store, validate=False)
    for name in result.ingested:
        print(f"[ingest] OK {name} ({result.chunk_counts[name]} chunks)")
    for path, errors in result.failed.items():
        print(f"[ingest] FAILED {path}")
        for message in errors:
            print(f"    - {message}")
    return 1 if result.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())