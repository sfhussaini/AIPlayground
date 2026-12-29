"""Schema for parse-story output (SPEC-V3.md 3.1)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Character(BaseModel):
    """Identity-level character entity. No wardrobe."""

    character_id: str = Field(description="Unique kebab-case id, e.g. char-ananya")
    name: str = Field(description="Display name")
    description: str = Field(
        description="Identity-level description only. No wardrobe, no camera, no scene-specific pose."
    )
    reference_assets: list[str] = Field(
        default_factory=list,
        description="Identity reference images/audio for the character.",
    )


class Location(BaseModel):
    """Place-level location entity."""

    location_id: str = Field(description="Unique kebab-case id, e.g. loc-rice-fields")
    name: str = Field(description="Display name")
    description: str = Field(description="Place-level description grounded in the story.")
    reference_assets: list[str] = Field(default_factory=list)
    notes: str = Field(default="", description="Optional ambiguity/assumption notes.")


class Continuity(BaseModel):
    """Global visual/style continuity constraints."""

    style_id: str = Field(default="default-realistic")
    visual_style: str = Field(description="Concise visual direction consistent with story and content rating.")
    world_notes: str = Field(
        default="",
        description="Setting/era assumptions. Prefix explicit assumptions with 'ASSUMPTION: '.",
    )


class ParsedStory(BaseModel):
    """Output of the parse-story step (SPEC 3.1)."""

    story_id: str = Field(description="Kebab-case story slug")
    title: str
    logline: str = Field(description="1-2 sentence factual summary of the full story.")
    characters: list[Character]
    locations: list[Location]
    continuity: Continuity
    scenes: list[str] = Field(description="Ordered scene_id references (expanded in scenes.json).")
