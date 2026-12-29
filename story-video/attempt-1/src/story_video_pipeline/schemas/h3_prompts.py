"""Schemas for the h3-prompts artifact (SPEC-V3.md 3.6).

The h3-prompts step turns each render unit into one MiniMax H3 prompt in the
canonical template (alignment line + ``subject_definitions:`` +
``integrated_multimodal_description:`` + ``overall_soundscape:`` +
``non_diegetic_music:`` for I2VA modes; three core fields after
``subject_definitions:`` for ``text`` mode) and attaches its RAG grounding.
Hybrid RAG search happens in h3-prompts, never in h3-render-plan.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .render_plan import RenderMode


class RagMatch(BaseModel):
    """One fused RAG hit attached to a prompt entry."""

    chunk_id: str
    doc_name: str
    source_path: str = ""
    chunk_type: str = ""
    rating: str | None = None
    mode: str | None = None
    heading_path: list[str] = Field(default_factory=list)
    score: float = 0.0
    sources: list[str] = Field(default_factory=list)
    preview: str = ""


class RagQueryResult(BaseModel):
    """RAG search outcome for one linked Stage 1 CSV entry query.

    ``mode`` records the delivery mode chosen for the render unit (classified
    from the covered beats + unit rating, or set by ``--delivery-mode``). It is
    the same value on every query result for that unit.
    """

    entry_id: str | None = None
    query: str
    subject: str = ""
    gender: str = ""
    action: str = ""
    clothing: str = ""
    environment: str = ""
    mode: str | None = None
    matches: list[RagMatch] = Field(default_factory=list)
    parent_docs: list[str] = Field(default_factory=list)
    error: str | None = None


class PromptSegment(BaseModel):
    """One timecoded prompt segment (start_s..end_s within the unit duration)."""

    start_s: float = Field(ge=0)
    end_s: float = Field(le=15)
    description: str


class H3PromptDraft(BaseModel):
    """LLM-facing prompt bodies for one render unit.

    The step compiles the final ``prompt`` text from these fields (fixed
    header order, alignment line only for I2VA modes), copies
    ``render_unit_id`` / ``duration`` / ``mode`` / ``prompt_ref`` from the
    render plan, and attaches ``rag_grounding``.
    """

    render_unit_id: str = Field(description="Render unit ID copied from the input (e.g. 'ru-shot-01-01').")
    subject_definitions: str = Field(
        description=(
            "Body of the subject_definitions: field. Visible appearance only for each present "
            "character, in render-unit character_wardrobe_refs order: '<Subject 1> is ...: "
            "hair, build, clothing/wardrobe state at 0.00 s, carried items'. No personality, "
            "backstory, or voice."
        )
    )
    integrated_multimodal_description: str = Field(
        description=(
            "Body of the integrated_multimodal_description: field. Starts with '[Shot 1]' "
            "(no timestamp) and describes style, lighting, setting, the start state, the "
            "action phases in playback order, camera motion (official type + amplitude + "
            "speed), and any dialogue as (S#) says: <d>[English] ...</d>. One render unit = "
            "one [Shot 1] block; no [Shot 2] cut lines."
        )
    )
    overall_soundscape: str = Field(
        description=(
            "Body of the overall_soundscape: field. 1-4 sentences on ambient environment, "
            "physical action sounds, and non-verbal human sounds. Never repeat dialogue, "
            "singing, or diegetic music."
        )
    )
    non_diegetic_music: str = Field(
        description=(
            "Body of the non_diegetic_music: field. 1-3 sentences on score instruments, "
            "tempo, rhythm, dynamics, or the literal 'N/A' when there is no score."
        )
    )
    anchor_prompt: str = Field(
        default="",
        description=(
            "I2VA modes only (image / continue_from_previous): static description of the "
            "0.00-second first frame (Picture 1) - identity, wardrobe state at start, "
            "location, framing, lighting, key objects. Empty string for text mode."
        ),
    )
    segments: list[PromptSegment] = Field(
        default_factory=list,
        description="Timecoded action phases covering 0..duration with no gaps.",
    )
    final_state: str = Field(
        default="",
        description="Explicit end state (wardrobe, coverage, position, expression) at the final frame.",
    )


class H3PromptEntry(BaseModel):
    """One render unit's H3 prompt plus its RAG grounding (SPEC-V3.md 3.6)."""

    render_unit_id: str
    duration: int = Field(ge=4, le=15)
    mode: RenderMode = "text"
    prompt: str
    integrated_multimodal_description: str
    overall_soundscape: str
    non_diegetic_music: str
    prompt_ref: str = ""
    subject_definitions: str = ""
    anchor_prompt: str = ""
    segments: list[PromptSegment] = Field(default_factory=list)
    final_state: str = ""
    rag_grounding: list[RagQueryResult] = Field(default_factory=list)
