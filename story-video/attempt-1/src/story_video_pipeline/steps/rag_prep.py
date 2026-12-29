"""Stage 1a: rag-prep (deterministic).

Reads parsed-story/scenes/scene-beats/coverage-segments and writes the RAG
ingestion queue ``<story>/rag_docs/to_be_ingested.txt`` (CSV). Each row is
one action+outfit document spec derived from a beat: subject, clothing,
action, environment, rating, plus the RAG ``query`` and provenance IDs.

Everything for the story stays inside its folder:
``<base_dir>/<story>/rag_docs/to_be_ingested.txt``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.rag.config import story_rag_docs_dir
from story_video_pipeline.rag_entries import (
    RagEntry,
    derive_rag_entries,
    entries_csv_path,
    merge_story_entries,
    read_entries_csv,
    write_entries_csv,
)
from story_video_pipeline.schemas import (
    Beat,
    CoverageSegment,
    ParsedStory,
    Scene,
)


class RagPrepInput(BaseModel):
    """Inputs for the rag-prep step."""

    story_short_name: str = Field(description="Story folder/slug, e.g. 'rice-fields'.")
    content_rating: str = "sfw"
    base_dir: Path = Field(description="Workspace root containing the story folder.")
    docs_dir: Path | None = Field(
        default=None,
        description="Override for the RAG docs dir (default: <story>/rag_docs).",
    )
    model: str = ""  # unused; deterministic step
    base_url: str | None = None  # unused; deterministic step
    api_key: str | None = None  # unused; deterministic step


@dataclass
class RagPrepResult:
    story_short_name: str
    output_path: Path
    entries: list[RagEntry]
    all_entries: list[RagEntry]


def _load_story_artifacts(
    base_dir: Path, story_short_name: str
) -> tuple[ParsedStory, list[Scene], list[Beat], list[CoverageSegment], str]:
    jsons = base_dir / story_short_name / "jsons"
    parsed_story = ParsedStory.model_validate(
        json.loads((jsons / "parse-story.json").read_text(encoding="utf-8"))
    )
    scenes = [
        Scene.model_validate(item)
        for item in json.loads((jsons / "scenes.json").read_text(encoding="utf-8"))
    ]
    beats = [
        Beat.model_validate(item)
        for item in json.loads((jsons / "scene-beats.json").read_text(encoding="utf-8"))
    ]
    segments = [
        CoverageSegment.model_validate(item)
        for item in json.loads((jsons / "coverage-segments.json").read_text(encoding="utf-8"))
    ]
    story_path = base_dir / story_short_name / "story.txt"
    story_text = story_path.read_text(encoding="utf-8") if story_path.exists() else ""
    return parsed_story, scenes, beats, segments, story_text


def prepare_rag_entries(inp: RagPrepInput) -> RagPrepResult:
    """Derive RAG entries for this story and write them to its CSV queue."""
    parsed_story, scenes, beats, segments, story_text = _load_story_artifacts(
        inp.base_dir, inp.story_short_name
    )
    entries = derive_rag_entries(
        story_short_name=inp.story_short_name,
        content_rating=inp.content_rating,
        parsed_story=parsed_story,
        scenes=scenes,
        beats=beats,
        coverage_segments=segments,
        story_text=story_text,
    )

    story_dir = Path(inp.base_dir) / inp.story_short_name
    docs_dir = Path(inp.docs_dir) if inp.docs_dir else story_rag_docs_dir(story_dir)
    csv_path = entries_csv_path(docs_dir)
    existing = read_entries_csv(csv_path)
    merged = merge_story_entries(existing, inp.story_short_name, entries)
    write_entries_csv(csv_path, merged)

    story_entries = [e for e in merged if e.story_short_name == inp.story_short_name]
    return RagPrepResult(
        story_short_name=inp.story_short_name,
        output_path=csv_path,
        entries=story_entries,
        all_entries=merged,
    )
