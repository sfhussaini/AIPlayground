"""Schema for scenes output (SPEC-V3.md 3.2)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LocationOverrides(BaseModel):
    """Scene-specific location details."""

    time_of_day: str | None = Field(default=None, description="e.g. morning, noon, dusk, night")
    weather: str | None = Field(default=None, description="Scene weather/atmosphere")
    set_dressing: str | None = Field(default=None, description="Scene-specific set dressing details")


class Scene(BaseModel):
    """A scene: instance of characters + location + time + situation."""

    scene_id: str = Field(description="Scene ID matching parsed-story scene reference")
    order: int = Field(ge=1, description="1-based scene order")
    location_id: str = Field(description="Reference to parsed-story.locations.location_id")
    time: str = Field(description="Story-time label for the scene")
    location_overrides: LocationOverrides = Field(default_factory=LocationOverrides)
    characters_present: list[str] = Field(
        description="Character IDs present in this scene (references parsed-story.characters.character_id)"
    )
    purpose: str = Field(description="Narrative purpose of the scene")
    continuity_ref: str = Field(default="", description="Continuity/style reference")
    beats: list[str] = Field(
        default_factory=list,
        description="Beat IDs belonging to this scene (expanded in scene-beats.json; may be empty placeholders at this step)",
    )


class ScenesOutput(BaseModel):
    """LLM-facing wrapper. The saved artifact is the `scenes` array (SPEC 3.2)."""

    scenes: list[Scene]
