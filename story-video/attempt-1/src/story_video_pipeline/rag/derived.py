"""Derived metadata computed at ingest (spec §8 — not authored).

Before/after/peak coverage facts cannot be expressed by per-step chunks in
a single lookup, so they are derived from the parsed ledgers and attached
to every chunk.

Interpretation notes:

* ``coverage_before`` is the ``## Outfit Layers`` baseline: the garment
  inventory that exists before any movement step executes.
* Per rating branch, ``coverage_after`` is the union of the *last* step's
  covered/exposed ledgers across that branch's mode blocks (different
  modes may end in different exposure states; the union is the branch's
  terminal coverage envelope).
* ``peak_exposure`` is the union of every step's ``after -> exposed``
  zones for that rating branch.
* ``coverage_union`` is the union of every step's covered zones per
  garment for that rating branch.
"""

from __future__ import annotations

from .config import RATING_NSFW, RATING_SFW
from .models import ActionDocument, DerivedCoverage


def _union_zones(zone_lists: list[list[str]]) -> list[str]:
    seen: dict[str, None] = {}
    for zones in zone_lists:
        for zone in zones:
            seen.setdefault(zone)
    return sorted(seen)


def _garment_union(blocks: list) -> dict[str, list[str]]:
    """Union of covered zones per garment across a branch's mode blocks."""
    result: dict[str, list[str]] = {}
    for block in blocks:
        for step in block.steps:
            for garment, zones in step.after_covered.items():
                result.setdefault(garment, [])
                for zone in zones:
                    if zone not in result[garment]:
                        result[garment].append(zone)
    return {g: sorted(z) for g, z in sorted(result.items())}


def _terminal_coverage(blocks: list) -> dict:
    """Union of last-step covered/exposed ledgers across a branch."""
    covered: dict[str, list[str]] = {}
    exposed: list[str] = []
    for block in blocks:
        if not block.steps:
            continue
        last = block.steps[-1]
        for garment, zones in last.after_covered.items():
            bucket = covered.setdefault(garment, [])
            for zone in zones:
                if zone not in bucket:
                    bucket.append(zone)
        for zone in last.after_exposed:
            if zone not in exposed:
                exposed.append(zone)
    return {"covered": {g: sorted(z) for g, z in sorted(covered.items())}, "exposed": sorted(exposed)}


def derive_coverage(doc: ActionDocument) -> DerivedCoverage:
    """Compute all §8 derived aggregates for one document."""
    sfw = doc.sfw_blocks
    nsfw = doc.nsfw_blocks

    peak = {
        RATING_SFW: _union_zones([s.after_exposed for b in sfw for s in b.steps]),
        RATING_NSFW: _union_zones([s.after_exposed for b in nsfw for s in b.steps]),
    }
    union = {
        RATING_SFW: _garment_union(sfw),
        RATING_NSFW: _garment_union(nsfw),
    }
    after = {
        RATING_SFW: _terminal_coverage(sfw),
        RATING_NSFW: _terminal_coverage(nsfw),
    }
    before = {
        "garment_inventory": doc.garment_inventory(),
        "note": "baseline from '## Outfit Layers' before any movement step",
    }
    modes = {
        RATING_SFW: sorted({b.mode for b in sfw}),
        RATING_NSFW: sorted({b.mode for b in nsfw}),
    }
    return DerivedCoverage(
        coverage_before=before,
        coverage_after=after,
        peak_exposure=peak,
        coverage_union=union,
        modes=modes,
    )