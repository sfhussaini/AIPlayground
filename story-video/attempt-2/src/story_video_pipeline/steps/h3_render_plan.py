"""Stage 2: h3-render-plan -- one H3 render unit per shot.

Reads ``<story>/jsons/scene-beats.json`` and
``<story>/jsons/coverage-segments.json`` and expands each shot spec into one
H3 render unit (SPEC-V3.md 3.5 / section 7), written to
``<story>/jsons/render-plan.json``.

Deterministic and RAG-free: the render plan is purely structural (duration,
mode, wardrobe refs, reference inputs, effective duration, forward
``prompt_ref``). Hybrid RAG search happens later in the h3-prompts step
(SPEC-V3.md section 6), not here.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.schemas import (
    Beat,
    CharacterWardrobeRef,
    CoverageSegment,
    RenderUnit,
    ShotSpec,
)

# H3 frame grid (SPEC-V3.md section 5): valid frame counts are 17k + 5 at 24 fps.
GRID_STEP = 17
GRID_OFFSET = 5
FPS = 24


def nearest_valid_frame_count(frames: int) -> int:
    """Nearest H3 frame count on the 17k+5 grid (ties prefer the lower count)."""
    if frames <= GRID_OFFSET:
        return GRID_OFFSET
    k = round((frames - GRID_OFFSET) / GRID_STEP)
    candidates = {max(0, k - 1), k, k + 1}
    return min(
        (GRID_STEP * value + GRID_OFFSET for value in candidates),
        key=lambda candidate: (abs(candidate - frames), candidate),
    )


def effective_duration_for(duration: int) -> float:
    """Grid-aligned effective duration (seconds) for an H3 duration parameter."""
    return round(nearest_valid_frame_count(duration * FPS) / FPS, 4)


class H3RenderPlanInput(BaseModel):
    """Inputs for the h3-render-plan step."""

    story_short_name: str = Field(description="Story folder/slug, e.g. 'rice-fields'.")
    content_rating: str = "sfw"  # accepted for CLI parity; unused (deterministic)
    base_dir: Path = Field(description="Workspace root containing the story folder.")
    model: str = ""  # unused; deterministic step
    base_url: str | None = None  # unused; deterministic step
    api_key: str | None = None  # unused; deterministic step


@dataclass
class H3RenderPlanResult:
    story_short_name: str
    output_path: Path
    render_units: list[RenderUnit]


def _load_inputs(
    base_dir: Path, story_short_name: str
) -> tuple[list[Beat], list[CoverageSegment]]:
    jsons = base_dir / story_short_name / "jsons"
    beats = [
        Beat.model_validate(item)
        for item in json.loads((jsons / "scene-beats.json").read_text(encoding="utf-8"))
    ]
    segments = [
        CoverageSegment.model_validate(item)
        for item in json.loads((jsons / "coverage-segments.json").read_text(encoding="utf-8"))
    ]
    return beats, segments


def _build_wardrobe_refs(covered_beats: list[Beat]) -> list[CharacterWardrobeRef]:
    refs: dict[str, CharacterWardrobeRef] = {}
    for beat in covered_beats:
        wardrobes = {w.character_id: w for w in beat.character_wardrobe}
        for character_id in beat.characters_present:
            wardrobe = wardrobes.get(character_id)
            if wardrobe is None:
                continue
            refs[character_id] = CharacterWardrobeRef(
                character_id=character_id,
                wardrobe_description=wardrobe.wardrobe_description,
                wardrobe_asset_ids=list(wardrobe.reference_assets),
            )
    return list(refs.values())


def _ordered_shots(segments: list[CoverageSegment]) -> list[ShotSpec]:
    shots: list[ShotSpec] = []
    for segment in segments:
        shots.extend(sorted(segment.shot_specs, key=lambda spec: spec.order))
    return shots


def plan_h3_render_plan(inp: H3RenderPlanInput) -> H3RenderPlanResult:
    """Build structural render units from coverage segments (no RAG)."""
    beats, segments = _load_inputs(inp.base_dir, inp.story_short_name)
    beats_by_id = {beat.beat_id: beat for beat in beats}

    render_units: list[RenderUnit] = []
    for order, shot in enumerate(_ordered_shots(segments), start=1):
        covered = [
            beats_by_id[beat_id]
            for beat_id in shot.covered_beats
            if beat_id in beats_by_id
        ]
        render_unit_id = f"ru-{shot.shot_id}"
        render_units.append(
            RenderUnit(
                render_unit_id=render_unit_id,
                shot_id=shot.shot_id,
                order=order,
                duration=shot.duration_band,
                mode="text",
                continuity_anchor=None,
                character_wardrobe_refs=_build_wardrobe_refs(covered),
                reference_inputs=list(shot.reference_inputs),
                effective_duration_seconds=effective_duration_for(shot.duration_band),
                prompt_ref=f"h3-prompts.json#{render_unit_id}",
            )
        )

    output_path = Path(inp.base_dir) / inp.story_short_name / "jsons" / "render-plan.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps([unit.model_dump(mode="json") for unit in render_units], ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    return H3RenderPlanResult(
        story_short_name=inp.story_short_name,
        output_path=output_path,
        render_units=render_units,
    )
