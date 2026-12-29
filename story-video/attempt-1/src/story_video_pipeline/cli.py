"""Command-line interface for the story-video pipeline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from story_video_pipeline.config import (
    DEFAULT_CONTENT_RATING,
    DEFAULT_MODEL,
    MAGNITUDE_BASE_URL,
    default_base_dir,
)
from story_video_pipeline.pipeline import (
    PIPELINE_ORDER,
    PipelineContext,
    StoryVideoPipeline,
)


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--story-short-name", required=True, help="Story folder slug (e.g. rice-fields)")
    parser.add_argument(
        "--rating",
        "--content-rating",
        dest="rating",
        default=DEFAULT_CONTENT_RATING,
        choices=["sfw", "nsfw"],
        help=(
            "Content rating: story rating and fallback unit rating for render units without "
            f"a linked CSV row (default: {DEFAULT_CONTENT_RATING}); alias: --content-rating"
        ),
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Locus model string or bare Magnitude model id (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help=(
            f"LLM endpoint override (default: MAGNITUDE_BASE_URL or {MAGNITUDE_BASE_URL}; "
            "use http://192.168.0.109/inference/v1 when Magnitude runs locally)"
        ),
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help=(
            "LLM API key override (default: MAGNITUDE_API_KEY, else the key OpenCode "
            "stores for the endpoint; not needed on 127.0.0.1)"
        ),
    )
    parser.add_argument(
        "--base-dir",
        default=None,
        help=(
            "Directory containing story folders (default: STORY_VIDEO_STORIES_DIR "
            f"or {default_base_dir()})"
        ),
    )


def _add_rag_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--docs-dir",
        default=None,
        help="Override the story's RAG docs dir (default: <story>/rag_docs)",
    )
    parser.add_argument(
        "--chroma-dir",
        default=None,
        help="Override the shared RAG store dir (default: RAG_CHROMA_DIR or ./data/chroma_rag)",
    )


def _add_delivery_mode_arg(parser: argparse.ArgumentParser, *, help_text: str) -> None:
    parser.add_argument(
        "--mode",
        "--delivery-mode",
        dest="mode",
        default=None,
        help=help_text,
    )


def _add_h3_prompts_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Hybrid RAG hits per linked query row (default: 5)",
    )
    _add_delivery_mode_arg(
        parser,
        help_text=(
            "Delivery-mode override for every render unit (one of the SFW/NSFW mode "
            "taxonomy tags; must match each unit's rating branch). Default: classify per "
            "render unit from covered beats, falling back to 'normal'. Alias: "
            "--delivery-mode. Not the render-unit mode (text/image/...)."
        ),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="story_video_pipeline", description="Story-to-video pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    parse = sub.add_parser("parse-story", help="Parse story.txt into jsons/parse-story.json")
    _add_common_args(parse)

    scenes_cmd = sub.add_parser("scenes", help="Plan scenes.json from parse-story.json")
    _add_common_args(scenes_cmd)

    beats_cmd = sub.add_parser("scene-beats", help="Plan scene-beats.json from scenes.json")
    _add_common_args(beats_cmd)
    _add_delivery_mode_arg(
        beats_cmd,
        help_text=(
            "Delivery-mode override for beat wardrobe/description planning (one of the "
            "SFW/NSFW mode taxonomy tags; must match --rating's branch). Empty = no "
            "delivery-mode bias. Alias: --delivery-mode. Not the render-unit mode "
            "(text/image/...)."
        ),
    )

    cov_cmd = sub.add_parser("coverage-segments", help="Build coverage-segments.json (rule-based shot planner)")
    _add_common_args(cov_cmd)

    prep_cmd = sub.add_parser(
        "rag-prep",
        help="Stage 1: derive <story>/rag_docs/to_be_ingested.txt (CSV) from coverage-segments",
    )
    _add_common_args(prep_cmd)
    _add_rag_args(prep_cmd)

    ingest_cmd = sub.add_parser(
        "rag-ingest",
        help="Stage 1: LLM-author docs into <story>/rag_docs and ingest into the shared RAG store (no review)",
    )
    _add_common_args(ingest_cmd)
    _add_rag_args(ingest_cmd)
    ingest_cmd.add_argument("--force", action="store_true", help="re-author documents even if doc_name exists")
    ingest_cmd.add_argument("--limit", type=int, default=None, help="max number of queue rows to process")

    plan_cmd = sub.add_parser(
        "h3-render-plan",
        help="Stage 2: build jsons/render-plan.json (one render unit per shot; deterministic, no RAG)",
    )
    _add_common_args(plan_cmd)

    prompts_cmd = sub.add_parser(
        "h3-prompts",
        help="Stage 2: RAG-ground each render unit and write jsons/h3-prompts.json (LLM per unit)",
    )
    _add_common_args(prompts_cmd)
    _add_rag_args(prompts_cmd)
    _add_h3_prompts_args(prompts_cmd)

    run = sub.add_parser("run", help="Run pipeline up to a step")
    _add_common_args(run)
    _add_rag_args(run)
    _add_h3_prompts_args(run)
    run.add_argument(
        "--up-to",
        default="h3-prompts",
        choices=PIPELINE_ORDER,
        help="Run pipeline up to this step (default: h3-prompts)",
    )
    run.add_argument("--force-rag-ingest", action="store_true", help="re-author RAG docs even if doc_name exists")
    return parser


def _print_rag_prep(result) -> None:
    print(f"Wrote: {result.output_path}")
    print(f"Entries for {result.story_short_name}: {len(result.entries)}")
    for entry in result.entries:
        print(
            f"  {entry.entry_id}: [{entry.rating}] {entry.subject} ({entry.gender}) | "
            f"{entry.action} | {entry.clothing} | env={entry.environment}"
        )


def _print_rag_ingest(result) -> int:
    batch = result.batch
    print(f"Queue: {result.output_path}")
    for name in batch.authored:
        print(f"  authored+ingested {name}")
    for name in batch.reused:
        print(f"  reused+ingested   {name}")
    for entry_id, errors in batch.failed.items():
        print(f"  FAILED {entry_id}")
        for error in errors:
            print(f"    - {error}")
    if not batch.authored and not batch.reused and not batch.failed:
        print("  nothing to do (queue is empty for this story)")
    print(f"total: {len(batch.authored)} authored, {len(batch.reused)} reused, {len(batch.failed)} failed")
    return 1 if batch.failed else 0


def _print_render_plan(result) -> None:
    print(f"Wrote: {result.output_path}")
    for unit in result.render_units:
        print(
            f"  {unit.render_unit_id}: shot {unit.shot_id}, {unit.duration}s "
            f"({unit.effective_duration_seconds}s effective), "
            f"{len(unit.character_wardrobe_refs)} wardrobe ref(s)"
        )


def _print_h3_prompts(result) -> None:
    print(f"Wrote: {result.output_path}")
    for entry in result.entries:
        hits = sum(len(query.matches) for query in entry.rag_grounding)
        errors = [query.error for query in entry.rag_grounding if query.error]
        print(
            f"  {entry.render_unit_id}: {entry.duration}s mode={entry.mode} "
            f"delivery_mode={result.delivery_modes.get(entry.render_unit_id, '')} "
            f"{len(entry.rag_grounding)} query(ies), {hits} hit(s)"
            + (f", {len(errors)} grounding note(s)" if errors else "")
        )


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    base_dir = Path(args.base_dir).resolve() if args.base_dir else default_base_dir()
    ctx = PipelineContext(
        story_short_name=args.story_short_name,
        rating=args.rating,
        base_dir=base_dir,
        model=args.model,
        base_url=args.base_url,
        api_key=args.api_key,
        docs_dir=Path(args.docs_dir).resolve() if getattr(args, "docs_dir", None) else None,
        chroma_dir=Path(args.chroma_dir).resolve() if getattr(args, "chroma_dir", None) else None,
        top_k=getattr(args, "top_k", 5),
        mode=getattr(args, "mode", None),
    )
    pipeline = StoryVideoPipeline(ctx)

    if args.command == "parse-story":
        result = pipeline.run_parse_story()
        print(f"Wrote: {result.output_path}")
        print(json.dumps(result.parsed.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0

    if args.command == "scenes":
        result = pipeline.run_scenes()
        print(f"Wrote: {result.output_path}")
        print(json.dumps([s.model_dump(mode="json") for s in result.scenes], ensure_ascii=False, indent=2))
        return 0

    if args.command == "scene-beats":
        result = pipeline.run_scene_beats()
        print(f"Wrote: {result.output_path}")
        print(json.dumps([b.model_dump(mode="json") for b in result.beats], ensure_ascii=False, indent=2))
        return 0

    if args.command == "coverage-segments":
        result = pipeline.run_coverage_segments()
        print(f"Wrote: {result.output_path}")
        print(json.dumps([s.model_dump(mode="json") for s in result.coverage_segments], ensure_ascii=False, indent=2))
        return 0

    if args.command == "rag-prep":
        _print_rag_prep(pipeline.run_rag_prep())
        return 0

    if args.command == "rag-ingest":
        return _print_rag_ingest(pipeline.run_rag_ingest(force=args.force, limit=args.limit))

    if args.command == "h3-render-plan":
        _print_render_plan(pipeline.run_h3_render_plan())
        return 0

    if args.command == "h3-prompts":
        _print_h3_prompts(pipeline.run_h3_prompts())
        return 0

    if args.command == "run":
        results = pipeline.run(
            up_to=args.up_to,
            force_rag_ingest=args.force_rag_ingest,
            top_k=args.top_k,
            rating=args.rating,
            mode=args.mode,
        )
        rc = 0
        for name, result in results.items():
            output_path = getattr(result, "output_path", None)
            if name == "rag-ingest":
                rc = _print_rag_ingest(result) or rc
            elif name == "h3-render-plan":
                _print_render_plan(result)
            elif name == "h3-prompts":
                _print_h3_prompts(result)
            elif output_path:
                print(f"[{name}] Wrote: {output_path}")
        return rc

    parser.error(f"Unknown command: {args.command}")
    return 2
