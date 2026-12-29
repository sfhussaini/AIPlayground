"""Heading-aware chunking (spec §6.3 / §7).

Granularity: one chunk per H4 mode block (~150-400 tokens) plus one chunk
for the ``## Outfit Layers`` inventory. Every chunk carries:

* a heading-path breadcrumb (``name > SFW > Teasing Movements``) — the
  anti-orphan safeguard against 20 near-identical mode chunks;
* the full frontmatter metadata set copied onto the chunk (§7);
* derived coverage aggregates (§8);
* ``embedding_text = description + heading_path + section_text`` — the
  load-bearing anchor rule from §6.3.
"""

from __future__ import annotations

import json
import re

from .config import RATING_NSFW, RATING_SFW
from .derived import DerivedCoverage
from .models import ActionDocument, ChunkRecord

_ID_SAFE = re.compile(r"[^a-z0-9]+")


def _slug(value: str) -> str:
    return _ID_SAFE.sub("-", value.lower()).strip("-")


def chunk_document(doc: ActionDocument, derived: DerivedCoverage) -> list[ChunkRecord]:
    """Split a validated document into anchored, metadata-complete chunks."""
    chunks: list[ChunkRecord] = []
    base_meta = {
        "name": doc.name,
        "type": doc.doc_type,
        "description": doc.description,
        "source_path": doc.source_path,
        # YAML arrays serialized as JSON strings: Chroma metadata values
        # must be scalars, and JSON keeps exact-match parsing trivial.
        "tags": json.dumps(doc.tags),
        "rating_all": json.dumps(doc.rating),
        "mode_all": json.dumps(doc.mode),
        "coverage_before": json.dumps(derived.coverage_before),
        "coverage_after": json.dumps(derived.coverage_after),
        "peak_exposure": json.dumps(derived.peak_exposure),
        "coverage_union": json.dumps(derived.coverage_union),
        "doc_modes": json.dumps(derived.modes),
    }

    # --- Outfit Layers chunk ------------------------------------------------
    if doc.outfit_text.strip():
        heading_path = [doc.name, "Outfit Layers"]
        breadcrumb = " > ".join(heading_path)
        content = f"{breadcrumb}\n{doc.outfit_text.strip()}"
        meta = {
            **base_meta,
            "chunk_type": "outfit",
            "heading_path": breadcrumb,
            # Outfit chunks are rating-agnostic; "all" keeps them visible
            # to unfiltered queries. Rating-filtered queries narrow to mode
            # chunks and recover outfit context via parent expansion.
            "rating": "all",
            "mode": "all",
        }
        chunks.append(
            ChunkRecord(
                chunk_id=f"{_slug(doc.name)}::outfit",
                doc_name=doc.name,
                source_path=doc.source_path,
                chunk_type="outfit",
                heading_path=heading_path,
                rating="all",
                mode="all",
                content=content,
                embedding_text=f"{doc.description}\n[{breadcrumb}]\n{content}",
                metadata=meta,
            )
        )

    # --- One chunk per H4 mode block ----------------------------------------
    for block in doc.all_blocks():
        rating = block.rating
        rating_label = "SFW" if rating == RATING_SFW else "NSFW"
        heading_path = [doc.name, rating_label, block.heading]
        breadcrumb = " > ".join(heading_path)
        content = f"{breadcrumb}\n{block.text}" if block.text else breadcrumb
        meta = {
            **base_meta,
            "chunk_type": "mode_block",
            "heading_path": breadcrumb,
            "rating": rating,
            "mode": block.mode,
            # Per-rating derived aggregates for this branch (§8).
            "coverage_after_rating": json.dumps(derived.coverage_after.get(rating, {})),
            "peak_exposure_rating": json.dumps(derived.peak_exposure.get(rating, [])),
            "coverage_union_rating": json.dumps(derived.coverage_union.get(rating, {})),
        }
        chunks.append(
            ChunkRecord(
                chunk_id=f"{_slug(doc.name)}::{rating}::{_slug(block.mode)}",
                doc_name=doc.name,
                source_path=doc.source_path,
                chunk_type="mode_block",
                heading_path=heading_path,
                rating=rating,
                mode=block.mode,
                content=content,
                embedding_text=f"{doc.description}\n[{breadcrumb}]\n{content}",
                metadata=meta,
            )
        )

    return chunks