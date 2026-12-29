"""Derive RAG document entries (CSV queue) from coverage artifacts.

Stage 1 of the RAG bridge. Every coverage-segment beat already names a
subject (character), clothing (wardrobe), action (beat description), and
environment (location). :func:`derive_rag_entries` turns those into
single-action document specs that ``rag-ingest`` can author and ingest
without a human in the loop. The queue lives inside the story folder at
``<story>/rag_docs/to_be_ingested.txt`` as CSV (first four columns mirror the
``ingest_by_llm`` inputs: gender, action, clothing, rating).
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

from pydantic import BaseModel, Field

from story_video_pipeline.rag.config import default_docs_dir
from story_video_pipeline.schemas import Beat, CoverageSegment, ParsedStory, Scene

CSV_FILENAME = "to_be_ingested.txt"

CSV_COLUMNS: list[str] = [
    "entry_id",
    "story_short_name",
    "gender",
    "action",
    "clothing",
    "rating",
    "environment",
    "subject",
    "character_id",
    "shot_ids",
    "segment_ids",
    "beat_ids",
    "query",
    "doc_name",
]

_LIST_COLUMNS = ("shot_ids", "segment_ids", "beat_ids")

DEFAULT_QUERY_MODE = "normal"

_FEMALE_RE = re.compile(
    r"\b(she|her|hers|herself|woman|women|female|girl|lady|wife|mother|daughter|sister)\b",
    re.IGNORECASE,
)
_MALE_RE = re.compile(
    r"\b(he|him|his|himself|man|men|male|boy|gentleman|husband|father|son|brother)\b",
    re.IGNORECASE,
)
_LOCATION_ALIASES: dict[str, tuple[str, ...]] = {
    "house": ("home",),
    "home": ("house",),
}


class RagEntry(BaseModel):
    """One queued action+outfit document to author/ingest and search."""

    entry_id: str
    story_short_name: str
    gender: str
    action: str
    clothing: str
    rating: str
    environment: str = ""
    subject: str = ""
    character_id: str = ""
    shot_ids: list[str] = Field(default_factory=list)
    segment_ids: list[str] = Field(default_factory=list)
    beat_ids: list[str] = Field(default_factory=list)
    query: str = ""
    doc_name: str = ""


def entries_csv_path(docs_dir: str | Path | None = None) -> Path:
    """Path of the Stage 1 queue (``<docs_dir>/to_be_ingested.txt``)."""
    base = Path(docs_dir) if docs_dir else default_docs_dir()
    return base / CSV_FILENAME


def _split_list(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(";") if part.strip()]


def read_entries_csv(path: str | Path) -> list[RagEntry]:
    """Read the queue CSV; a missing file is an empty queue."""
    csv_path = Path(path)
    if not csv_path.exists():
        return []
    entries: list[RagEntry] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if not row or not any((value or "").strip() for value in row.values()):
                continue

            def text(column: str) -> str:
                value = row.get(column)
                return (value or "").strip()

            entries.append(
                RagEntry(
                    entry_id=text("entry_id"),
                    story_short_name=text("story_short_name"),
                    gender=text("gender"),
                    action=text("action"),
                    clothing=text("clothing"),
                    rating=text("rating"),
                    environment=text("environment"),
                    subject=text("subject"),
                    character_id=text("character_id"),
                    shot_ids=_split_list(row.get("shot_ids")),
                    segment_ids=_split_list(row.get("segment_ids")),
                    beat_ids=_split_list(row.get("beat_ids")),
                    query=text("query"),
                    doc_name=text("doc_name"),
                )
            )
    return entries


def write_entries_csv(path: str | Path, entries: list[RagEntry]) -> None:
    """Write the queue CSV with a stable header and column order."""
    csv_path = Path(path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for entry in entries:
            row = entry.model_dump(mode="json")
            for column in _LIST_COLUMNS:
                row[column] = ";".join(str(item) for item in row.get(column) or [])
            writer.writerow({column: row.get(column, "") for column in CSV_COLUMNS})


def entry_key(entry: RagEntry) -> tuple[str, str, str, str, str, str]:
    """Identity of a queued document (used to preserve ``doc_name`` on rerun)."""
    return (
        entry.character_id,
        entry.gender,
        " ".join(entry.action.split()).casefold(),
        " ".join(entry.clothing.split()).casefold(),
        " ".join(entry.environment.split()).casefold(),
        entry.rating,
    )


def merge_story_entries(
    existing: list[RagEntry],
    story_short_name: str,
    new_entries: list[RagEntry],
) -> list[RagEntry]:
    """Replace one story's rows, keep other stories, preserve ``doc_name``."""
    preserved = [e for e in existing if e.story_short_name != story_short_name]
    previous_docs = {
        entry_key(e): e.doc_name
        for e in existing
        if e.story_short_name == story_short_name and e.doc_name
    }
    updated: list[RagEntry] = []
    for entry in new_entries:
        doc_name = previous_docs.get(entry_key(entry), entry.doc_name)
        updated.append(entry.model_copy(update={"doc_name": doc_name}))
    return preserved + updated


def infer_gender(character, *, story_text: str = "", single_character: bool = False) -> str:
    """Infer the document's ``gender`` input from character/story text."""
    description = getattr(character, "description", "") or ""
    female_desc = bool(_FEMALE_RE.search(description))
    male_desc = bool(_MALE_RE.search(description))
    if female_desc != male_desc:
        return "female" if female_desc else "male"
    if single_character and story_text:
        female_hits = len(_FEMALE_RE.findall(story_text))
        male_hits = len(_MALE_RE.findall(story_text))
        if female_hits > male_hits:
            return "female"
        if male_hits > female_hits:
            return "male"
    return "person"


def _strip_character_prefix(text: str, name: str) -> str:
    if not name:
        return text
    pattern = re.compile(rf"^{re.escape(name)}(?:['\u2019]s)?\s+", re.IGNORECASE)
    return pattern.sub("", text, count=1)


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text else text


def derive_action_phrase(beat: Beat, character_name: str, location_name: str = "") -> str:
    """Turn a beat into an action verb phrase (with its environment folded in)."""
    text = (beat.description or "").strip()
    if text:
        text = _strip_character_prefix(text, character_name)
        text = text.rstrip(" .!?;:,")
        text = _lower_first(text)
    else:
        tags = [tag.strip().lower() for tag in beat.action_tags if tag and tag.strip()]
        text = " ".join(tags) if tags else beat.beat_type

    if location_name:
        location = location_name.strip().lower()
        if location:
            tokens = [tok for tok in re.findall(r"[a-z0-9]+", location) if len(tok) > 2]
            for alias in _LOCATION_ALIASES.get(location, ()):
                tokens.append(alias)
            text_tokens = set(re.findall(r"[a-z0-9]+", text.lower()))
            if tokens and not any(tok in text_tokens for tok in tokens):
                text = f"{text} in the {location}"
    return " ".join(text.split())


def derive_rag_entries(
    *,
    story_short_name: str,
    content_rating: str,
    parsed_story: ParsedStory,
    scenes: list[Scene],
    beats: list[Beat],
    coverage_segments: list[CoverageSegment],
    story_text: str = "",
) -> list[RagEntry]:
    """Derive deduplicated RAG entries from coverage segments/shot specs."""
    rating = content_rating.strip().lower()
    if rating not in {"sfw", "nsfw"}:
        rating = "sfw"

    characters = {c.character_id: c for c in parsed_story.characters}
    locations = {l.location_id: l for l in parsed_story.locations}
    beats_by_id = {b.beat_id: b for b in beats}
    single_character = len(parsed_story.characters) == 1

    aggregated: dict[tuple[str, ...], dict] = {}
    order: list[tuple[str, ...]] = []

    for segment in coverage_segments:
        location = locations.get(segment.location_id)
        location_name = location.name if location is not None else segment.location_id
        for shot in segment.shot_specs:
            for beat_id in shot.covered_beats:
                beat = beats_by_id.get(beat_id)
                if beat is None:
                    continue
                for character_id in beat.characters_present:
                    character = characters.get(character_id)
                    character_name = character.name if character is not None else character_id

                    wardrobes = [
                        w for w in beat.character_wardrobe if w.character_id == character_id
                    ]
                    clothing = "; ".join(
                        w.wardrobe_description.strip()
                        for w in wardrobes
                        if w.wardrobe_description and w.wardrobe_description.strip()
                    )
                    if not clothing:
                        clothing = "everyday clothing"

                    gender = (
                        infer_gender(
                            character,
                            story_text=story_text,
                            single_character=single_character,
                        )
                        if character is not None
                        else "person"
                    )
                    action = derive_action_phrase(beat, character_name, location_name)
                    query = " ".join(
                        f"{action} {clothing} {rating} {DEFAULT_QUERY_MODE}".split()
                    )
                    key = (
                        character_id,
                        gender,
                        action.casefold(),
                        clothing.casefold(),
                        location_name.casefold(),
                        rating,
                    )
                    if key not in aggregated:
                        aggregated[key] = {
                            "story_short_name": story_short_name,
                            "gender": gender,
                            "action": action,
                            "clothing": clothing,
                            "rating": rating,
                            "environment": location_name,
                            "subject": character_name,
                            "character_id": character_id,
                            "shot_ids": [],
                            "segment_ids": [],
                            "beat_ids": [],
                            "query": query,
                            "doc_name": "",
                        }
                        order.append(key)
                    item = aggregated[key]
                    for field_name, value in (
                        ("shot_ids", shot.shot_id),
                        ("segment_ids", segment.coverage_segment_id),
                        ("beat_ids", beat_id),
                    ):
                        if value and value not in item[field_name]:
                            item[field_name].append(value)

    entries: list[RagEntry] = []
    for index, key in enumerate(order, start=1):
        item = aggregated[key]
        entries.append(
            RagEntry(entry_id=f"{story_short_name}-rag-{index:02d}", **item)
        )
    return entries
