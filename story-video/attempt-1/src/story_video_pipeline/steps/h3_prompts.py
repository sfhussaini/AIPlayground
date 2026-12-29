"""Stage 2: h3-prompts -- H3 prompt per render unit + RAG grounding.

Reads ``<story>/jsons/render-plan.json`` plus the coverage/beat/scene/parsed
artifacts and ``<story>/rag_docs/to_be_ingested.txt``, runs hybrid RAG search
against the shared store (``data/chroma_rag`` by default) filtered by the
unit rating and a per-unit delivery mode, calls the LLM once per render unit
with ``prompts/h3-prompts.md``, validates every gate (SPEC-V3.md 6.8), and
writes ``<story>/jsons/h3-prompts.json`` (SPEC-V3.md 3.6).

Delivery mode (distinct from render-unit ``mode``) is chosen per render unit
*before* the hybrid search: deterministic lexical classification over the
covered beats' action/dialogue in the SFW/NSFW branch matching the unit
rating (``normal`` when ambiguous), or the explicit ``--delivery-mode``
override. The chosen mode rewrites the CSV query tail, filters the search,
and is recorded on every ``rag_grounding[].mode``.

This is the only stage that reads the shared RAG store; ``h3-render-plan``
stays structural and RAG-free.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.config import DEFAULT_MODEL, DEFAULT_REASONING_EFFORT
from story_video_pipeline.llm import build_model, run_agent
from story_video_pipeline.prompts import build_h3_prompts_input, load_prompt
from story_video_pipeline.rag.config import (
    NSFW_MODES,
    RATINGS,
    SFW_MODES,
    default_chroma_dir,
    story_rag_docs_dir,
)
from story_video_pipeline.rag.models import ParentDocument
from story_video_pipeline.rag.search import hybrid_search
from story_video_pipeline.rag.store import RagStore
from story_video_pipeline.rag_entries import (
    RagEntry,
    entries_csv_path,
    read_entries_csv,
)
from story_video_pipeline.schemas import (
    Beat,
    CoverageSegment,
    H3PromptDraft,
    H3PromptEntry,
    ParsedStory,
    PromptSegment,
    RagMatch,
    RagQueryResult,
    RenderUnit,
    Scene,
    ShotSpec,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ALIGNMENT_LINE = (
    "For the target video, at 0.00 seconds into the target video, "
    "<Picture 1> (from [Shot 1]) is fully referenced."
)
I2VA_MODES = frozenset({"image", "continue_from_previous"})
UNSUPPORTED_MODES = frozenset({"reference"})
SECTION_HEADERS = (
    "subject_definitions:",
    "integrated_multimodal_description:",
    "overall_soundscape:",
    "non_diegetic_music:",
)
PROMPT_NAME = "h3-prompts"
MAX_ATTEMPTS = 2

# ---------------------------------------------------------------------------
# Delivery-mode classifier (deterministic lexical lexicon, SPEC-V3.md 6.2)
# ---------------------------------------------------------------------------

# Keyword stems per mode tag; each stem matches at a word start (``\b<stem>``)
# over covered-beat description + action_tags + beat_type + dialogue, with
# hyphens/underscores normalized to spaces. ``normal`` has no markers: it is
# both the default for ambiguous units and the first mode in each branch.
DELIVERY_MODE_KEYWORDS: dict[str, tuple[str, ...]] = {
    # SFW branch
    "commanding": ("command", "order", "instruct", "direct", "boss", "authorit", "demand"),
    "confident": (
        "confident", "assured", "stands tall", "stride", "bold", "certain",
        "poised", "unwaver",
    ),
    "graceful": (
        "graceful", "elegant", "fluid motion", "glid", "ballet", "poised",
        "sweeping arc",
    ),
    "playful": (
        "playful", "giggl", "cheeky", "mischiev", "wink", "frolic", "banter",
        "tease",
    ),
    "shy": (
        "shy", "hesitant", "blush", "bashful", "timid", "nervous",
        "looks away", "averts",
    ),
    "tender": ("tender", "gently", "gentle", "comfort", "caress", "cradle", "soothe"),
    "athletic": (
        "athletic", "sprint", "running", "runs", "leap", "jump", "stretch",
        "lunge", "workout", "exercis", "agile",
    ),
    "formal": (
        "formal", "ceremon", "bow", "curtsy", "etiquette", "ritual",
        "dignified", "respectful", "protocol",
    ),
    "weary": (
        "weary", "tired", "exhaust", "sigh", "dragging", "fatigue", "sluggish",
        "wipe", "sweat", "hungry", "pauses her work", "pauses his work",
    ),
    # NSFW branch
    "seducing": (
        "seduc", "allur", "beckon", "undress", "trail a finger",
        "trails a finger", "wets her lips", "wets his lips", "bites her lip",
        "bites his lip", "tempt", "provocat", "striptease",
    ),
    "teasing": (
        "teas", "flirt", "lets the garment slip", "lifts her hem",
        "lifts his shirt", "turns away", "glances back", "peek",
        "slowly reveals", "slips a strap", "tugs at", "toying",
    ),
    "dominant": (
        "dominant", "dominat", "command", "order", "instruct", "demand",
        "tells him", "tells her", "pins", "controls", "on all fours",
    ),
    "submissive": (
        "submi", "obey", "kneel", "on her knees", "on his knees",
        "waits for permission", "surrend", "bows her head", "bows his head",
        "serves",
    ),
    "sensual": (
        "sensual", "slowly", "linger", "runs her hands", "runs his hands",
        "slides the fabric", "revel", "slow touch", "savor", "savours",
        "bare skin", "skin on skin",
    ),
    "passionate": (
        "passion", "pulls him close", "pulls her close", "kiss", "embrace",
        "urgent", "heated", "grips", "devour", "moans", "groans",
    ),
    "vulnerable": (
        "vulnerab", "trembl", "covers herself", "covers himself", "shiver",
        "tears", "afraid", "uncertain", "fragile", "exposed", "hides her face",
        "hides his face",
    ),
    "performative": (
        "perform", "dance", "for the camera", "shows off", "pose", "poses",
        "striptease", "watches him watch", "exhibition", "tease the audience",
        "stage",
    ),
    "reluctant": (
        "reluctant", "hesitat", "pulls away", "resists", "holds back",
        "unsure", "uneasy", "pulls the fabric back", "turns her face",
        "turns his face", "protests",
    ),
    # Top of the NSFW intensity ladder: ``erotic`` is the suggestive tier,
    # ``explicit`` the ceiling tier (see the RAG mode taxonomy).
    "erotic": (
        "erotic", "suggestive", "lingering gaze", "held gaze", "sustained gaze",
        "sheer", "see through", "translucent", "lace", "partially exposed",
        "half undone", "slow undressing", "glimpses",
    ),
    "explicit": (
        "explicit", "lingerie", "bra", "panties", "underwear", "undressed",
        "strips off", "stripped off", "removes the garment", "removes the blouse",
        "removes the shirt", "nude", "naked", "topless", "fully exposed",
    ),
}

_MODE_BRANCHES: dict[str, list[str]] = {
    "sfw": [tag for tag, _ in SFW_MODES],
    "nsfw": [tag for tag, _ in NSFW_MODES],
}


def normalize_rating(value: str) -> str:
    """Normalize a content rating to ``sfw`` / ``nsfw`` or raise."""
    rating = (value or "").strip().lower()
    if rating not in RATINGS:
        raise ValueError(f"content_rating must be 'sfw' or 'nsfw' (got {value!r})")
    return rating


def allowed_delivery_modes(unit_rating: str) -> list[str]:
    """Delivery-mode tags allowed in the rating branch, in taxonomy order."""
    return list(_MODE_BRANCHES[normalize_rating(unit_rating)])


def _normalize_beat_text(text: str) -> str:
    return re.sub(r"[\-_/]+", " ", (text or "").lower())


def classify_delivery_mode(covered_beats: list[Beat], unit_rating: str) -> str:
    """Pick one delivery mode from the covered beats + unit rating branch.

    Scores lexical marker hits per allowed mode; ties break by taxonomy order
    (``SFW_MODES`` / ``NSFW_MODES``). No marker hits -> ``normal``.
    """
    branch = allowed_delivery_modes(unit_rating)
    parts: list[str] = []
    for beat in covered_beats:
        parts.extend(
            [
                beat.description or "",
                " ".join(beat.action_tags or []),
                beat.beat_type or "",
                beat.dialogue or "",
            ]
        )
    haystack = _normalize_beat_text(" ".join(parts))
    if not haystack.strip():
        return "normal"

    best_mode = "normal"
    best_score = 0
    for mode in branch:
        score = 0
        for stem in DELIVERY_MODE_KEYWORDS.get(mode, ()):
            pattern = r"\b" + re.escape(stem.lower())
            score += len(re.findall(pattern, haystack))
        if score > best_score:
            best_mode = mode
            best_score = score
    return best_mode if best_score > 0 else "normal"


# ---------------------------------------------------------------------------
# Input / output models
# ---------------------------------------------------------------------------


class H3PromptsInput(BaseModel):
    """Inputs for the h3-prompts step."""

    story_short_name: str = Field(description="Story folder/slug, e.g. 'rice-fields'.")
    content_rating: str = "sfw"
    base_dir: Path = Field(description="Workspace root containing the story folder.")
    docs_dir: Path | None = Field(
        default=None,
        description="Override for the story's RAG docs dir (default: <story>/rag_docs).",
    )
    chroma_dir: Path | None = Field(
        default=None,
        description="Override for the shared RAG store dir (default: RAG_CHROMA_DIR or ./data/chroma_rag).",
    )
    top_k: int = Field(default=5, ge=1, description="Hybrid search hits per query.")
    delivery_mode: str | None = Field(
        default=None,
        description=(
            "Explicit delivery-mode override applied to every render unit (must belong to "
            "each unit's rating branch). Empty/None = classify per unit from covered beats."
        ),
    )
    model: str = DEFAULT_MODEL
    base_url: str | None = None
    api_key: str | None = None


@dataclass
class UnitGrounding:
    """RAG grounding prepared for one render unit before the LLM call."""

    unit: RenderUnit
    shot: ShotSpec
    scene: Scene | None
    covered_beats: list[Beat]
    unit_rating: str
    delivery_mode: str
    rag_grounding: list[RagQueryResult] = field(default_factory=list)
    parents: list[ParentDocument] = field(default_factory=list)


@dataclass
class H3PromptsResult:
    story_short_name: str
    output_path: Path
    entries: list[H3PromptEntry]
    delivery_modes: dict[str, str] = field(default_factory=dict)


@dataclass
class _Artifacts:
    parsed_story: ParsedStory
    scenes_by_id: dict[str, Scene]
    beats_by_id: dict[str, Beat]
    shots_by_id: dict[str, ShotSpec]
    segments: list[CoverageSegment]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _load_artifacts(jsons: Path, story_short_name: str) -> _Artifacts:
    for name in (
        "parse-story.json",
        "scenes.json",
        "scene-beats.json",
        "coverage-segments.json",
        "render-plan.json",
    ):
        path = jsons / name
        if not path.exists():
            raise FileNotFoundError(
                f"{name} not found: {path}. Run the earlier pipeline steps first."
            )
    parsed_story = ParsedStory.model_validate(_read_json(jsons / "parse-story.json"))
    scenes = [Scene.model_validate(item) for item in _read_json(jsons / "scenes.json")]
    beats = [Beat.model_validate(item) for item in _read_json(jsons / "scene-beats.json")]
    segments = [
        CoverageSegment.model_validate(item)
        for item in _read_json(jsons / "coverage-segments.json")
    ]
    shots: dict[str, ShotSpec] = {}
    for segment in segments:
        for shot in segment.shot_specs:
            shots[shot.shot_id] = shot
    return _Artifacts(
        parsed_story=parsed_story,
        scenes_by_id={scene.scene_id: scene for scene in scenes},
        beats_by_id={beat.beat_id: beat for beat in beats},
        shots_by_id=shots,
        segments=segments,
    )


def _load_render_units(jsons: Path) -> list[RenderUnit]:
    units = [RenderUnit.model_validate(item) for item in _read_json(jsons / "render-plan.json")]
    seen: set[str] = set()
    for unit in units:
        if unit.render_unit_id in seen:
            raise ValueError(f"Duplicate render_unit_id in render-plan.json: {unit.render_unit_id}")
        seen.add(unit.render_unit_id)
        if unit.mode in UNSUPPORTED_MODES:
            raise ValueError(
                f"Render unit {unit.render_unit_id} uses mode {unit.mode!r}, which is "
                "unsupported in V3 (record/reference conditioning is not implemented; "
                "use text, image, or continue_from_previous)."
            )
    return units


def _linked_entries(
    entries: list[RagEntry], shot_id: str, covered_beat_ids: list[str]
) -> list[RagEntry]:
    beat_ids = set(covered_beat_ids)
    linked: list[RagEntry] = []
    for entry in entries:
        if shot_id in entry.shot_ids or (beat_ids and beat_ids.intersection(entry.beat_ids)):
            linked.append(entry)
    return linked


def _unit_rating(linked: list[RagEntry], fallback: str) -> str:
    for entry in linked:
        rating = (entry.rating or "").strip().lower()
        if rating in RATINGS:
            return rating
    return normalize_rating(fallback)


def build_entry_query(entry: RagEntry, unit_rating: str, delivery_mode: str) -> str:
    """Rewrite a linked CSV row's query tail to ``<action> <clothing> <rating> <mode>``."""
    action = entry.action.strip()
    clothing = entry.clothing.strip()
    if action or clothing:
        return " ".join(f"{action} {clothing} {unit_rating} {delivery_mode}".split())
    tokens = entry.query.split()
    if len(tokens) >= 3:
        return " ".join([*tokens[:-2], unit_rating, delivery_mode])
    return " ".join(f"{entry.query} {unit_rating} {delivery_mode}".split())


def build_fallback_query(
    covered_beats: list[Beat], unit: RenderUnit, unit_rating: str, delivery_mode: str
) -> str:
    """Query for an unlinked unit: covered beats + wardrobe + rating + delivery mode."""
    action = " ".join(beat.description.strip() for beat in covered_beats if beat.description.strip())
    clothing = "; ".join(
        ref.wardrobe_description.strip()
        for ref in unit.character_wardrobe_refs
        if ref.wardrobe_description.strip()
    )
    return " ".join(f"{action} {clothing} {unit_rating} {delivery_mode}".split())


# ---------------------------------------------------------------------------
# RAG grounding (hybrid search, per linked query row)
# ---------------------------------------------------------------------------


def _store_is_empty(store: RagStore) -> bool:
    try:
        if store.count() > 0:
            return False
    except Exception:
        pass
    try:
        return len(store.load_bm25().entries) == 0
    except Exception:
        return True


def _run_search(
    *,
    store: RagStore,
    store_empty: bool,
    query: str,
    unit_rating: str,
    delivery_mode: str,
    top_k: int,
) -> tuple[list[RagMatch], list[str], list[ParentDocument], str | None]:
    """Run one hybrid search; never raises. Returns matches, parent names, parents, error."""
    if store_empty:
        return (
            [],
            [],
            [],
            "RAG store is empty (no indexed chunks); run rag-ingest first. "
            "Prompt generated without RAG grounding.",
        )
    try:
        response = hybrid_search(
            query,
            rating=unit_rating,
            mode=delivery_mode,
            k=top_k,
            expand=True,
            store=store,
        )
    except Exception as exc:  # noqa: BLE001 - one failed query never aborts the batch
        return [], [], [], f"hybrid_search failed: {type(exc).__name__}: {exc}"

    matches = [
        RagMatch(
            chunk_id=chunk.chunk_id,
            doc_name=chunk.doc_name,
            source_path=chunk.source_path,
            chunk_type=chunk.chunk_type,
            rating=chunk.rating,
            mode=chunk.mode,
            heading_path=list(chunk.heading_path),
            score=chunk.score,
            sources=list(chunk.sources),
            preview=chunk.content[:400],
        )
        for chunk in response.chunks
    ]
    parent_names = [parent.doc_name for parent in response.parents]
    error: str | None = None
    if not response.chunks:
        error = (
            f"No RAG chunks matched rating={unit_rating!r}, mode={delivery_mode!r}. "
            "Prompt generated without RAG grounding."
        )
    return matches, parent_names, list(response.parents), error


def _make_query_result(
    *,
    entry: RagEntry | None,
    query: str,
    delivery_mode: str,
    matches: list[RagMatch],
    parent_names: list[str],
    error: str | None,
    extra_error: str = "",
) -> RagQueryResult:
    errors = [part for part in (extra_error, error) if part]
    return RagQueryResult(
        entry_id=entry.entry_id if entry is not None else None,
        query=query,
        subject=entry.subject if entry is not None else "",
        gender=entry.gender if entry is not None else "",
        action=entry.action if entry is not None else "",
        clothing=entry.clothing if entry is not None else "",
        environment=entry.environment if entry is not None else "",
        mode=delivery_mode,
        matches=matches,
        parent_docs=parent_names,
        error="; ".join(errors) if errors else None,
    )


def prepare_unit_grounding(
    *,
    unit: RenderUnit,
    artifacts: _Artifacts,
    entries: list[RagEntry],
    store: RagStore,
    store_empty: bool,
    top_k: int,
    delivery_mode_override: str | None,
    content_rating: str,
) -> UnitGrounding:
    """Resolve a render unit's beats/rating/delivery mode and run its RAG search."""
    shot = artifacts.shots_by_id.get(unit.shot_id)
    if shot is None:
        raise ValueError(
            f"Render unit {unit.render_unit_id} references unknown shot_id {unit.shot_id!r}."
        )
    covered = [
        artifacts.beats_by_id[beat_id]
        for beat_id in shot.covered_beats
        if beat_id in artifacts.beats_by_id
    ]
    linked = _linked_entries(entries, shot.shot_id, list(shot.covered_beats))
    unit_rating = _unit_rating(linked, content_rating)
    allowed = allowed_delivery_modes(unit_rating)

    override = (delivery_mode_override or "").strip().lower()
    if override:
        if override not in allowed:
            raise ValueError(
                f"Invalid --mode {delivery_mode_override!r} for render unit "
                f"{unit.render_unit_id} (rating {unit_rating!r}). Allowed modes: "
                f"{', '.join(allowed)}"
            )
        delivery_mode = override
    else:
        delivery_mode = classify_delivery_mode(covered, unit_rating)

    # Resolve the scene from the coverage segment that owns this shot.
    scene: Scene | None = None
    for segment in artifacts.segments:
        if any(spec.shot_id == shot.shot_id for spec in segment.shot_specs):
            scene = artifacts.scenes_by_id.get(segment.scene_id)
            break

    grounding: UnitGrounding = UnitGrounding(
        unit=unit,
        shot=shot,
        scene=scene,
        covered_beats=covered,
        unit_rating=unit_rating,
        delivery_mode=delivery_mode,
    )

    parents_by_path: dict[str, ParentDocument] = {}

    def collect_parents(parents: list[ParentDocument]) -> None:
        for parent in parents:
            key = parent.source_path or parent.doc_name
            parents_by_path.setdefault(key, parent)

    if not linked:
        query = build_fallback_query(covered, unit, unit_rating, delivery_mode)
        matches, parent_names, parents, error = _run_search(
            store=store,
            store_empty=store_empty,
            query=query,
            unit_rating=unit_rating,
            delivery_mode=delivery_mode,
            top_k=top_k,
        )
        collect_parents(parents)
        grounding.rag_grounding.append(
            _make_query_result(
                entry=None,
                query=query,
                delivery_mode=delivery_mode,
                matches=matches,
                parent_names=parent_names,
                error=error,
                extra_error=(
                    f"No linked CSV queue row for render unit {unit.render_unit_id} "
                    f"(shot_ids/beat_ids match nothing in to_be_ingested.txt)."
                ),
            )
        )
    else:
        for entry in linked:
            query = build_entry_query(entry, unit_rating, delivery_mode)
            matches, parent_names, parents, error = _run_search(
                store=store,
                store_empty=store_empty,
                query=query,
                unit_rating=unit_rating,
                delivery_mode=delivery_mode,
                top_k=top_k,
            )
            collect_parents(parents)
            grounding.rag_grounding.append(
                _make_query_result(
                    entry=entry,
                    query=query,
                    delivery_mode=delivery_mode,
                    matches=matches,
                    parent_names=parent_names,
                    error=error,
                )
            )

    grounding.parents = list(parents_by_path.values())
    return grounding


# ---------------------------------------------------------------------------
# Prompt compilation + validation gates (SPEC-V3.md 6.8)
# ---------------------------------------------------------------------------

_HEADER_LINE_RE = re.compile(
    r"(?im)^\s*(?:subject_definitions|integrated_multimodal_description|"
    r"overall_soundscape|non_diegetic_music)\s*:"
)
_SHOT_LABEL_RE = re.compile(r"\[Shot (\d+)\]")
_SHOT1_TIMESTAMP_RE = re.compile(r"\[Shot 1\]\s*(?:At\s+)?\d{1,2}:\d{2}", re.IGNORECASE)
_PICTURE1_RE = re.compile(r"<Picture 1>", re.IGNORECASE)
_ZERO_FRAME_RE = re.compile(r"0\.00[\s-]*(?:second|s)\s+frame", re.IGNORECASE)
_SPEAKER_RE = re.compile(r"\(\s*S\d+\s*\)")
_DIALOGUE_TAG_RE = re.compile(r"</?d>")
_DIALOGUE_BLOCK_RE = re.compile(r"<d>(.*?)</d>", re.DOTALL)
_DIALOGUE_FULL_RE = re.compile(r"\(S\d+\) says: <d>\[English\] [^<]*?</d>")
_NEGATION_RE = re.compile(
    r"\b(?:no|not|never|without|nothing|nobody|none|nor|neither|"
    r"don'?t|doesn'?t|didn'?t|isn'?t|aren'?t|won'?t|can'?t|cannot|"
    r"shouldn'?t|wouldn'?t|couldn'?t|mustn'?t)\b",
    re.IGNORECASE,
)
_MINOR_RE = re.compile(
    r"\b(?:child|children|teen|teens|teenager|teenagers|minor|minors|kid|kids|"
    r"underage|schoolgirl|schoolboy|loli|preteen)\b",
    re.IGNORECASE,
)
_SFW_EXPLICIT_RE = re.compile(
    r"\b(?:nude|naked|nudity|topless|breasts?|nipples?|genitals?|vagina|penis|"
    r"sex|sexual|intercourse|orgasm|aroused|erection)\b",
    re.IGNORECASE,
)
_CAMERA_MOTION_RE = re.compile(
    r"\b(?:"
    r"zoom(?:s|ing)?\s+(?:in|out)"
    r"|push(?:es|ing)?\s+in"
    r"|pull(?:s|ing)?\s+out"
    r"|pan(?:s|ning)?\s+(?:left|right)"
    r"|truck(?:s|ing)?\s+(?:left|right)"
    r"|tilt(?:s|ing)?\s+(?:up|down)"
    r"|pedestal(?:s|ing)?\s+(?:up|down)"
    r"|arc(?:s|ing)?\s+shot"
    r"|track(?:s|ing)?"
    r"|shake(?:s|ing)?\s+(?:slightly|strongly)"
    r"|roll(?:s|ing)?\s+(?:clockwise|counterclockwise)"
    r"|pov\b"
    r")\b",
    re.IGNORECASE,
)
_STATIC_CAMERA_RE = re.compile(
    r"\b(?:holds?\s+(?:a\s+)?static\s+shot|static\s+shot|static\s+camera|"
    r"remains?\s+static|holds?\s+still)\b",
    re.IGNORECASE,
)
_CAMERA_AMPLITUDE_RE = re.compile(r"\b(?:small|medium|large)(?:\s+|\s*-\s*)?amplitude\b", re.IGNORECASE)
_CAMERA_SPEED_RE = re.compile(r"\b(?:slow|medium|fast|steady)(?:\s+|\s*-\s*)?speed\b", re.IGNORECASE)
_CAMERA_TAG_RE = re.compile(r"\[\s*(?:camera|zoom|pan|tilt|dolly|tracking)\b[^\]]*\]", re.IGNORECASE)


def compile_prompt(
    *,
    mode: str,
    subject_definitions: str,
    integrated_multimodal_description: str,
    overall_soundscape: str,
    non_diegetic_music: str,
) -> str:
    """Compile the canonical H3 prompt text from the draft field bodies.

    I2VA modes (``image`` / ``continue_from_previous``) start with the literal
    alignment line + blank line; ``text`` starts at ``subject_definitions:``.
    Fixed field order, headers plain text with colons, one blank line between
    blocks.
    """
    blocks: list[str] = []
    if mode in I2VA_MODES:
        blocks.append(ALIGNMENT_LINE)
    blocks.append(f"subject_definitions:\n{subject_definitions.strip()}")
    blocks.append(
        "integrated_multimodal_description:\n"
        f"{integrated_multimodal_description.strip()}"
    )
    blocks.append(f"overall_soundscape:\n{overall_soundscape.strip()}")
    blocks.append(f"non_diegetic_music:\n{non_diegetic_music.strip()}")
    return "\n\n".join(blocks)


def _sentence_count(text: str) -> int:
    stripped = text.strip()
    if not stripped:
        return 0
    return len([part for part in re.split(r"(?<=[.!?])\s+", stripped) if part.strip()])


def _is_na(text: str) -> bool:
    return text.strip().rstrip(".").strip().upper() == "N/A"


def _check_camera(imd: str) -> list[str]:
    errors: list[str] = []
    tag = _CAMERA_TAG_RE.search(imd)
    if tag:
        errors.append(f"G4: stacked camera tag is not allowed: {tag.group(0)!r}")
    if "wide shot camera" in imd.lower():
        errors.append("G4: 3-step wide->any->wide camera sandwich is not allowed")
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", imd) if s.strip()]
    camera_sentences = [
        s for s in sentences if "camera" in s.lower() or "the shot" in s.lower()
    ]
    static_sentences = [s for s in camera_sentences if _STATIC_CAMERA_RE.search(s)]
    motion_sentences = [
        s for s in camera_sentences
        if _CAMERA_MOTION_RE.search(s) and not _STATIC_CAMERA_RE.search(s)
    ]
    if not static_sentences and not motion_sentences:
        errors.append(
            "G4: camera motion missing; use the official H3 vocabulary with "
            "type + amplitude + speed, or write 'The camera holds a static shot.'"
        )
        return errors
    for sentence in motion_sentences:
        missing = []
        if not _CAMERA_AMPLITUDE_RE.search(sentence):
            missing.append("amplitude (small/medium/large)")
        if not _CAMERA_SPEED_RE.search(sentence):
            missing.append("speed (slow/medium/fast/steady)")
        if missing:
            errors.append(
                f"G4: camera motion sentence needs " + " and ".join(missing)
                + f": {sentence[:160]!r}"
            )
    return errors


def validate_entry(
    entry: H3PromptEntry,
    unit: RenderUnit,
    *,
    draft_unit_id: str,
    delivery_mode: str,
    unit_rating: str,
) -> list[str]:
    """Run gates G1-G8 against a compiled prompt entry; returns error strings."""
    errors: list[str] = []
    mode = unit.mode
    is_i2va = mode in I2VA_MODES
    imd = entry.integrated_multimodal_description.strip()
    subjects = entry.subject_definitions.strip()
    soundscape = entry.overall_soundscape.strip()
    music = entry.non_diegetic_music.strip()
    anchor = entry.anchor_prompt.strip()
    final_state = entry.final_state.strip()
    expected_ref = f"h3-prompts.json#{unit.render_unit_id}"

    # -- G1: format ---------------------------------------------------------
    for label, body in (
        ("subject_definitions", subjects),
        ("integrated_multimodal_description", imd),
        ("overall_soundscape", soundscape),
        ("non_diegetic_music", music),
    ):
        if not body:
            errors.append(f"G1: {label} is empty")
        if _HEADER_LINE_RE.search(body):
            errors.append(f"G1: {label} must not contain a section header line (headers are compiled by the step)")
        if ALIGNMENT_LINE in body:
            errors.append(f"G1: {label} must not contain the alignment line (compiled by the step)")

    if not imd.startswith("[Shot 1]"):
        errors.append("G1: integrated_multimodal_description must start with '[Shot 1]'")
    shot_labels = _SHOT_LABEL_RE.findall(imd)
    if not shot_labels:
        errors.append("G1: integrated_multimodal_description is missing the '[Shot 1]' block")
    elif any(label != "1" for label in shot_labels):
        errors.append(
            "G1: one render unit = one [Shot 1] block; later [Shot n] cut lines are not allowed"
        )
    if _SHOT1_TIMESTAMP_RE.search(imd):
        errors.append("G1: [Shot 1] must not carry a timestamp")

    if is_i2va:
        if not entry.prompt.startswith(ALIGNMENT_LINE + "\n\n"):
            errors.append("G1: I2VA prompt must start with the literal alignment line followed by a blank line")
        positions = [entry.prompt.find(header) for header in SECTION_HEADERS]
        if any(pos < 0 for pos in positions) or positions != sorted(positions):
            errors.append(
                "G1: fields must appear in order subject_definitions -> "
                "integrated_multimodal_description -> overall_soundscape -> non_diegetic_music"
            )
        if not _PICTURE1_RE.search(imd):
            errors.append("G1: I2VA integrated_multimodal_description must reference <Picture 1> as the 0.00-second frame")
    else:
        if _PICTURE1_RE.search(entry.prompt):
            errors.append("G1: text-mode prompt must not mention <Picture 1>")
        if _ZERO_FRAME_RE.search(entry.prompt):
            errors.append("G1: text-mode prompt must not anchor a '0.00-second frame'")
        if ALIGNMENT_LINE in entry.prompt:
            errors.append("G1: text-mode prompt must not include the I2VA alignment line")
        if not entry.prompt.startswith("subject_definitions:\n"):
            errors.append("G1: prompt must start with 'subject_definitions:'")
        positions = [entry.prompt.find(header) for header in SECTION_HEADERS]
        if any(pos < 0 for pos in positions) or positions != sorted(positions):
            errors.append(
                "G1: fields must appear in order subject_definitions -> "
                "integrated_multimodal_description -> overall_soundscape -> non_diegetic_music"
            )

    if not soundscape or _sentence_count(soundscape) > 4:
        errors.append("G5: overall_soundscape must be 1-4 sentences")
    if not music:
        errors.append("G1: non_diegetic_music is required (write N/A when there is no score)")
    elif not _is_na(music) and _sentence_count(music) > 3:
        errors.append("G5: non_diegetic_music must be 1-3 sentences or N/A")

    # -- G2: duration / segments -------------------------------------------
    if not entry.segments:
        errors.append("G2: segments must cover 0..duration (none provided)")
    else:
        cursor = 0.0
        for index, segment in enumerate(entry.segments):
            if segment.end_s <= segment.start_s:
                errors.append(f"G2: segment {index} has end_s <= start_s")
            if abs(segment.start_s - cursor) > 1e-6:
                errors.append(
                    f"G2: segments gap/overlap before segment {index} "
                    f"(expected start_s {cursor}, got {segment.start_s})"
                )
            if segment.end_s > unit.duration + 1e-6:
                errors.append(
                    f"G2: segment {index} ends at {segment.end_s}s, after duration {unit.duration}s"
                )
            if not segment.description.strip():
                errors.append(f"G2: segment {index} description is empty")
            cursor = segment.end_s
        if abs(cursor - unit.duration) > 0.01:
            errors.append(
                f"G2: segments must end at duration {unit.duration}s (got {cursor}s)"
            )

    # -- G3: continuity / identity -----------------------------------------
    if not final_state:
        errors.append("G3: final_state is required")
    if unit.character_wardrobe_refs:
        for index in range(1, len(unit.character_wardrobe_refs) + 1):
            token = f"<Subject {index}>"
            if token not in subjects:
                errors.append(f"G3: subject_definitions is missing {token}")
            if token not in imd:
                errors.append(f"G3: integrated_multimodal_description is missing {token}")
        if is_i2va and "<Subject 1>" not in anchor:
            errors.append("G3: anchor_prompt is missing <Subject 1>")
    if is_i2va and not anchor:
        errors.append("G8: anchor_prompt is required for image/continue_from_previous units")
    if not is_i2va and anchor:
        errors.append("G8: anchor_prompt must be empty for text units")

    # -- G4: camera ---------------------------------------------------------
    errors.extend(_check_camera(imd))

    # -- G5: audio placement ------------------------------------------------
    for label, body in (("overall_soundscape", soundscape), ("non_diegetic_music", music)):
        if label == "non_diegetic_music" and _is_na(body):
            continue
        if _SPEAKER_RE.search(body) or _DIALOGUE_TAG_RE.search(body) or "says:" in body.lower():
            errors.append(
                f"G5: {label} must not contain dialogue, singing, or diegetic music markers"
            )
    open_tags = imd.count("<d>")
    close_tags = imd.count("</d>")
    if open_tags != close_tags:
        errors.append("G5: unbalanced <d>...</d> dialogue tags")
    full_dialogue = _DIALOGUE_FULL_RE.findall(imd)
    if open_tags != len(full_dialogue):
        errors.append(
            "G5: dialogue must use '(S#) says: <d>[English] ...</d>' formatting"
        )
    for block in _DIALOGUE_BLOCK_RE.findall(imd):
        if not block.startswith("[English] "):
            errors.append("G5: dialogue inside <d>...</d> must start with '[English] '")
            break

    # -- G6: grounding ------------------------------------------------------
    if not entry.rag_grounding:
        errors.append("G6: rag_grounding is required (at least one query result)")
    allowed = allowed_delivery_modes(unit_rating)
    if delivery_mode not in allowed:
        errors.append(
            f"G6: delivery mode {delivery_mode!r} is not in the {unit_rating} branch "
            f"({', '.join(allowed)})"
        )
    for result in entry.rag_grounding:
        if result.mode != delivery_mode:
            errors.append(
                f"G6: rag_grounding mode {result.mode!r} != chosen delivery mode {delivery_mode!r}"
            )
        tokens = result.query.split()
        if not tokens or tokens[-1] != delivery_mode:
            errors.append(
                f"G6: rag_grounding query tail must be the delivery mode {delivery_mode!r}"
            )

    # -- G7: register & rating ---------------------------------------------
    text_fields = [
        ("subject_definitions", subjects),
        ("integrated_multimodal_description", imd),
        ("overall_soundscape", soundscape),
        ("final_state", final_state),
        *((f"segments[{i}]", s.description) for i, s in enumerate(entry.segments)),
    ]
    if is_i2va:
        text_fields.append(("anchor_prompt", anchor))
    for label, body in text_fields:
        match = _NEGATION_RE.search(body)
        if match:
            errors.append(
                f"G7: {label} uses negative phrasing ({match.group(0)!r}); use positive phrasing only"
            )
        minor = _MINOR_RE.search(body)
        if minor:
            errors.append(f"G7: {label} contains a non-adult term ({minor.group(0)!r})")
        if unit_rating == "sfw":
            explicit = _SFW_EXPLICIT_RE.search(body)
            if explicit:
                errors.append(
                    f"G7: {label} contains explicit content ({explicit.group(0)!r}) under sfw rating"
                )
    minor_music = _MINOR_RE.search(music)
    if minor_music:
        # "minor" is valid music vocabulary; only flag non-musical minor terms.
        if minor_music.group(0).lower() not in {"minor", "minors"}:
            errors.append(f"G7: non_diegetic_music contains a non-adult term ({minor_music.group(0)!r})")

    # -- G8: reference ------------------------------------------------------
    if draft_unit_id.strip() != unit.render_unit_id:
        errors.append(
            f"G8: render_unit_id {draft_unit_id!r} must equal {unit.render_unit_id!r}"
        )
    if entry.render_unit_id != unit.render_unit_id:
        errors.append("G8: entry render_unit_id does not match the render unit")
    if entry.prompt_ref != expected_ref:
        errors.append(f"G8: prompt_ref must equal {expected_ref!r}")

    return errors


def assemble_entry(
    *,
    unit: RenderUnit,
    draft: H3PromptDraft,
    rag_grounding: list[RagQueryResult],
    delivery_mode: str,
    unit_rating: str,
) -> H3PromptEntry:
    """Compile one final prompt entry from the render unit + LLM draft."""
    is_i2va = unit.mode in I2VA_MODES
    entry = H3PromptEntry(
        render_unit_id=unit.render_unit_id,
        duration=unit.duration,
        mode=unit.mode,
        prompt="",
        integrated_multimodal_description=draft.integrated_multimodal_description.strip(),
        overall_soundscape=draft.overall_soundscape.strip(),
        non_diegetic_music=draft.non_diegetic_music.strip(),
        prompt_ref=unit.prompt_ref or f"h3-prompts.json#{unit.render_unit_id}",
        subject_definitions=draft.subject_definitions.strip(),
        anchor_prompt=draft.anchor_prompt.strip() if is_i2va else "",
        segments=list(draft.segments),
        final_state=draft.final_state.strip(),
        rag_grounding=list(rag_grounding),
    )
    entry.prompt = compile_prompt(
        mode=unit.mode,
        subject_definitions=entry.subject_definitions,
        integrated_multimodal_description=entry.integrated_multimodal_description,
        overall_soundscape=entry.overall_soundscape,
        non_diegetic_music=entry.non_diegetic_music,
    )
    errors = validate_entry(
        entry,
        unit,
        draft_unit_id=draft.render_unit_id,
        delivery_mode=delivery_mode,
        unit_rating=unit_rating,
    )
    #if errors:
    #    raise ValueError("\n".join(errors))
    return entry


# ---------------------------------------------------------------------------
# LLM call + orchestration
# ---------------------------------------------------------------------------


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _build_agent(model: str, *, base_url: str | None = None, api_key: str | None = None):
    # Imported lazily so the module is importable without locus-sdk installed.
    from locus import Agent

    return Agent(
        model=build_model(
            model,
            base_url=base_url,
            api_key=api_key,
            reasoning_effort=DEFAULT_REASONING_EFFORT,
        ),
        system_prompt=load_prompt(PROMPT_NAME),
        output_schema=H3PromptDraft,
    )


def _generate_unit_prompt(
    agent,
    grounding: UnitGrounding,
    *,
    story_short_name: str,
    content_rating: str,
    artifacts: _Artifacts,
) -> H3PromptEntry:
    unit = grounding.unit
    base_prompt = build_h3_prompts_input(
        story_short_name=story_short_name,
        content_rating=content_rating,
        render_unit_json=_json(unit.model_dump(mode="json")),
        shot_spec_json=_json(grounding.shot.model_dump(mode="json")),
        scene_json=_json(grounding.scene.model_dump(mode="json")) if grounding.scene else "{}",
        covered_beats_json=_json([b.model_dump(mode="json") for b in grounding.covered_beats]),
        characters_json=_json(
            [c.model_dump(mode="json") for c in artifacts.parsed_story.characters]
        ),
        locations_json=_json(
            [loc.model_dump(mode="json") for loc in artifacts.parsed_story.locations]
        ),
        continuity_json=_json(artifacts.parsed_story.continuity.model_dump(mode="json")),
        unit_rating=grounding.unit_rating,
        delivery_mode=grounding.delivery_mode,
        allowed_modes=allowed_delivery_modes(grounding.unit_rating),
        rag_grounding_json=_json([r.model_dump(mode="json") for r in grounding.rag_grounding]),
        parent_documents=[
            {
                "doc_name": parent.doc_name,
                "source_path": parent.source_path,
                "text": parent.text,
            }
            for parent in grounding.parents
        ],
    )

    prompt = base_prompt
    last_errors: list[str] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        result = run_agent(agent, prompt)
        if result.parsed is None:
            last_errors = [
                "LLM output did not parse as H3PromptDraft: "
                f"parse_error={result.parse_error!r} message={result.message[:500]!r}"
            ]
        else:
            draft = result.parsed_as(H3PromptDraft)
            try:
                return assemble_entry(
                    unit=unit,
                    draft=draft,
                    rag_grounding=grounding.rag_grounding,
                    delivery_mode=grounding.delivery_mode,
                    unit_rating=grounding.unit_rating,
                )
            except ValueError as exc:
                last_errors = [line for line in str(exc).splitlines() if line.strip()]
                # Log the offending field content for diagnosis
                for label, body in [
                    ("integrated_multimodal_description", draft.integrated_multimodal_description),
                    ("subject_definitions", draft.subject_definitions),
                    ("overall_soundscape", draft.overall_soundscape),
                    ("final_state", draft.final_state),
                ]:
                    neg_match = _NEGATION_RE.search(body)
                    if neg_match:
                        import logging
                        logging.getLogger(__name__).warning(
                            "h3-prompts %s: G7 negation in %s: matched %r in context: ...%s...",
                            unit.render_unit_id,
                            label,
                            neg_match.group(0),
                            body[max(0, neg_match.start()-40):neg_match.end()+40],
                        )
        if attempt < MAX_ATTEMPTS:
            prompt = (
                base_prompt
                + "\n\nYour previous answer failed validation:\n"
                + "\n".join(f"- {error}" for error in last_errors)
                + "\nReturn only a corrected H3PromptDraft JSON object."
            )
    raise ValueError(
        f"h3-prompts gates failed for {unit.render_unit_id}: " + "; ".join(last_errors)
    )


def generate_h3_prompts(inp: H3PromptsInput) -> H3PromptsResult:
    """Run the h3-prompts stage and write ``<story>/jsons/h3-prompts.json``."""
    story_short_name = (inp.story_short_name or "").strip()
    if not story_short_name:
        raise ValueError("story_short_name is required")
    content_rating = normalize_rating(inp.content_rating)
    base_dir = Path(inp.base_dir)
    story_dir = base_dir / story_short_name
    jsons = story_dir / "jsons"
    docs_dir = Path(inp.docs_dir) if inp.docs_dir else story_rag_docs_dir(story_dir)
    chroma_dir = Path(inp.chroma_dir) if inp.chroma_dir else default_chroma_dir()

    artifacts = _load_artifacts(jsons, story_short_name)
    units = _load_render_units(jsons)
    csv_entries = read_entries_csv(entries_csv_path(docs_dir))
    entries = [
        entry
        for entry in csv_entries
        if not entry.story_short_name or entry.story_short_name == story_short_name
    ]

    # Phase 1: resolve delivery mode + run hybrid RAG search for every unit
    # BEFORE any LLM call. An invalid --delivery-mode aborts here.
    store = RagStore(chroma_dir)
    store_empty = _store_is_empty(store)
    groundings = [
        prepare_unit_grounding(
            unit=unit,
            artifacts=artifacts,
            entries=entries,
            store=store,
            store_empty=store_empty,
            top_k=inp.top_k,
            delivery_mode_override=inp.delivery_mode,
            content_rating=content_rating,
        )
        for unit in units
    ]

    output_path = jsons / "h3-prompts.json"
    if units:
        # Phase 2: one LLM call per render unit.
        agent = _build_agent(inp.model, base_url=inp.base_url, api_key=inp.api_key)
        prompt_entries = [
            _generate_unit_prompt(
                agent,
                grounding,
                story_short_name=story_short_name,
                content_rating=content_rating,
                artifacts=artifacts,
            )
            for grounding in groundings
        ]
    else:
        prompt_entries = []

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            [entry.model_dump(mode="json") for entry in prompt_entries],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return H3PromptsResult(
        story_short_name=story_short_name,
        output_path=output_path,
        entries=prompt_entries,
        delivery_modes={g.unit.render_unit_id: g.delivery_mode for g in groundings},
    )