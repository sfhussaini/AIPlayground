"""Ingest-time validation gates (spec §9).

Each gate is a pure function over a parsed :class:`ActionDocument`;
:func:`validate_document` runs all of them and collects every failure so
one ingest run reports all problems at once instead of failing fast.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import (
    NSFW_MODE_TAGS,
    RATING_NSFW,
    RATING_SFW,
    SFW_MODE_TAGS,
    ZONE_VOCABULARY,
)
from .models import ActionDocument, ChunkRecord


@dataclass
class ValidationReport:
    """All gate failures for one document (empty ``errors`` = passes)."""

    source: str
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def fail(self, gate: str, message: str) -> None:
        self.errors.append(f"[{gate}] {message}")


def _zone_vocabulary_errors(doc: ActionDocument) -> list[str]:
    errors: list[str] = []
    for block in doc.all_blocks():
        for step in block.steps:
            for garment, zones in step.after_covered.items():
                for zone in zones:
                    if zone not in ZONE_VOCABULARY:
                        errors.append(
                            f"{block.rating}/{block.mode} step {step.step}: "
                            f"zone {zone!r} (garment {garment!r}) not in vocabulary"
                        )
            for zone in step.after_exposed:
                if zone not in ZONE_VOCABULARY:
                    errors.append(
                        f"{block.rating}/{block.mode} step {step.step}: "
                        f"exposed zone {zone!r} not in vocabulary"
                    )
    return errors


def _coverage_continuity_errors(doc: ActionDocument) -> list[str]:
    """Gate §9.2: no zone silently loses coverage without appearing exposed."""
    errors: list[str] = []
    for block in doc.all_blocks():
        steps = block.steps
        for prev, cur in zip(steps, steps[1:]):
            exposed = set(cur.after_exposed)
            for garment, zones in prev.after_covered.items():
                current_zones = set(cur.after_covered.get(garment, []))
                lost = [z for z in zones if z not in current_zones and z not in exposed]
                if lost:
                    errors.append(
                        f"{block.rating}/{block.mode}: step {cur.step} loses coverage "
                        f"of {garment}->{sorted(lost)} without exposing it"
                    )
    return errors


def _garment_attribution_errors(doc: ActionDocument) -> list[str]:
    """Gate §9.3: every outfit garment appears in step 1's covered field."""
    errors: list[str] = []
    inventory = set(doc.garment_inventory())
    for block in doc.all_blocks():
        if not block.steps:
            errors.append(f"{block.rating}/{block.mode}: mode block has no steps")
            continue
        first = block.steps[0]
        missing = inventory - set(first.after_covered)
        if missing:
            errors.append(
                f"{block.rating}/{block.mode} step 1: garments missing from "
                f"covered field: {sorted(missing)}"
            )
    return errors


def _mode_errors(doc: ActionDocument) -> list[str]:
    """Gates §9.5/§9.6: mode derivation + mandatory 10+10 completeness."""
    errors: list[str] = []
    sfw_tags = {b.mode for b in doc.sfw_blocks}
    nsfw_tags = {b.mode for b in doc.nsfw_blocks}

    missing_sfw = SFW_MODE_TAGS - sfw_tags
    missing_nsfw = NSFW_MODE_TAGS - nsfw_tags
    if missing_sfw:
        errors.append(f"missing SFW mode blocks: {sorted(missing_sfw)}")
    if missing_nsfw:
        errors.append(f"missing NSFW mode blocks: {sorted(missing_nsfw)}")

    declared = set(doc.mode)
    expected = SFW_MODE_TAGS | NSFW_MODE_TAGS
    if declared != expected:
        errors.append(
            f"frontmatter mode list != H4 union "
            f"(missing {sorted(expected - declared)}, extra {sorted(declared - expected)})"
        )
    return errors


def validate_document(doc: ActionDocument) -> ValidationReport:
    """Run every §9 gate; collect all failures."""
    report = ValidationReport(source=doc.source_path)

    if not doc.name:
        report.fail("frontmatter", "missing 'name'")
    if not doc.description:
        report.fail("frontmatter", "missing 'description' (primary embedding anchor)")
    if set(doc.rating) - {RATING_SFW, RATING_NSFW}:
        report.fail("frontmatter", f"unknown rating values: {sorted(set(doc.rating))}")
    if not doc.outfit_layers:
        report.fail("outfit", "missing '## Outfit Layers' entries")

    report.errors.extend(_zone_vocabulary_errors(doc))
    report.errors.extend(_coverage_continuity_errors(doc))
    report.errors.extend(_garment_attribution_errors(doc))
    report.errors.extend(_mode_errors(doc))
    return report


def validate_chunks(chunks: list[ChunkRecord], doc: ActionDocument) -> ValidationReport:
    """Gate §9.8: chunk anchor integrity.

    Every chunk's embedding text must contain ``description`` +
    ``heading_path``, and every chunk must carry the full metadata set.
    """
    report = ValidationReport(source=doc.source_path)
    required_meta = {"name", "type", "rating", "mode", "tags", "description", "source_path"}
    for chunk in chunks:
        if doc.description and doc.description not in chunk.embedding_text:
            report.fail(
                "chunk-anchor",
                f"{chunk.chunk_id}: embedding_text missing description",
            )
        breadcrumb = " > ".join(chunk.heading_path)
        if breadcrumb and breadcrumb not in chunk.embedding_text:
            report.fail(
                "chunk-anchor",
                f"{chunk.chunk_id}: embedding_text missing heading_path {breadcrumb!r}",
            )
        missing = required_meta - set(chunk.metadata)
        if missing:
            report.fail(
                "chunk-anchor",
                f"{chunk.chunk_id}: metadata missing keys {sorted(missing)}",
            )
    return report