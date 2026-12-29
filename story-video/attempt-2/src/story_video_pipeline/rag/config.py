"""RAG subsystem configuration and controlled vocabularies.

Implements the mandatory mode taxonomy (§4), the zone vocabulary gate (§9),
and storage/embedding defaults for the ChromaDB-backed RAG store.
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Mode taxonomy (spec §4 — mandatory 10 SFW + 10 NSFW)
# ---------------------------------------------------------------------------

# (tag, heading display name). H4 headings look like ``#### Teasing Movements``.
SFW_MODES: list[tuple[str, str]] = [
    ("normal", "Normal"),
    #("commanding", "Commanding"),
    #("confident", "Confident"),
    #("graceful", "Graceful"),
    ("playful", "Playful"),
    #("shy", "Shy"),
    #("tender", "Tender"),
    #("athletic", "Athletic"),
    #("formal", "Formal"),
    #("weary", "Weary"),
]

NSFW_MODES: list[tuple[str, str]] = [
    #("normal", "Normal"),
    ("seducing", "Seducing"),
    #("teasing", "Teasing"),
    #("dominant", "Dominant"),
    #("submissive", "Submissive"),
    #("sensual", "Sensual"),
    #("passionate", "Passionate"),
    #("vulnerable", "Vulnerable"),
    #("performative", "Performative"),
    #("reluctant", "Reluctant"),
    ("erotic", "Erotic"),
    ("explicit", "Explicit"),        
]

SFW_MODE_TAGS = {tag for tag, _ in SFW_MODES}
NSFW_MODE_TAGS = {tag for tag, _ in NSFW_MODES}

# tag -> display name, per rating branch (``normal`` exists in both tiers).
SFW_MODE_DISPLAY = dict(SFW_MODES)
NSFW_MODE_DISPLAY = dict(NSFW_MODES)

RATING_SFW = "sfw"
RATING_NSFW = "nsfw"
RATINGS = (RATING_SFW, RATING_NSFW)

# ---------------------------------------------------------------------------
# Zone vocabulary (spec §9 — normalized for exact-match retrieval)
# ---------------------------------------------------------------------------

ZONE_VOCABULARY: frozenset[str] = frozenset(
    {
        "head",
        "forehead",
        "eyes",
        "nose",
        "mouth",
        "jaw",
        "neck",
        "nape",
        "shoulders",
        "upper_arm_L",
        "upper_arm_R",
        "elbow_L",
        "elbow_R",
        "forearm_L",
        "forearm_R",
        "hand_L",
        "hand_R",
        "fingers_L",
        "fingers_R",
        "chest",
        "bust",
        "cleavage",
        "midriff",
        "navel",
        "waist",
        "back",
        "upper_back",
        "lower_back",
        "spine",
        "hips",
        "belly",
        "thighs",
        "upper_thigh_L",
        "upper_thigh_R",
        "knee_L",
        "knee_R",
        "calves",
        "ankles",
        "feet",
        "torso",
        "vagina",
        "anus",
        "penis",
        "breasts",
        "urine"
    }
)

# ---------------------------------------------------------------------------
# Storage / retrieval defaults
# ---------------------------------------------------------------------------

COLLECTION_NAME = "action_outfit_rag"
BM25_INDEX_FILENAME = "bm25_index.json"

# Reciprocal-rank-fusion constant (standard RRF value).
RRF_K = 60

# Candidate pool multiplier: retrieve k * factor per channel before fusion.
CANDIDATE_POOL_FACTOR = 4


def default_chroma_dir() -> Path:
    """Shared RAG store dir (Chroma + BM25) used by every step (RAG_CHROMA_DIR).

    The RAG store is intentionally shared across stories and lives at
    ``./data/chroma_rag`` by default; it is the one RAG artifact that does
    NOT live inside a story folder.
    """
    return Path(os.getenv("RAG_CHROMA_DIR", str(Path.cwd() / "data" / "chroma_rag")))


def default_docs_dir() -> Path:
    """Default RAG docs dir used by the standalone ``rag`` CLI (RAG_DOCS_DIR).

    Story pipeline steps use :func:`story_rag_docs_dir` instead so each
    story's ingestion queue and authored documents live inside its folder.
    """
    return Path(os.getenv("RAG_DOCS_DIR", str(Path.cwd() / "data" / "rag_docs")))


def story_rag_docs_dir(story_dir: str | Path) -> Path:
    """Per-story RAG directory: ``<story_dir>/rag_docs``.

    Holds ``to_be_ingested.txt`` (Stage 1 CSV queue) and the authored
    action+outfit Markdown documents for that story.
    """
    return Path(story_dir) / "rag_docs"