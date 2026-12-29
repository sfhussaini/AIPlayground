"""Schemas for the h3-render-plan artifact (SPEC-V3.md 3.5).

The render plan is purely structural: duration, mode, wardrobe refs,
reference inputs, effective duration, and the forward ``prompt_ref``.
RAG grounding lives on the h3-prompts artifact (``schemas/h3_prompts.py``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .coverage_segments import ReferenceInput

RenderMode = Literal["text", "image", "reference", "continue_from_previous"]
AnchorType = Literal["last_frame", "latent", "first_frame_ref"]


class ContinuityAnchor(BaseModel):
    """Continuation anchor for ``continue_from_previous`` render units."""

    from_render_unit_id: str
    anchor_type: AnchorType = "last_frame"
    context_frames: int = 22


class CharacterWardrobeRef(BaseModel):
    """Resolved wardrobe for one character in a render unit."""

    character_id: str
    wardrobe_description: str
    wardrobe_asset_ids: list[str] = Field(default_factory=list)


class RenderUnit(BaseModel):
    """One H3 generation unit (SPEC-V3.md 3.5 / section 7)."""

    render_unit_id: str
    shot_id: str
    order: int = Field(ge=1)
    duration: int = Field(ge=4, le=15)
    mode: RenderMode = "text"
    continuity_anchor: ContinuityAnchor | None = None
    character_wardrobe_refs: list[CharacterWardrobeRef] = Field(default_factory=list)
    reference_inputs: list[ReferenceInput] = Field(default_factory=list)
    effective_duration_seconds: float = 0.0
    prompt_ref: str = ""
