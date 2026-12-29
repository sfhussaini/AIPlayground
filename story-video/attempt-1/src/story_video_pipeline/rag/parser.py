"""Markdown parser for action+outfit documents (spec §5).

Parses YAML frontmatter, the ``## Outfit Layers`` inventory, and the
``## Step by Step Body movements`` tree (``### SFW/NSFW Movements`` ->
``#### <Mode> Movements`` -> numbered steps with coverage ledgers).

Coverage ledger grammar (per step)::

    1. step 1: <description>
       -> body: [upper_arm_L, ...]              (optional)
       - after -> covered: garment->zones; ...
       - after -> exposed: zone, zone, ...

Arrow glyphs (``->`` / ``>``) and the unicode arrows used in authored
documents are all accepted; parsing is normalized to internal names.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from .config import NSFW_MODE_DISPLAY, SFW_MODE_DISPLAY
from .models import ActionDocument, CoverageStep, ModeBlock, OutfitLayer

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\r?\n|\Z)", re.DOTALL)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
STEP_RE = re.compile(r"^\s*(\d+)\.\s*step\s*(\d+)\s*:\s*(.*)$")
BODY_RE = re.compile(r"^\s*(?:->|→)\s*body\s*:\s*\[(.*?)\]\s*$")
COVERED_RE = re.compile(r"^\s*-\s*after\s*(?:->|→)\s*covered\s*:\s*(.*)$")
EXPOSED_RE = re.compile(r"^\s*-\s*after\s*(?:->|\u2192)\s*exposed\s*:\s*(.*)$")
GARMENT_ZONE_RE = re.compile(r"^\s*([A-Za-z0-9_\- ]+?)\s*(?:->|→|=>)\s*(.+?)\s*$")


class ParserError(ValueError):
    """Raised when a document violates the §5 structural grammar."""

    def __init__(self, message: str, source: str | None = None, line: int | None = None):
        where = f"{source}:{line}" if source and line else source or "?"
        super().__init__(f"{where}: {message}")


def _split_list(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _parse_garment_zones(text: str) -> dict[str, list[str]]:
    """Parse ``blouse->chest, back; saree->torso, hips`` into a dict.

    A bare ``none`` (or empty) ledger means no garment covers anything at
    this point (e.g. the final step of an ``explicit`` mode block); it is
    accepted as an empty mapping instead of a parse error.
    """
    result: dict[str, list[str]] = {}
    for entry in text.split(";"):
        entry = entry.strip()
        if not entry or entry.lower() == "none":
            continue
        m = GARMENT_ZONE_RE.match(entry)
        if not m:
            raise ParserError(f"cannot parse garment->zones entry {entry!r}")
        garment = m.group(1).strip()
        zones = _split_list(m.group(2))
        if not zones:
            raise ParserError(f"garment {garment!r} has no zones")
        result[garment] = zones
    return result


def parse_frontmatter(text: str, source: str | None = None) -> tuple[dict, str]:
    """Split and parse the YAML frontmatter block. Returns (meta, body)."""
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise ParserError("missing YAML frontmatter (--- ... ---)", source, 1)
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as exc:
        raise ParserError(f"invalid YAML frontmatter: {exc}", source) from exc
    if not isinstance(meta, dict):
        raise ParserError("frontmatter must be a YAML mapping", source)
    return meta, text[m.end() :]


def _parse_outfit_layers(lines: list[str], source: str | None) -> tuple[list[OutfitLayer], str]:
    layers: list[OutfitLayer] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        m = STEP_RE.match(raw)
        if not m:
            raise ParserError(f"outfit layer line is not 'N. step N: ...': {line!r}", source)
        if int(m.group(1)) != int(m.group(2)):
            raise ParserError(f"step number mismatch in outfit layer: {line!r}", source)
        body = m.group(3).strip()
        # 'base layer - shorts (cotton)' -> name='base layer - shorts'? No:
        # the layer name is the text before the first ' - ' separator.
        name, _, details = body.partition(" - ")
        layers.append(OutfitLayer(step=int(m.group(2)), name=name.strip(), details=details.strip()))
    return layers, "\n".join(lines)


def _parse_step(lines: list[str], source: str | None, start: int) -> tuple[CoverageStep, int]:
    """Parse one numbered step block starting at ``lines[start]``.

    Returns the step and the index of the first line *after* the block.
    """
    m = STEP_RE.match(lines[start])
    if not m:
        raise ParserError(f"expected a numbered step, got {lines[start]!r}", source, start + 1)
    step = CoverageStep(step=int(m.group(2)), description=m.group(3).strip())
    idx = start + 1
    saw_covered = saw_exposed = False
    while idx < len(lines):
        raw = lines[idx]
        if STEP_RE.match(raw) or HEADING_RE.match(raw):
            break
        bm = BODY_RE.match(raw)
        cm = COVERED_RE.match(raw)
        em = EXPOSED_RE.match(raw)
        if bm:
            step.body_parts = _split_list(bm.group(1))
        elif cm:
            step.after_covered = _parse_garment_zones(cm.group(1))
            saw_covered = True
        elif em:
            step.after_exposed = _split_list(em.group(1))
            saw_exposed = True
        elif raw.strip():
            raise ParserError(f"unexpected line inside step block: {raw.strip()!r}", source, idx + 1)
        step.raw_lines.append(raw)
        idx += 1
    if not saw_covered or not saw_exposed:
        missing = "after -> covered" if not saw_covered else "after -> exposed"
        raise ParserError(
            f"step {step.step} is missing '{missing}' (spec §9.1 step completeness)",
            source,
            start + 1,
        )
    return step, idx


def _parse_mode_block(
    heading: str, lines: list[str], rating: str, source: str | None, start_line: int
) -> ModeBlock | None:
    """Parse one ``#### <Mode> Movements`` block.

    Returns ``None`` when the heading is not a configured mode of the
    branch (the §4 taxonomy in :mod:`.config`): LLM-authored documents may
    carry blocks for modes that are not active in the taxonomy, and those
    are skipped instead of failing the whole document.
    """
    display = SFW_MODE_DISPLAY if rating == "sfw" else NSFW_MODE_DISPLAY
    mode = next((tag for tag, name in display.items() if heading.lower() == f"{name.lower()} movements"), None)
    if mode is None:
        return None
    steps: list[CoverageStep] = []
    idx = 0
    while idx < len(lines):
        if STEP_RE.match(lines[idx]):
            step, idx = _parse_step(lines, source, idx)
            steps.append(step)
        else:
            idx += 1
    return ModeBlock(rating=rating, mode=mode, heading=heading, steps=steps, text="\n".join(lines).strip())


def parse_document(text: str, source: str | None = None) -> ActionDocument:
    """Parse a full action+outfit markdown document (spec §5)."""
    meta, body = parse_frontmatter(text, source)
    lines = body.splitlines()

    doc = ActionDocument(
        source_path=source or "<string>",
        name=str(meta.get("name", "")),
        doc_type=str(meta.get("type", "action")),
        rating=[str(r).lower() for r in (meta.get("rating") or [])],
        mode=[str(m).lower() for m in (meta.get("mode") or [])],
        tags=[str(t) for t in (meta.get("tags") or [])],
        description=str(meta.get("description", "")),
        frontmatter=meta,
    )

    # Walk headings; collect sections by level.
    current_h2: str | None = None
    current_h3: str | None = None
    current_h4: str | None = None
    h2_lines: dict[str, list[str]] = {}
    h4_blocks: list[tuple[str, str, str, list[str], int]] = []  # (h2, h3, h4, lines, start)

    for no, raw in enumerate(lines):
        hm = HEADING_RE.match(raw)
        if hm:
            level, heading_text = len(hm.group(1)), hm.group(2).strip()
            current_h4 = None
            if level == 2:
                current_h2, current_h3 = heading_text, None
                h2_lines[heading_text] = []
            elif level == 3:
                current_h3 = heading_text
            elif level == 4:
                current_h4 = heading_text
                if current_h2 and current_h3:
                    h4_blocks.append((current_h2, current_h3, heading_text, [], no + 1))
            continue
        if current_h4 is not None and h4_blocks:
            h4_blocks[-1][3].append(raw)
        elif current_h2 is not None:
            h2_lines.setdefault(current_h2, []).append(raw)

    # Outfit layers section.
    for h2, section_lines in h2_lines.items():
        if h2.strip().lower() == "outfit layers":
            doc.outfit_layers, doc.outfit_text = _parse_outfit_layers(section_lines, source)

    # Movement sections: only under '## Step by Step Body movements'.
    for h2, h3, h4, block_lines, start_line in h4_blocks:
        if "step by step" not in h2.lower():
            continue
        rating = (
            "nsfw" if "nsfw" in h3.lower() else "sfw" if "sfw" in h3.lower() else None
        )
        if rating is None:
            raise ParserError(f"unknown rating branch H3 {h3!r}", source, start_line)
        block = _parse_mode_block(h4, block_lines, rating, source, start_line)
        if block is None:
            continue  # mode not in the active taxonomy; skip the block
        if rating == "sfw":
            doc.sfw_blocks.append(block)
        else:
            doc.nsfw_blocks.append(block)

    return doc


def load_document(path: str | Path) -> ActionDocument:
    """Load and parse a markdown document from disk."""
    path = Path(path)
    return parse_document(path.read_text(encoding="utf-8"), source=str(path))