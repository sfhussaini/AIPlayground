"""Pydantic models for authored action+outfit documents and RAG chunks.

Mirrors the document specification (§5): YAML frontmatter, ``## Outfit
Layers`` inventory, and ``## Step by Step Body movements`` with one H4
mode block per mandatory mode (§4).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class OutfitLayer(BaseModel):
    """One entry of the ``## Outfit Layers`` inventory (not motion)."""

    step: int
    name: str
    details: str = ""


class CoverageStep(BaseModel):
    """One numbered movement step with its coverage ledger.

    Field names carry the tense per spec §5: ``after_covered`` maps a
    garment to the zones it still covers (``garment->zones`` attribution),
    ``after_exposed`` lists zones exposed at that point.
    """

    step: int
    description: str
    body_parts: list[str] = Field(default_factory=list)
    after_covered: dict[str, list[str]] = Field(default_factory=dict)
    after_exposed: list[str] = Field(default_factory=list)
    raw_lines: list[str] = Field(default_factory=list)


class ModeBlock(BaseModel):
    """One ``#### <Mode> Movements`` H4 block inside one rating branch."""

    rating: str  # "sfw" | "nsfw"
    mode: str  # taxonomy tag, e.g. "teasing"
    heading: str  # raw heading text, e.g. "Teasing Movements"
    steps: list[CoverageStep] = Field(default_factory=list)
    text: str = ""  # raw markdown of the block (without the heading line)


class ActionDocument(BaseModel):
    """A fully parsed action+outfit document (pre-validation)."""

    source_path: str
    name: str = ""
    doc_type: str = "action"
    rating: list[str] = Field(default_factory=list)
    mode: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    description: str = ""
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    outfit_layers: list[OutfitLayer] = Field(default_factory=list)
    outfit_text: str = ""
    sfw_blocks: list[ModeBlock] = Field(default_factory=list)
    nsfw_blocks: list[ModeBlock] = Field(default_factory=list)

    @property
    def path(self) -> Path:
        return Path(self.source_path)

    def all_blocks(self) -> list[ModeBlock]:
        return [*self.sfw_blocks, *self.nsfw_blocks]

    def garment_inventory(self) -> list[str]:
        """Garment names from ``## Outfit Layers`` (validation gate §9.3)."""
        return [layer.name for layer in self.outfit_layers]


class ChunkRecord(BaseModel):
    """One embeddable, retrievable chunk (spec §6.3 / §7).

    ``embedding_text`` is ``description + heading_path + section_text`` —
    the load-bearing anchor rule. ``metadata`` is the full chunk metadata
    set copied per §7 (frontmatter fields + derived aggregates §8).
    """

    chunk_id: str
    doc_name: str
    source_path: str
    chunk_type: str  # "outfit" | "mode_block"
    heading_path: list[str] = Field(default_factory=list)
    rating: str | None = None  # scalar for mode chunks; "all" for outfit
    mode: str | None = None  # scalar for mode chunks; "all" for outfit
    content: str = ""  # heading-path breadcrumb + section text
    embedding_text: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class DerivedCoverage(BaseModel):
    """Derived coverage metadata computed at ingest (spec §8)."""

    coverage_before: dict[str, Any] = Field(default_factory=dict)
    coverage_after: dict[str, Any] = Field(default_factory=dict)  # per rating
    peak_exposure: dict[str, Any] = Field(default_factory=dict)  # per rating
    coverage_union: dict[str, Any] = Field(default_factory=dict)  # per rating
    modes: dict[str, list[str]] = Field(default_factory=dict)  # per rating


class RetrievedChunk(BaseModel):
    """One fused retrieval hit."""

    chunk_id: str
    doc_name: str
    source_path: str
    chunk_type: str
    rating: str | None = None
    mode: str | None = None
    heading_path: list[str] = Field(default_factory=list)
    content: str = ""
    score: float = 0.0
    sources: list[str] = Field(default_factory=list)  # "vector" | "bm25"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ParentDocument(BaseModel):
    """Full parent document restored by small-to-big expansion (§6.2)."""

    doc_name: str
    source_path: str
    text: str


class SearchResponse(BaseModel):
    """Result of a hybrid search call."""

    query: str
    rating: str | None = None
    mode: str | None = None
    chunks: list[RetrievedChunk] = Field(default_factory=list)
    parents: list[ParentDocument] = Field(default_factory=list)