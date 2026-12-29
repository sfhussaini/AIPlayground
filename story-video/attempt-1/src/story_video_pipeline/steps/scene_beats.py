"""Step 3: scene-beats.

Reads parsed-story.json + scenes.json (+ story.txt) and emits jsons/scene-beats.json.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.config import DEFAULT_MODEL
from story_video_pipeline.llm import build_model, run_agent
from story_video_pipeline.prompts import build_scene_beats_input, load_prompt
from story_video_pipeline.rag.config import NSFW_MODE_TAGS, SFW_MODE_TAGS
from story_video_pipeline.schemas import Beat, ParsedStory, Scene, SceneBeatsOutput


class SceneBeatsInput(BaseModel):
    """Inputs for the scene-beats step."""

    story_short_name: str = Field(description="Story folder/slug, e.g. 'rice-fields'.")
    content_rating: str = Field(description="Content rating: 'sfw' or 'nsfw'.")
    base_dir: Path = Field(description="Workspace root containing the story folder.")
    delivery_mode: str | None = Field(
        default=None,
        description=(
            "Delivery-mode override applied to beat wardrobe/description planning "
            "(must belong to the content rating branch: SFW tags for 'sfw', NSFW tags "
            "for 'nsfw'). Empty/None = plan without a delivery-mode bias. Not the "
            "render-unit mode (text/image/...)."
        ),
    )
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
class SceneBeatsResult:
    story_short_name: str
    content_rating: str
    scenes_path: Path
    output_path: Path
    beats: list[Beat]
    raw_message: str


def _validate_inputs(inp: SceneBeatsInput) -> tuple[Path, Path, Path]:
    if not inp.story_short_name or not inp.story_short_name.strip():
        raise ValueError("story_short_name is required")
    rating = inp.content_rating.strip().lower()
    if rating not in {"sfw", "nsfw"}:
        raise ValueError("content_rating must be 'sfw' or 'nsfw'")
    inp.content_rating = rating

    mode = (inp.delivery_mode or "").strip().lower()
    if mode:
        allowed = SFW_MODE_TAGS if rating == "sfw" else NSFW_MODE_TAGS
        if mode not in allowed:
            raise ValueError(
                f"delivery_mode must be one of the {rating} mode tags "
                f"({', '.join(sorted(allowed))}); got {inp.delivery_mode!r}"
            )
        inp.delivery_mode = mode
    else:
        inp.delivery_mode = None

    base = inp.base_dir / inp.story_short_name
    story_path = base / "story.txt"
    parsed_story_path = base / "jsons" / "parse-story.json"
    scenes_path = base / "jsons" / "scenes.json"
    for p, label in [
        (story_path, "story.txt"),
        (parsed_story_path, "parse-story.json"),
        (scenes_path, "scenes.json"),
    ]:
        if not p.exists():
            raise FileNotFoundError(f"Missing {label}: {p}")
    return story_path, parsed_story_path, scenes_path


def _build_agent(model: str, *, base_url: str | None = None, api_key: str | None = None):
    from locus import Agent

    return Agent(
        model=build_model(model, base_url=base_url, api_key=api_key),
        system_prompt=load_prompt("scene-beats"),
        output_schema=SceneBeatsOutput,
    )


def plan_scene_beats(inp: SceneBeatsInput) -> SceneBeatsResult:
    """Run the scene-beats step and write the JSON artifact."""
    story_path, parsed_story_path, scenes_path = _validate_inputs(inp)
    story_text = story_path.read_text(encoding="utf-8")
    parsed_story_json = parsed_story_path.read_text(encoding="utf-8")
    scenes_json = scenes_path.read_text(encoding="utf-8")

    parsed_story = ParsedStory.model_validate(json.loads(parsed_story_json))
    scene_list = [Scene.model_validate(s) for s in json.loads(scenes_json)]

    agent = _build_agent(inp.model, base_url=inp.base_url, api_key=inp.api_key)
    user_prompt = build_scene_beats_input(
        story_short_name=inp.story_short_name,
        content_rating=inp.content_rating,
        story_text=story_text,
        parsed_story_json=parsed_story_json,
        scenes_json=scenes_json,
        delivery_mode=inp.delivery_mode,
    )

    result = run_agent(agent, user_prompt)
    if result.parsed is None:
        raise ValueError(
            "scene-beats agent did not return valid SceneBeatsOutput. "
            f"parse_error={result.parse_error!r} message={result.message[:500]!r}"
        )

    out = result.parsed_as(SceneBeatsOutput)
    beats = _normalize_beats(out.beats, scene_list)
    _validate_beats(beats, parsed_story, scene_list)

    output_path = inp.base_dir / inp.story_short_name / "jsons" / "scene-beats.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [b.model_dump(mode="json") for b in beats]
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return SceneBeatsResult(
        story_short_name=inp.story_short_name,
        content_rating=inp.content_rating,
        scenes_path=scenes_path,
        output_path=output_path,
        beats=beats,
        raw_message=result.message,
    )


def _normalize_beats(beats: list[Beat], scene_list: list[Scene]) -> list[Beat]:
    """Repair minor model mistakes when beat IDs match the scene plan exactly.

    If the model returned the expected beat IDs in the expected order, we can
    deterministically repair scene_id/order/location/time from the scenes plan.
    """
    expected_beat_ids = [beat_id for scene in scene_list for beat_id in scene.beats]
    got_beat_ids = [b.beat_id for b in beats]
    if got_beat_ids != expected_beat_ids:
        return beats

    scene_for_beat: dict[str, Scene] = {}
    order_for_beat: dict[str, int] = {}
    for scene in scene_list:
        for idx, beat_id in enumerate(scene.beats, start=1):
            scene_for_beat[beat_id] = scene
            order_for_beat[beat_id] = idx

    normalized: list[Beat] = []
    for beat in beats:
        scene = scene_for_beat[beat.beat_id]
        updates: dict[str, object] = {}
        if beat.scene_id != scene.scene_id:
            updates["scene_id"] = scene.scene_id
        if beat.order != order_for_beat[beat.beat_id]:
            updates["order"] = order_for_beat[beat.beat_id]
        # Keep location/time consistent with the owning scene when missing/mismatched.
        if not beat.location_id:
            updates["location_id"] = scene.location_id
        if not beat.time:
            updates["time"] = scene.time
        normalized.append(beat.model_copy(update=updates) if updates else beat)
    return normalized


def _validate_beats(beats: list[Beat], parsed_story: ParsedStory, scene_list: list[Scene]) -> None:
    if not beats:
        raise ValueError("scene-beats.json must contain at least one beat")

    expected_beat_ids: list[str] = []
    scene_by_id = {s.scene_id: s for s in scene_list}
    for scene in scene_list:
        expected_beat_ids.extend(scene.beats)
    got_beat_ids = [b.beat_id for b in beats]
    if got_beat_ids != expected_beat_ids:
        raise ValueError(
            "Beat IDs must match scenes.json beat refs in order. "
            f"expected={expected_beat_ids} got={got_beat_ids}"
        )

    valid_characters = {c.character_id for c in parsed_story.characters}
    valid_locations = {l.location_id for l in parsed_story.locations}
    valid_scenes = set(scene_by_id.keys())

    # per-scene order check
    seen_orders: dict[str, list[int]] = {}
    for beat in beats:
        if beat.scene_id not in valid_scenes:
            raise ValueError(f"Unknown scene_id {beat.scene_id!r} in beat {beat.beat_id}")
        seen_orders.setdefault(beat.scene_id, []).append(beat.order)
        if beat.location_id and beat.location_id not in valid_locations:
            raise ValueError(f"Unknown location_id {beat.location_id!r} in beat {beat.beat_id}")
        unknown_chars = [c for c in beat.characters_present if c not in valid_characters]
        if unknown_chars:
            raise ValueError(f"Unknown characters_present in {beat.beat_id}: {unknown_chars}")

        wardrobe_by_char = {w.character_id: w for w in beat.character_wardrobe}
        for cid in beat.characters_present:
            if cid not in wardrobe_by_char:
                raise ValueError(
                    f"Missing character_wardrobe entry for {cid!r} in beat {beat.beat_id}"
                )
            if not wardrobe_by_char[cid].wardrobe_description.strip():
                raise ValueError(
                    f"Empty wardrobe_description for {cid!r} in beat {beat.beat_id}"
                )

    for scene_id, orders in seen_orders.items():
        if orders != list(range(1, len(orders) + 1)):
            raise ValueError(f"Beat orders must be 1..N within {scene_id}, got {orders}")
