"""Step 4: coverage-segments (rule-based).

Reads parsed-story/scenes/scene-beats and emits jsons/coverage-segments.json.
Implements SPEC section 4 (no LLM).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.schemas import (
    Beat,
    Camera,
    CoverageSegment,
    ParsedStory,
    ReferenceInput,
    Scene,
    ShotSpec,
)


class CoverageSegmentsInput(BaseModel):
    """Inputs for the coverage-segments step."""

    story_short_name: str = Field(description="Story folder/slug, e.g. 'rice-fields'.")
    content_rating: str = "sfw"
    base_dir: Path = Field(description="Workspace root containing the story folder.")
    model: str = ""  # unused; deterministic step
    base_url: str | None = None  # unused; deterministic step
    api_key: str | None = None  # unused; deterministic step


@dataclass
class CoverageSegmentsResult:
    story_short_name: str
    output_path: Path
    coverage_segments: list[CoverageSegment]


def _load_inputs(inp: CoverageSegmentsInput) -> tuple[ParsedStory, list[Scene], list[Beat]]:
    base = inp.base_dir / inp.story_short_name / "jsons"
    parsed_story = ParsedStory.model_validate(json.loads((base / "parse-story.json").read_text(encoding="utf-8")))
    scenes = [Scene.model_validate(s) for s in json.loads((base / "scenes.json").read_text(encoding="utf-8"))]
    beats = [Beat.model_validate(b) for b in json.loads((base / "scene-beats.json").read_text(encoding="utf-8"))]
    return parsed_story, scenes, beats


def _wardrobe_map(beat: Beat) -> dict[str, str]:
    return {w.character_id: w.wardrobe_description for w in beat.character_wardrobe}


def _has_wardrobe_change(a: Beat, b: Beat) -> bool:
    a_map = _wardrobe_map(a)
    b_map = _wardrobe_map(b)
    shared = set(a.characters_present) & set(b.characters_present)
    return any(a_map.get(cid) != b_map.get(cid) for cid in shared)


def _is_major_type_boundary(a: str, b: str) -> bool:
    pairs = {("dialogue", "action"), ("action", "reaction")}
    return (a, b) in pairs or b == "reveal"


def _is_action_phase_boundary(a: str | None, b: str | None) -> bool:
    return (a, b) in {("setup", "action"), ("action", "payoff"), ("action", "settle")}


def _cut_reason(a: Beat, b: Beat) -> str | None:
    if a.speaker != b.speaker and (a.speaker is not None or b.speaker is not None):
        return "speaker"
    if set(a.characters_present) != set(b.characters_present):
        return "entry_exit"
    if _has_wardrobe_change(a, b):
        return "wardrobe"
    if _is_major_type_boundary(a.beat_type, b.beat_type):
        return "beat_type"
    if _is_action_phase_boundary(a.action_phase, b.action_phase):
        return "action_phase"
    if a.location_id != b.location_id:
        return "location"
    return None


def _group_beats(beats: list[Beat]) -> list[list[Beat]]:
    if not beats:
        return []
    groups: list[list[Beat]] = [[beats[0]]]
    for prev, cur in zip(beats, beats[1:]):
        if _cut_reason(prev, cur):
            groups.append([cur])
        else:
            groups[-1].append(cur)
    return groups


def _duration_for_shot_type(shot_type: str, group: list[Beat]) -> int:
    base = {
        "reaction": 4,
        "insert": 4,
        "close": 6,
        "medium": 6,
        "wide": 8,
        "establishing": 8,
    }[shot_type]
    # Dialogue cross-check: 2.5 words/sec + 1s settle, cap 15.
    dialogue_words = 0
    for b in group:
        if b.dialogue:
            dialogue_words += len(b.dialogue.split())
    if dialogue_words > 0:
        needed = int((dialogue_words / 2.5) + 1.0 + 0.9999)  # ceil-ish
        # raise to next menu band
        bands = [4, 6, 8, 10, 12, 15]
        for band in bands:
            if band >= needed:
                base = max(base, band)
                break
        else:
            base = 15
    # Action/movement heuristic
    action_tags = {t for b in group for t in b.action_tags}
    if shot_type in {"wide", "medium"} and action_tags & {"walking", "running", "fighting", "chase", "working", "return"}:
        base = max(base, 8 if shot_type == "wide" else 6)
    if shot_type in {"wide", "medium"} and any(b.action_phase == "action" for b in group) and len(group) > 1:
        base = max(base, 10)
    return min(base, 15)


def _camera_for_shot(shot_type: str, scene: Scene) -> Camera:
    setups = {
        "establishing": ("wide establishing framing of location", "eye-level", "slow static hold", "wide"),
        "wide": ("wide framing showing subject in environment", "eye-level", "slow static hold", "wide"),
        "medium": ("medium framing on subject action", "eye-level", "subtle natural follow", "normal"),
        "close": ("close framing on subject face/hands", "eye-level", "static hold", "normal"),
        "insert": ("insert framing on key detail/object", "top-down or eye-level", "static hold", "normal"),
        "reaction": ("close framing on reacting subject", "eye-level", "static hold", "normal"),
    }
    setup, angle, movement, lens = setups[shot_type]
    return Camera(setup=setup, angle=angle, movement=movement, lens=lens)


def _shot_type_for_group(group: list[Beat], scene: Scene, index: int, total: int) -> str:
    types = {b.beat_type for b in group}
    has_dialogue = "dialogue" in types
    speakers = {b.speaker for b in group if b.speaker}
    chars = set()
    for b in group:
        chars.update(b.characters_present)

    if has_dialogue and len(speakers) >= 2:
        return "medium"
    if has_dialogue:
        return "close" if any(b.action_phase in {"payoff", "settle"} for b in group) else "medium"
    if "reveal" in types:
        return "insert"
    if "reaction" in types:
        return "reaction"
    if "transition" in types and index == 0:
        return "establishing"
    if len(chars) <= 1 and "action" in types:
        if index == 0 and total > 1:
            return "wide"
        return "medium" if total > 1 else "wide"
    if len(chars) > 1 and "action" in types:
        return "wide" if index == 0 else "medium"
    return "medium"


def _coverage_pattern(group: list[Beat], scene: Scene) -> list[list[Beat]]:
    # Step 3 simplified but deterministic.
    types = {b.beat_type for b in group}
    speakers = [b.speaker for b in group if b.speaker]
    chars = set()
    for b in group:
        chars.update(b.characters_present)

    if "dialogue" in types and len(set(speakers)) >= 2:
        # shot/reverse-shot per beat (simple)
        return [[b] for b in group]
    if "action" in types and len(chars) <= 1 and len(group) > 1:
        # wide -> closer
        mid = max(1, len(group) // 2)
        return [group[:mid], group[mid:]]
    if "action" in types and len(chars) > 1 and len(group) > 1:
        # wide master then rest
        return [group[:1], group[1:]] if len(group) > 1 else [group]
    return [group]


def _build_reference_inputs(group: list[Beat], parsed_story: ParsedStory, scene: Scene) -> list[ReferenceInput]:
    refs: list[ReferenceInput] = []
    seen: set[tuple[str, str, str | None]] = set()
    # location ref
    key = (scene.location_id, "location", None)
    if key not in seen:
        refs.append(ReferenceInput(asset_id=scene.location_id, role="location", character_id=None))
        seen.add(key)
    # style ref
    style_key = (parsed_story.continuity.style_id or "style", "style", None)
    if style_key not in seen:
        refs.append(ReferenceInput(asset_id=style_key[0], role="style", character_id=None))
        seen.add(style_key)
    # character identity + wardrobe refs
    for beat in group:
        for cid in beat.characters_present:
            for role in ("character_identity", "wardrobe"):
                k = (cid, role, cid)
                if k not in seen:
                    refs.append(ReferenceInput(asset_id=cid, role=role, character_id=cid))  # type: ignore[arg-type]
                    seen.add(k)
    return refs


def _split_for_duration(shots: list[ShotSpec]) -> list[ShotSpec]:
    # Step 6.1: >15s split. Our menu caps at 15 so this is mostly defensive.
    out: list[ShotSpec] = []
    for shot in shots:
        if shot.duration_band > 15 and len(shot.covered_beats) > 1:
            mid = len(shot.covered_beats) // 2
            left = shot.model_copy(update={"covered_beats": shot.covered_beats[:mid], "conform_flag": "split"})
            right = shot.model_copy(update={"covered_beats": shot.covered_beats[mid:], "conform_flag": "split"})
            out.extend([left, right])
        else:
            out.append(shot)
    return out


def _merge_short(shots: list[ShotSpec]) -> list[ShotSpec]:
    # Step 6.2: merge <4s with adjacent same type when possible.
    if not shots:
        return shots
    merged: list[ShotSpec] = []
    i = 0
    while i < len(shots):
        shot = shots[i]
        if shot.duration_band < 4 and merged and merged[-1].shot_type == shot.shot_type:
            prev = merged[-1]
            merged[-1] = prev.model_copy(update={
                "covered_beats": prev.covered_beats + shot.covered_beats,
                "duration_band": max(prev.duration_band, 4),  # type: ignore[arg-type]
                "conform_flag": "merged",
            })
            i += 1
            continue
        if shot.duration_band < 4 and i + 1 < len(shots) and shots[i + 1].shot_type == shot.shot_type:
            nxt = shots[i + 1]
            merged.append(nxt.model_copy(update={
                "covered_beats": shot.covered_beats + nxt.covered_beats,
                "duration_band": max(nxt.duration_band, 4),  # type: ignore[arg-type]
                "conform_flag": "merged",
            }))
            i += 2
            continue
        if shot.duration_band < 4:
            # mark as insert_trim (kept but flagged)
            merged.append(shot.model_copy(update={"duration_band": 4, "conform_flag": "insert_trim"}))
            i += 1
            continue
        merged.append(shot)
        i += 1
    return merged


def _split_wardrobe_changes(shots: list[ShotSpec], beats_by_id: dict[str, Beat]) -> list[ShotSpec]:
    # Step 6.3
    out: list[ShotSpec] = []
    for shot in shots:
        covered = [beats_by_id[b] for b in shot.covered_beats if b in beats_by_id]
        split_indexes: list[int] = []
        for i in range(len(covered) - 1):
            if _has_wardrobe_change(covered[i], covered[i + 1]):
                split_indexes.append(i + 1)
        if not split_indexes:
            out.append(shot)
            continue
        # split into chunks
        start = 0
        for idx in split_indexes + [len(covered)]:
            chunk = covered[start:idx]
            if chunk:
                out.append(shot.model_copy(update={
                    "covered_beats": [b.beat_id for b in chunk],
                    "conform_flag": "wardrobe_split",
                }))
            start = idx
    return out


def plan_coverage_segments(inp: CoverageSegmentsInput) -> CoverageSegmentsResult:
    parsed_story, scenes, beats = _load_inputs(inp)
    beats_by_id = {b.beat_id: b for b in beats}
    scene_by_id = {s.scene_id: s for s in scenes}

    # Build scene-ordered beat lists (use scenes.json as authority for grouping)
    segments: list[CoverageSegment] = []
    for seg_index, scene in enumerate(scenes, start=1):
        scene_beats = [beats_by_id[bid] for bid in scene.beats if bid in beats_by_id]
        if not scene_beats:
            # fallback: beats by scene_id
            scene_beats = [b for b in beats if b.scene_id == scene.scene_id]

        # Step 1+2: group into shot groups
        groups = _group_beats(scene_beats)

        # Step 3+4+5: build shot specs
        shot_specs: list[ShotSpec] = []
        shot_order = 1
        for gi, group in enumerate(groups):
            subgroups = _coverage_pattern(group, scene)
            for si, sg in enumerate(subgroups):
                shot_type = _shot_type_for_group(sg, scene, si, len(subgroups))
                duration = _duration_for_shot_type(shot_type, sg)
                shot_specs.append(
                    ShotSpec(
                        shot_id=f"shot-{seg_index:02d}-{shot_order:02d}",
                        order=shot_order,
                        covered_beats=[b.beat_id for b in sg],
                        shot_type=shot_type,
                        camera=_camera_for_shot(shot_type, scene),
                        duration_band=duration,  # type: ignore[arg-type]
                        reference_inputs=_build_reference_inputs(sg, parsed_story, scene),
                        conform_flag=None,
                    )
                )
                shot_order += 1

        # Step 6: conform pass
        shot_specs = _split_wardrobe_changes(shot_specs, beats_by_id)
        shot_specs = _split_for_duration(shot_specs)
        shot_specs = _merge_short(shot_specs)
        # Re-number orders
        for i, shot in enumerate(shot_specs, start=1):
            shot_specs[i - 1] = shot.model_copy(update={"order": i, "shot_id": f"shot-{seg_index:02d}-{i:02d}"})

        segments.append(
            CoverageSegment(
                coverage_segment_id=f"seg-{seg_index:02d}-{scene.scene_id}",
                scene_id=scene.scene_id,
                location_id=scene.location_id,
                time=scene.time,
                continuity_ref=scene.continuity_ref or parsed_story.continuity.style_id,
                beats=[b.beat_id for b in scene_beats],
                shot_specs=shot_specs,
            )
        )

    output_path = inp.base_dir / inp.story_short_name / "jsons" / "coverage-segments.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [s.model_dump(mode="json") for s in segments]
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return CoverageSegmentsResult(
        story_short_name=inp.story_short_name,
        output_path=output_path,
        coverage_segments=segments,
    )
