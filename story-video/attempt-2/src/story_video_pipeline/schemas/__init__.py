"""Pipeline artifact schemas."""

from .parsed_story import Character, Continuity, Location, ParsedStory
from .scene_beats import ActionPhase, Beat, BeatType, CharacterWardrobe, SceneBeatsOutput
from .coverage_segments import (
    Camera,
    ConformFlag,
    CoverageSegment,
    CoverageSegmentsOutput,
    ReferenceInput,
    ShotSpec,
    ShotType,
)
from .h3_prompts import (
    H3PromptDraft,
    H3PromptEntry,
    PromptSegment,
    RagMatch,
    RagQueryResult,
)
from .render_plan import (
    AnchorType,
    CharacterWardrobeRef,
    ContinuityAnchor,
    RenderMode,
    RenderUnit,
)
from .scenes import LocationOverrides, Scene, ScenesOutput

__all__ = [
    "ActionPhase",
    "AnchorType",
    "Beat",
    "BeatType",
    "Camera",
    "Character",
    "CharacterWardrobe",
    "CharacterWardrobeRef",
    "ConformFlag",
    "Continuity",
    "ContinuityAnchor",
    "CoverageSegment",
    "CoverageSegmentsOutput",
    "H3PromptDraft",
    "H3PromptEntry",
    "Location",
    "LocationOverrides",
    "ParsedStory",
    "PromptSegment",
    "RagMatch",
    "RagQueryResult",
    "ReferenceInput",
    "RenderMode",
    "RenderUnit",
    "Scene",
    "SceneBeatsOutput",
    "ScenesOutput",
    "ShotSpec",
    "ShotType",
]
