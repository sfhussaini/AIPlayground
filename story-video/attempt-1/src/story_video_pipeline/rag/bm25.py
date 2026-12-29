"""Minimal pure-Python BM25 (Okapi) index for the hybrid retrieval channel.

Kept dependency-free and deterministic: the index is a JSON file stored
next to the Chroma persistence directory, rebuilt at ingest, reloaded at
search time. Candidate filtering by ``rating``/``mode`` happens *before*
scoring, mirroring the metadata-filter-first rule from spec §7.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Standard Okapi BM25 parameters.
_K1 = 1.5
_B = 0.75


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


@dataclass
class BM25Entry:
    chunk_id: str
    rating: str
    mode: str
    chunk_type: str
    tokens: list[str]


class BM25Index:
    """In-memory BM25 over ingested chunks, with JSON persistence."""

    def __init__(self, entries: Iterable[BM25Entry] = ()):
        self.entries: list[BM25Entry] = list(entries)

    # -- persistence ---------------------------------------------------------

    @classmethod
    def load(cls, path: str | Path) -> "BM25Index":
        path = Path(path)
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            BM25Entry(
                chunk_id=e["chunk_id"],
                rating=e.get("rating", "all"),
                mode=e.get("mode", "all"),
                chunk_type=e.get("chunk_type", "mode_block"),
                tokens=e["tokens"],
            )
            for e in data.get("chunks", [])
        )

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "chunks": [
                {
                    "chunk_id": e.chunk_id,
                    "rating": e.rating,
                    "mode": e.mode,
                    "chunk_type": e.chunk_type,
                    "tokens": e.tokens,
                }
                for e in self.entries
            ],
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

    # -- search ---------------------------------------------------------------

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        rating: str | None = None,
        mode: str | None = None,
    ) -> list[tuple[str, float]]:
        """Return ``[(chunk_id, score)]`` best-first.

        ``rating``/``mode`` filters are applied *before* scoring: chunks
        that don't match are dropped from the candidate set entirely.
        """
        candidates = [
            e
            for e in self.entries
            if (rating is None or e.rating == rating)
            and (mode is None or e.mode == mode)
        ]
        if not candidates:
            return []

        query_tokens = tokenize(query)
        if not query_tokens:
            return []

        n = len(candidates)
        avgdl = sum(len(e.tokens) for e in candidates) / n
        df: dict[str, int] = {}
        for e in candidates:
            for token in set(e.tokens):
                df[token] = df.get(token, 0) + 1

        scored: list[tuple[str, float]] = []
        for e in candidates:
            tf: dict[str, int] = {}
            for token in e.tokens:
                tf[token] = tf.get(token, 0) + 1
            score = 0.0
            dl = len(e.tokens) or 1
            for token in query_tokens:
                if token not in tf:
                    continue
                idf = math.log(1 + (n - df[token] + 0.5) / (df[token] + 0.5))
                denom = tf[token] + _K1 * (1 - _B + _B * dl / avgdl)
                score += idf * tf[token] * (_K1 + 1) / denom
            if score > 0:
                scored.append((e.chunk_id, score))

        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:limit]