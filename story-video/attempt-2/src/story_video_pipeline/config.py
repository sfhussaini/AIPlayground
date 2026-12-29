"""Pipeline configuration defaults."""

from __future__ import annotations

import os
from pathlib import Path

# Magnitude (an OpenAI-compatible inference server) is the default LLM
# provider. Locus reaches it through its generic `openai-compatible` provider;
# see `story_video_pipeline.llm.build_model`.
#
# Endpoint: http://<host>:10100/inference/v1
#   - remote hosts (e.g. the LAN machine below) need their network.apiKey
#   - the local service at http://192.168.0.109/inference/v1 needs no key
MAGNITUDE_MODEL = (
    "hf:Qwara/Qwen4-35B-A3B-Unsloth-abliterated-GGUF/"
    "Qwen4-35B-A3B-UD-IQ1_S-abliterated-00001-of-00002.gguf"
)
#MAGNITUDE_MODEL = (
#    "hf:mradermacher/Huihui-Qwen3.5-4B-abliterated-i1-GGUF/"
#    "Huihui-Qwen3.5-4B-abliterated.i1-IQ4_NL.gguf"
#)

MAGNITUDE_BASE_URL = "http://192.168.0.109:10100/inference/v1"

DEFAULT_MODEL = os.getenv("STORY_VIDEO_MODEL", MAGNITUDE_MODEL)
DEFAULT_CONTENT_RATING = "nsfw"

# Magnitude hosts cold-load a 35B model and generate long JSON/Markdown in a
# single response; Locus's defaults (120 s per request, 4096 output tokens)
# are too small for that. Override per call where supported.
DEFAULT_REQUEST_TIMEOUT = 1800.0
DEFAULT_MAX_TOKENS = 16384

# Magnitude models reason at "high" effort by default, spending thousands of
# output tokens on hidden reasoning before the answer starts. One-shot
# document authoring should write the document directly, so it defaults to
# "none". Override with --reasoning-effort or MAGNITUDE_REASONING_EFFORT
# (e.g. "low", "high", or "server" to keep the server's default).
DEFAULT_REASONING_EFFORT = os.getenv("MAGNITUDE_REASONING_EFFORT", "none")


def default_base_dir() -> Path:
    """Default directory containing story folders.

    ``STORY_VIDEO_STORIES_DIR`` overrides; otherwise ``./data/stories``
    (relative to the current working directory, normally the project root).
    """
    override = os.getenv("STORY_VIDEO_STORIES_DIR")
    if override:
        return Path(override)
    return Path.cwd() / "data" / "stories"
