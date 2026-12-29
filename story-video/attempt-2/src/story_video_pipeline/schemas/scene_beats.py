"""Schema for scene-beats output (SPEC-V3.md 3.3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

BeatType = Literal["action", "dialogue", "reaction", "reveal", "transition"]
ActionPhase = Literal["setup", "action", "payoff", "settle"]


class CharacterWardrobe(BaseModel):
    """Wardrobe assignment for a character present in a beat."""

    character_id: str = Field(description="Character ID (must match characters_present entry)")
    wardrobe_description: str = Field(
        description="Visible clothing/costume/props worn by the character in this beat."
    )
    wardrobe_tags: list[str] = Field(default_factory=list)
    reference_assets: list[str] = Field(default_factory=list, description="Wardrobe-specific reference images.")


class Beat(BaseModel):
    """Smallest meaningful story change."""

    beat_id: str
    scene_id: str
    order: int = Field(ge=1)
    beat_type: BeatType
    description: str
    speaker: str | None = None
    characters_present: list[str] = Field(default_factory=list)
    action_tags: list[str] = Field(default_factory=list)
    action_phase: ActionPhase | None = None
    dialogue: str | None = None
    location_id: str = ""
    time: str = ""
    character_wardrobe: list[CharacterWardrobe] = Field(
        default_factory=list,
        description="Wardrobe assignment for each character present in this beat.",
    )


class SceneBeatsOutput(BaseModel):
    """LLM-facing wrapper. The saved artifact is the `beats` array (SPEC 3.3)."""

    beats: list[Beat]
