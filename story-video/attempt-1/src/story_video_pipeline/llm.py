"""Shared Locus model resolution for every LLM call in the package.

The default LLM provider is Magnitude, an OpenAI-compatible inference server
(``http://<host>:10100/inference/v1``). Locus has no dedicated ``magnitude``
provider, so requests go through its generic ``openai-compatible`` provider
with an explicit ``base_url`` / ``api_key``::

    get_model("openai-compatible:hf:Qwara/...gguf", base_url=..., api_key=...)

Magnitude model ids look like ``hf:<owner>/<repo>/<file>.gguf``. Their first
``:``-segment (``hf``) is not a Locus provider, so :func:`resolve_model`
adds the ``openai-compatible:`` prefix automatically.

Endpoint resolution (first match wins)
--------------------------------------
``base_url``
    explicit argument (CLI ``--base-url``)
    ``MAGNITUDE_BASE_URL`` environment variable
    :data:`story_video_pipeline.config.MAGNITUDE_BASE_URL` (the LAN host)

``api_key``
    explicit argument (CLI ``--api-key``)
    ``MAGNITUDE_API_KEY`` environment variable
    the ``options.apiKey`` of the provider in OpenCode's config
    (``~/.config/opencode/opencode.json``) whose ``options.baseURL`` matches
    the endpoint (``None`` for loopback endpoints, which never check the key)

A model string whose prefix is another known Locus provider (``lmstudio:``,
``openai:``, ...) is passed through untouched unless ``base_url`` is given.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from story_video_pipeline.config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_REQUEST_TIMEOUT,
    MAGNITUDE_BASE_URL,
)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True)
class ResolvedModel:
    """A Locus model string plus the endpoint/credentials to use."""

    model: str
    base_url: str | None = None
    api_key: str | None = None


def _is_loopback(base_url: str) -> bool:
    return (urlsplit(base_url).hostname or "").lower() in LOOPBACK_HOSTS


def opencode_config_path() -> Path:
    """OpenCode's config file, where the Magnitude host keys are stored."""
    return Path.home() / ".config" / "opencode" / "opencode.json"


def _opencode_api_key(base_url: str) -> str | None:
    """Find the API key OpenCode stores for the provider at ``base_url``."""
    try:
        config = json.loads(opencode_config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    providers = config.get("provider") if isinstance(config, dict) else None
    if not isinstance(providers, dict):
        return None
    target = base_url.rstrip("/").lower()
    for entry in providers.values():
        if not isinstance(entry, dict):
            continue
        options = entry.get("options")
        if not isinstance(options, dict):
            continue
        url = options.get("baseURL") or options.get("baseUrl") or ""
        key = options.get("apiKey")
        if str(url).rstrip("/").lower() == target and isinstance(key, str) and key:
            return key
    return None


def resolve_model(
    model: str,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
) -> ResolvedModel:
    """Resolve ``model`` into (Locus model string, base_url, api_key)."""
    from locus.models.registry import list_providers

    providers = set(list_providers())
    prefix = model.split(":", 1)[0] if ":" in model else None

    # Another Locus provider (lmstudio:, openai:, ...) is used as-is unless
    # the caller explicitly overrides its endpoint.
    if prefix in providers and prefix != "openai-compatible" and base_url is None:
        return ResolvedModel(model=model, api_key=api_key)

    endpoint = base_url or os.getenv("MAGNITUDE_BASE_URL") or MAGNITUDE_BASE_URL
    model_string = model if prefix in providers else f"openai-compatible:{model}"
    key = api_key or os.getenv("MAGNITUDE_API_KEY")
    if not key and not _is_loopback(endpoint):
        key = _opencode_api_key(endpoint)
    return ResolvedModel(model=model_string, base_url=endpoint, api_key=key)


def build_model(
    model: str,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    max_retries: int = 0,
    reasoning_effort: str | None = None,
) -> Any:
    """Return a Locus model instance pointed at Magnitude (or a given endpoint).

    Resolving the model instance here lets one HTTP client be configured for
    a long generation: one attempt, no SDK retries (a timeout should fail
    fast and visibly, not stack), and generous timeout/output-token limits.

    ``reasoning_effort`` is sent as Magnitude's ``reasoning_effort`` request
    field (Magnitude defaults to ``"high"``, which can consume the whole
    output budget on hidden reasoning). Pass ``"none"`` to make the model
    write its answer directly, or ``"server"`` / ``"default"`` to omit the
    field and keep the server default. Only applied on the generic
    ``openai-compatible`` route (where Magnitude lives), so other Locus
    providers are not sent an option they may reject.
    """
    try:
        from locus.models.registry import get_model
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("locus-sdk is required: pip install locus-sdk") from exc

    resolved = resolve_model(model, base_url=base_url, api_key=api_key)
    kwargs: dict[str, Any] = {
        "request_timeout": request_timeout,
        "max_retries": max_retries,
        "max_tokens": max_tokens,
    }
    if resolved.base_url:
        kwargs["base_url"] = resolved.base_url
    if resolved.api_key:
        kwargs["api_key"] = resolved.api_key

    effort = (reasoning_effort or "").strip().lower()
    if effort and effort not in ("server", "default") and resolved.model.startswith("openai-compatible:"):
        kwargs["extra_body"] = {"reasoning_effort": effort}
    return get_model(resolved.model, **kwargs)


def run_agent(agent: Any, prompt: str) -> Any:
    """Run a Locus agent synchronously, with an actionable failure message."""
    try:
        return agent.run_sync(prompt)
    except Exception as exc:
        raise RuntimeError(
            f"LLM call failed: {exc}. Check that the Magnitude server is reachable "
            "and that MAGNITUDE_BASE_URL / MAGNITUDE_API_KEY (or --base-url / "
            "--api-key) point at it. For a local Magnitude service use "
            "http://192.168.0.109/inference/v1 (no API key needed)."
        ) from exc
