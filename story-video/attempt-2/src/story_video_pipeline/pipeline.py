"""Pipeline runner.

Implemented steps (SPEC-V3.md artifact chain + RAG bridge):
- parse-story: story.txt -> <story>/jsons/parse-story.json
- scenes: parsed-story.json -> <story>/jsons/scenes.json
- scene-beats: scenes.json -> <story>/jsons/scene-beats.json
- coverage-segments: scene-beats.json -> <story>/jsons/coverage-segments.json (rule-based)
- rag-prep (Stage 1): coverage-segments -> <story>/rag_docs/to_be_ingested.txt (CSV)
- rag-ingest (Stage 1): CSV queue -> <story>/rag_docs/*.md + shared RAG store (no review)
- h3-render-plan (Stage 2): coverage + beats -> <story>/jsons/render-plan.json
  (deterministic, structural, no RAG; hybrid RAG search moves to h3-prompts)
- h3-prompts (Stage 2): render plan + coverage/beats/scenes + RAG grounding ->
  <story>/jsons/h3-prompts.json (per-unit delivery mode + hybrid search first,
  then one H3 prompt per render unit via prompts/h3-prompts.md)

Everything a story produces (JSON artifacts, RAG queue, authored RAG docs)
lives inside its own folder ``<base_dir>/<story>/``. The RAG store is the one
exception: it is shared at ``data/chroma_rag`` (override: RAG_CHROMA_DIR or
``--chroma-dir``).

Still to come: clips -> edit-plan -> final.mp4.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from story_video_pipeline.config import DEFAULT_CONTENT_RATING, DEFAULT_MODEL, default_base_dir
from story_video_pipeline.steps.coverage_segments import CoverageSegmentsInput, plan_coverage_segments
from story_video_pipeline.steps.h3_prompts import H3PromptsInput, generate_h3_prompts
from story_video_pipeline.steps.h3_render_plan import H3RenderPlanInput, plan_h3_render_plan
from story_video_pipeline.steps.parse_story import ParseStoryInput, parse_story
from story_video_pipeline.steps.rag_ingest import RagIngestInput, ingest_rag_entries
from story_video_pipeline.steps.rag_prep import RagPrepInput, prepare_rag_entries
from story_video_pipeline.steps.scene_beats import SceneBeatsInput, plan_scene_beats
from story_video_pipeline.steps.scenes import ScenesInput, plan_scenes

PIPELINE_ORDER = [
    "parse-story",
    "scenes",
    "scene-beats",
    "coverage-segments",
    "rag-prep",
    "rag-ingest",
    "h3-render-plan",
    "h3-prompts",
]


@dataclass
class PipelineContext:
    """Shared context passed through pipeline steps."""

    story_short_name: str
    rating: str = DEFAULT_CONTENT_RATING
    base_dir: Path = field(default_factory=default_base_dir)
    model: str = DEFAULT_MODEL
    base_url: str | None = None
    api_key: str | None = None
    docs_dir: Path | None = None
    chroma_dir: Path | None = None
    top_k: int = 5
    mode: str | None = None

    @property
    def content_rating(self) -> str:
        """Alias for ``rating`` (legacy name used in step inputs)."""
        return self.rating

    @content_rating.setter
    def content_rating(self, value: str) -> None:
        self.rating = value

    @property
    def delivery_mode(self) -> str | None:
        """Alias for ``mode`` (delivery-mode override)."""
        return self.mode

    @delivery_mode.setter
    def delivery_mode(self, value: str | None) -> None:
        self.mode = value

    @property
    def story_dir(self) -> Path:
        return self.base_dir / self.story_short_name

    @property
    def story_path(self) -> Path:
        return self.story_dir / "story.txt"

    @property
    def jsons_dir(self) -> Path:
        return self.story_dir / "jsons"


class StoryVideoPipeline:
    """Local-first story-to-video pipeline.

    Implemented steps (story outputs stay inside ``<base_dir>/<story>/``; the
    RAG store is shared at ``data/chroma_rag`` by default):
    - parse-story: story.txt -> jsons/parse-story.json
    - scenes: parsed-story.json -> jsons/scenes.json
    - scene-beats: scenes.json -> jsons/scene-beats.json
    - coverage-segments: scene-beats.json -> jsons/coverage-segments.json (rule-based)
    - rag-prep: coverage-segments -> rag_docs/to_be_ingested.txt (Stage 1, CSV)
    - rag-ingest: CSV queue -> LLM-authored docs in rag_docs/ + shared store (Stage 1, no review)
    - h3-render-plan: coverage + beats -> jsons/render-plan.json (Stage 2, deterministic, no RAG)
    - h3-prompts: render plan + beats + RAG grounding -> jsons/h3-prompts.json (Stage 2, LLM per unit)
    """

    def __init__(self, context: PipelineContext):
        self.context = context
        self.results: dict[str, Any] = {}

    def run_parse_story(self):
        result = parse_story(
            ParseStoryInput(
                story_short_name=self.context.story_short_name,
                content_rating=self.context.rating,
                base_dir=self.context.base_dir,
                model=self.context.model,
                base_url=self.context.base_url,
                api_key=self.context.api_key,
            )
        )
        self.results["parse-story"] = result
        return result

    def run_scenes(self):
        result = plan_scenes(
            ScenesInput(
                story_short_name=self.context.story_short_name,
                content_rating=self.context.rating,
                base_dir=self.context.base_dir,
                model=self.context.model,
                base_url=self.context.base_url,
                api_key=self.context.api_key,
            )
        )
        self.results["scenes"] = result
        return result

    def run_scene_beats(self):
        result = plan_scene_beats(
            SceneBeatsInput(
                story_short_name=self.context.story_short_name,
                content_rating=self.context.rating,
                base_dir=self.context.base_dir,
                delivery_mode=self.context.delivery_mode,
                model=self.context.model,
                base_url=self.context.base_url,
                api_key=self.context.api_key,
            )
        )
        self.results["scene-beats"] = result
        return result

    def run_coverage_segments(self):
        result = plan_coverage_segments(
            CoverageSegmentsInput(
                story_short_name=self.context.story_short_name,
                content_rating=self.context.rating,
                base_dir=self.context.base_dir,
                model=self.context.model,
                base_url=self.context.base_url,
                api_key=self.context.api_key,
            )
        )
        self.results["coverage-segments"] = result
        return result

    def run_rag_prep(self):
        """Stage 1a: derive <story>/rag_docs/to_be_ingested.txt (deterministic)."""
        result = prepare_rag_entries(
            RagPrepInput(
                story_short_name=self.context.story_short_name,
                content_rating=self.context.rating,
                base_dir=self.context.base_dir,
                docs_dir=self.context.docs_dir,
            )
        )
        self.results["rag-prep"] = result
        return result

    def run_rag_ingest(self, *, force: bool = False, limit: int | None = None):
        """Stage 1b: LLM-author docs into <story>/rag_docs and ingest into the shared RAG store."""
        result = ingest_rag_entries(
            RagIngestInput(
                story_short_name=self.context.story_short_name,
                content_rating=self.context.rating,
                base_dir=self.context.base_dir,
                docs_dir=self.context.docs_dir,
                chroma_dir=self.context.chroma_dir,
                model=self.context.model,
                base_url=self.context.base_url,
                api_key=self.context.api_key,
                force=force,
                limit=limit,
            )
        )
        self.results["rag-ingest"] = result
        return result

    def run_h3_render_plan(self):
        """Stage 2: build structural render units (deterministic, no RAG)."""
        result = plan_h3_render_plan(
            H3RenderPlanInput(
                story_short_name=self.context.story_short_name,
                content_rating=self.context.rating,
                base_dir=self.context.base_dir,
                model=self.context.model,
                base_url=self.context.base_url,
                api_key=self.context.api_key,
            )
        )
        self.results["h3-render-plan"] = result
        return result

    def run_h3_prompts(
        self,
        *,
        top_k: int | None = None,
        rating: str | None = None,
        mode: str | None = None,
        delivery_mode: str | None = None,
    ):
        """Stage 2: RAG-ground each render unit and write its H3 prompt.

        ``rating`` sets the story content rating (fallback unit rating for
        render units without a linked CSV row). ``mode`` (alias
        ``delivery_mode``) is the explicit delivery-mode override applied to
        every render unit.
        """
        effective_rating = self.context.rating if rating is None else rating
        selected_mode = mode if mode is not None else delivery_mode
        effective_mode = self.context.mode if selected_mode is None else selected_mode
        result = generate_h3_prompts(
            H3PromptsInput(
                story_short_name=self.context.story_short_name,
                content_rating=effective_rating,
                base_dir=self.context.base_dir,
                docs_dir=self.context.docs_dir,
                chroma_dir=self.context.chroma_dir,
                top_k=self.context.top_k if top_k is None else top_k,
                delivery_mode=effective_mode,
                model=self.context.model,
                base_url=self.context.base_url,
                api_key=self.context.api_key,
            )
        )
        self.results["h3-prompts"] = result
        return result

    def run(
        self,
        *,
        up_to: str = "h3-prompts",
        force_rag_ingest: bool = False,
        top_k: int | None = None,
        rating: str | None = None,
        mode: str | None = None,
        delivery_mode: str | None = None,
    ):
        """Run the pipeline up to the named step.

        ``rating`` sets the story content rating for every step; ``mode``
        (alias ``delivery_mode``) overrides the delivery mode for all render
        units in ``h3-prompts``.
        """
        if up_to not in PIPELINE_ORDER:
            raise ValueError(f"Unknown/unsupported step: {up_to}. Supported: {PIPELINE_ORDER}")

        selected_mode = mode if mode is not None else delivery_mode
        if rating is not None:
            self.context.rating = rating
        if selected_mode is not None:
            self.context.mode = selected_mode

        for step in PIPELINE_ORDER:
            if step == "parse-story":
                self.run_parse_story()
            elif step == "scenes":
                self.run_scenes()
            elif step == "scene-beats":
                self.run_scene_beats()
            elif step == "coverage-segments":
                self.run_coverage_segments()
            elif step == "rag-prep":
                self.run_rag_prep()
            elif step == "rag-ingest":
                self.run_rag_ingest(force=force_rag_ingest)
            elif step == "h3-render-plan":
                self.run_h3_render_plan()
            elif step == "h3-prompts":
                self.run_h3_prompts(top_k=top_k)
            if step == up_to:
                break
        return self.results
