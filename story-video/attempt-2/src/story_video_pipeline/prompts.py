"""Prompt loading helpers."""

from __future__ import annotations

import os
from pathlib import Path

PROMPTS_DIR_NAME = "prompts"


def repo_root() -> Path:
    """Return the project root (two levels above this module in src layout)."""
    return Path(__file__).resolve().parents[2]


def prompts_dir() -> Path:
    """Return the directory holding the prompt markdown files.

    Defaults to ``<project root>/prompts``; override with
    ``STORY_VIDEO_PROMPTS_DIR``.
    """
    override = os.getenv("STORY_VIDEO_PROMPTS_DIR")
    if override:
        return Path(override)
    return repo_root() / PROMPTS_DIR_NAME


def load_prompt(name: str) -> str:
    """Load a RISCOREG prompt markdown file by name (e.g. 'parse-story')."""
    path = prompts_dir() / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"Prompt not found: {path}")
    return path.read_text(encoding="utf-8")


def build_parse_story_input(*, story_short_name: str, content_rating: str, story_text: str) -> str:
    """Build the runtime input block appended to the parse-story prompt."""
    return (
        "## Runtime Input\n\n"
        f"- story_short_name: {story_short_name}\n"
        f"- content_rating: {content_rating}\n\n"
        "### story.txt\n\n"
        "```text\n"
        f"{story_text.rstrip()}\n"
        "```\n\n"
        "Produce the ParsedStory JSON output now. Return only the JSON object."
    )


def build_scenes_input(
    *,
    story_short_name: str,
    content_rating: str,
    story_text: str,
    parsed_story_json: str,
) -> str:
    """Build the runtime input block appended to the scenes prompt."""
    return (
        "## Runtime Input\n\n"
        f"- story_short_name: {story_short_name}\n"
        f"- content_rating: {content_rating}\n\n"
        "### parsed_story (parsed-story.json)\n\n"
        "```json\n"
        f"{parsed_story_json.rstrip()}\n"
        "```\n\n"
        "### story.txt\n\n"
        "```text\n"
        f"{story_text.rstrip()}\n"
        "```\n\n"
        "Produce the scenes JSON array output now. Return only the JSON object with a top-level `scenes` array."
    )


def build_scene_beats_input(
    *,
    story_short_name: str,
    content_rating: str,
    story_text: str,
    parsed_story_json: str,
    scenes_json: str,
    delivery_mode: str | None = None,
) -> str:
    """Build the runtime input block appended to the scene-beats prompt.

    ``delivery_mode`` (the ``--mode`` override) is passed through when set so
    beat wardrobe/description planning can be biased toward the chosen
    delivery-mode tier (e.g. lingerie-first for ``erotic``, nudity-first for
    ``explicit``); it is omitted from the block when empty.
    """
    mode_line = (
        f"- delivery_mode: {delivery_mode}\n" if delivery_mode else ""
    )
    return (
        "## Runtime Input\n\n"
        f"- story_short_name: {story_short_name}\n"
        f"- content_rating: {content_rating}\n"
        f"{mode_line}\n"
        "### parsed_story (parsed-story.json)\n\n"
        "```json\n"
        f"{parsed_story_json.rstrip()}\n"
        "```\n\n"
        "### scenes (scenes.json)\n\n"
        "```json\n"
        f"{scenes_json.rstrip()}\n"
        "```\n\n"
        "### story.txt\n\n"
        "```text\n"
        f"{story_text.rstrip()}\n"
        "```\n\n"
        "Produce the scene-beats JSON output now. Return only the JSON object with a top-level `beats` array."
    )


def build_h3_prompts_input(
    *,
    story_short_name: str,
    content_rating: str,
    render_unit_json: str,
    shot_spec_json: str,
    scene_json: str,
    covered_beats_json: str,
    characters_json: str,
    locations_json: str,
    continuity_json: str,
    unit_rating: str,
    delivery_mode: str,
    allowed_modes: list[str],
    rag_grounding_json: str,
    parent_documents: list[dict[str, str]],
) -> str:
    """Build the runtime input block appended to the h3-prompts prompt.

    ``parent_documents`` carries the small-to-big expanded RAG documents
    (``doc_name``, ``source_path``, ``text``) for this render unit's hybrid
    search hits so the prompt writer sees outfit layers + the mode block.
    """
    if parent_documents:
        blocks = []
        for doc in parent_documents:
            blocks.append(
                f"#### {doc.get('doc_name', '')} ({doc.get('source_path', '')})\n\n"
                "```markdown\n"
                f"{doc.get('text', '').rstrip()}\n"
                "```"
            )
        parent_text = "\n\n".join(blocks)
    else:
        parent_text = "(no parent documents retrieved)"
    return (
        "## Runtime Input\n\n"
        f"- story_short_name: {story_short_name}\n"
        f"- content_rating: {content_rating}\n"
        f"- unit_rating: {unit_rating}\n"
        f"- delivery_mode: {delivery_mode}\n"
        f"- allowed_delivery_modes: {', '.join(allowed_modes)}\n\n"
        "### render_unit (render-plan.json entry)\n\n"
        "```json\n"
        f"{render_unit_json.rstrip()}\n"
        "```\n\n"
        "### shot_spec (coverage-segments.json)\n\n"
        "```json\n"
        f"{shot_spec_json.rstrip()}\n"
        "```\n\n"
        "### scene (scenes.json)\n\n"
        "```json\n"
        f"{scene_json.rstrip()}\n"
        "```\n\n"
        "### covered_beats (scene-beats.json)\n\n"
        "```json\n"
        f"{covered_beats_json.rstrip()}\n"
        "```\n\n"
        "### characters (parse-story.json)\n\n"
        "```json\n"
        f"{characters_json.rstrip()}\n"
        "```\n\n"
        "### locations (parse-story.json)\n\n"
        "```json\n"
        f"{locations_json.rstrip()}\n"
        "```\n\n"
        "### continuity (parse-story.json)\n\n"
        "```json\n"
        f"{continuity_json.rstrip()}\n"
        "```\n\n"
        "### rag_grounding (hybrid search results for this unit)\n\n"
        "```json\n"
        f"{rag_grounding_json.rstrip()}\n"
        "```\n\n"
        "### rag_parent_documents (small-to-big expansion)\n\n"
        f"{parent_text}\n\n"
        "Produce the H3PromptDraft JSON for this render unit now. Return only the JSON object."
    )
