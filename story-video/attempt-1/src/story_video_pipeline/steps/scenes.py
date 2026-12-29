"""Step 2: scenes.

Reads `{story_short_name}/jsons/parse-story.json` (+ story.txt) and emits
`{story_short_name}/jsons/scenes.json` (array of Scene objects).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.config import DEFAULT_MODEL
from story_video_pipeline.llm import build_model, run_agent
from story_video_pipeline.prompts import build_scenes_input, load_prompt
from story_video_pipeline.schemas import ParsedStory, Scene, ScenesOutput


class ScenesInput(BaseModel):
    """Inputs for the scenes step."""

    story_short_name: str = Field(description="Story folder/slug, e.g. 'rice-fields'.")
    content_rating: str = Field(description="Content rating: 'sfw' or 'nsfw'.")
    base_dir: Path = Field(description="Workspace root containing the story folder.")
    model: str = Field(
        default=DEFAULT_MODEL,
        description="Locus model string or bare Magnitude model id. Default is the Magnitude model.",
    )
    base_url: str | None = Field(
        default=None,
        description="LLM endpoint override (default: Magnitude, see story_video_pipeline.llm).",
    )
    api_key: str | None = Field(
        default=None,
        description="LLM API key override (default: MAGNITUDE_API_KEY or OpenCode config).",
    )


@dataclass
class ScenesResult:
    story_short_name: str
    content_rating: str
    parsed_story_path: Path
    output_path: Path
    scenes: list[Scene]
    raw_message: str


def _validate_inputs(inp: ScenesInput) -> tuple[Path, Path]:
    if not inp.story_short_name or not inp.story_short_name.strip():
        raise ValueError("story_short_name is required")
    rating = inp.content_rating.strip().lower()
    if rating not in {"sfw", "nsfw"}:
        raise ValueError("content_rating must be 'sfw' or 'nsfw'")
    inp.content_rating = rating

    story_path = inp.base_dir / inp.story_short_name / "story.txt"
    if not story_path.exists():
        raise FileNotFoundError(f"Story file not found: {story_path}")
    parsed_story_path = inp.base_dir / inp.story_short_name / "jsons" / "parse-story.json"
    if not parsed_story_path.exists():
        raise FileNotFoundError(
            f"parse-story.json not found: {parsed_story_path}. Run parse-story first."
        )
    return story_path, parsed_story_path


def _build_agent(model: str, *, base_url: str | None = None, api_key: str | None = None):
    # Imported lazily so the module is importable without locus-sdk installed.
    from locus import Agent

    return Agent(
        model=build_model(model, base_url=base_url, api_key=api_key),
        system_prompt=load_prompt("scenes"),
        output_schema=ScenesOutput,
    )


def plan_scenes(inp: ScenesInput) -> ScenesResult:
    """Run the scenes step and write the JSON artifact."""
    story_path, parsed_story_path = _validate_inputs(inp)
    story_text = story_path.read_text(encoding="utf-8")
    parsed_story_json = parsed_story_path.read_text(encoding="utf-8")
    parsed_story = ParsedStory.model_validate(json.loads(parsed_story_json))

    agent = _build_agent(inp.model, base_url=inp.base_url, api_key=inp.api_key)
    user_prompt = build_scenes_input(
        story_short_name=inp.story_short_name,
        content_rating=inp.content_rating,
        story_text=story_text,
        parsed_story_json=parsed_story_json,
    )

    result = run_agent(agent, user_prompt)
    if result.parsed is None:
        raise ValueError(
            "scenes agent did not return valid ScenesOutput. "
            f"parse_error={result.parse_error!r} message={result.message[:500]!r}"
        )

    out = result.parsed_as(ScenesOutput)
    scene_list = out.scenes
    _validate_scenes(scene_list, parsed_story)

    output_path = inp.base_dir / inp.story_short_name / "jsons" / "scenes.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [s.model_dump(mode="json") for s in scene_list]
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return ScenesResult(
        story_short_name=inp.story_short_name,
        content_rating=inp.content_rating,
        parsed_story_path=parsed_story_path,
        output_path=output_path,
        scenes=scene_list,
        raw_message=result.message,
    )


def _validate_scenes(scene_list: list[Scene], parsed_story: ParsedStory) -> None:
    if not scene_list:
        raise ValueError("scenes.json must contain at least one scene")

    expected_scene_ids = list(parsed_story.scenes)
    got_scene_ids = [s.scene_id for s in scene_list]
    if got_scene_ids != expected_scene_ids:
        raise ValueError(
            "Scene IDs must match parsed-story.json scenes in order. "
            f"expected={expected_scene_ids} got={got_scene_ids}"
        )

    orders = [s.order for s in scene_list]
    if orders != list(range(1, len(scene_list) + 1)):
        raise ValueError(f"Scene orders must be 1..N in order, got {orders}")

    valid_locations = {l.location_id for l in parsed_story.locations}
    valid_characters = {c.character_id for c in parsed_story.characters}

    seen_beats: set[str] = set()
    for scene in scene_list:
        if scene.location_id not in valid_locations:
            raise ValueError(f"Unknown location_id {scene.location_id!r} in {scene.scene_id}")
        unknown_chars = [c for c in scene.characters_present if c not in valid_characters]
        if unknown_chars:
            raise ValueError(f"Unknown character IDs in {scene.scene_id}: {unknown_chars}")
        if not scene.purpose.strip():
            raise ValueError(f"Scene purpose is empty: {scene.scene_id}")
        if not scene.beats:
            raise ValueError(f"Scene must contain at least one beat ref: {scene.scene_id}")
        for beat_id in scene.beats:
            if beat_id in seen_beats:
                raise ValueError(f"Duplicate beat ref: {beat_id}")
            seen_beats.add(beat_id)
