"""Schema for coverage-segments output (SPEC-V3.md 3.4)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ShotType = Literal["wide", "medium", "close", "insert", "reaction", "establishing"]

ConformFlag = Literal["split", "merged", "insert_trim", "wardrobe_split"]

ReferenceRole = Literal[
    "character_identity", "wardrobe", "location", "motion", "camera", "style", "audio"
]


class Camera(BaseModel):
    """Camera setup/angle/movement for one shot spec."""

    setup: str
    angle: str
    movement: str
    lens: str = ""


class ReferenceInput(BaseModel):
    """One reference asset bound to a job (identity, wardrobe, location...)."""

    asset_id: str
    role: ReferenceRole
    character_id: str | None = None


class ShotSpec(BaseModel):
    """One camera setup/angle/framing/movement covering a range of beats."""

    shot_id: str
    order: int = Field(ge=1)
    covered_beats: list[str]
    shot_type: ShotType
    camera: Camera
    duration_band: Literal[4, 6, 8, 10, 12, 15]
    reference_inputs: list[ReferenceInput] = Field(default_factory=list)
    conform_flag: ConformFlag | None = None


class CoverageSegment(BaseModel):
    """Group of consecutive beats in one location/continuity block."""

    coverage_segment_id: str
    scene_id: str
    location_id: str
    time: str
    continuity_ref: str = ""
    beats: list[str]
    shot_specs: list[ShotSpec]


class CoverageSegmentsOutput(BaseModel):
    """LLM-facing/wrapper model. Saved artifact is the `coverage_segments` array."""

    coverage_segments: list[CoverageSegment]