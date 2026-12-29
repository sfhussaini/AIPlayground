"""Step 1: parse-story.

Reads `{story_short_name}/story.txt` and emits `{story_short_name}/jsons/parse-story.json`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.config import DEFAULT_MODEL
from story_video_pipeline.llm import build_model, run_agent
from story_video_pipeline.prompts import build_parse_story_input, load_prompt
from story_video_pipeline.schemas import ParsedStory


class ParseStoryInput(BaseModel):
    """Inputs for the parse-story step."""

    story_short_name: str = Field(description="Story folder/slug, e.g. 'rice-fields'.")
    content_rating: str = Field(description="Content rating: 'sfw' or 'nsfw'.")
    base_dir: Path = Field(description="Workspace root containing the story folder.")
    model: str = Field(
        default=DEFAULT_MODEL,
        description=(
            "Locus model string, or a bare Magnitude model id (e.g. 'hf:...'), which is "
            "routed through Locus's 'openai-compatible' provider. Default is the "
            "Magnitude model. Other examples: 'lmstudio:qwen3.5-2b-aggressive', "
            "'openai:gpt-4o-mini'."
        ),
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
class ParseStoryResult:
    story_short_name: str
    content_rating: str
    story_path: Path
    output_path: Path
    parsed: ParsedStory
    raw_message: str


def _validate_inputs(inp: ParseStoryInput) -> Path:
    if not inp.story_short_name or not inp.story_short_name.strip():
        raise ValueError("story_short_name is required")
    rating = inp.content_rating.strip().lower()
    if rating not in {"sfw", "nsfw"}:
        raise ValueError("content_rating must be 'sfw' or 'nsfw'")
    inp.content_rating = rating

    story_path = inp.base_dir / inp.story_short_name / "story.txt"
    if not story_path.exists():
        raise FileNotFoundError(f"Story file not found: {story_path}")
    story_text = story_path.read_text(encoding="utf-8").strip()
    if not story_text:
        raise ValueError(f"Story file is empty: {story_path}")
    return story_path


def _build_agent(model: str, *, base_url: str | None = None, api_key: str | None = None):
    # Imported lazily so the module is importable without locus-sdk installed.
    from locus import Agent

    system_prompt = load_prompt("parse-story")
    return Agent(
        model=build_model(model, base_url=base_url, api_key=api_key),
        system_prompt=system_prompt,
        output_schema=ParsedStory,
    )


def parse_story(inp: ParseStoryInput) -> ParseStoryResult:
    """Run the parse-story step and write the JSON artifact."""
    story_path = _validate_inputs(inp)
    story_text = story_path.read_text(encoding="utf-8")

    agent = _build_agent(inp.model, base_url=inp.base_url, api_key=inp.api_key)
    user_prompt = build_parse_story_input(
        story_short_name=inp.story_short_name,
        content_rating=inp.content_rating,
        story_text=story_text,
    )

    result = run_agent(agent, user_prompt)
    if result.parsed is None:
        raise ValueError(
            "parse-story agent did not return valid ParsedStory output. "
            f"parse_error={result.parse_error!r} message={result.message[:500]!r}"
        )

    parsed = result.parsed_as(ParsedStory)
    _validate_parsed(parsed, inp.story_short_name)

    output_path = inp.base_dir / inp.story_short_name / "jsons" / "parse-story.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(parsed.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return ParseStoryResult(
        story_short_name=inp.story_short_name,
        content_rating=inp.content_rating,
        story_path=story_path,
        output_path=output_path,
        parsed=parsed,
        raw_message=result.message,
    )


def _validate_parsed(parsed: ParsedStory, story_short_name: str) -> None:
    # Gate G2/G3 sanity checks beyond schema shape.
    if parsed.story_id != story_short_name:
        # Keep deterministic but don't hard-fail on minor mismatch; normalize.
        parsed.story_id = story_short_name

    char_ids = [c.character_id for c in parsed.characters]
    loc_ids = [l.location_id for l in parsed.locations]
    scene_ids = list(parsed.scenes)

    for label, values in ("character_id", char_ids), ("location_id", loc_ids), ("scene", scene_ids):
        if len(values) != len(set(values)):
            raise ValueError(f"Duplicate {label} values: {values}")
        for v in values:
            if not v or not isinstance(v, str):
                raise ValueError(f"Invalid {label}: {v!r}")

    if not parsed.characters:
        raise ValueError("ParsedStory must contain at least one character")
    if not parsed.locations:
        raise ValueError("ParsedStory must contain at least one location")
    if not parsed.scenes:
        raise ValueError("ParsedStory must contain at least one scene reference")
