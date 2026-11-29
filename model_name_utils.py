from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _clean_non_empty_str(value: Any) -> str:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return ""


def extract_model_from_raw_completion(raw_completion: Any) -> str:
    """Extract the model name from an LLM provider's raw completion payload.

    Supports OpenAI ChatCompletion / Responses API, Anthropic Message,
    Google GenAI GenerateContentResponse, and dict-like payloads.
    """
    if raw_completion is None:
        return ""

    if isinstance(raw_completion, Mapping):
        for key in ("model", "model_version", "model_name"):
            val = _clean_non_empty_str(raw_completion.get(key))
            if val:
                return val
        return ""

    for attr in ("model", "model_version", "model_name"):
        val = _clean_non_empty_str(getattr(raw_completion, attr, None))
        if val:
            return val

    return ""


def normalize_model_name(
    raw_model: str,
    *,
    strip_source_prefix: bool = True,
    strip_tag_suffix: bool = False,
) -> str:
    """Normalize a raw model identifier for display.

    Examples:
        - ``"mp/ai-studio/gemini-4-hydrogen"`` with ``strip_source_prefix=True``
          -> ``"gemini-4-hydrogen"``
        - ``"openai/gpt-4o"`` with ``strip_source_prefix=True``
          -> ``"gpt-4o"``
        - ``"ollama/qwen2.5:14b"`` with ``strip_source_prefix=True, strip_tag_suffix=False``
          -> ``"qwen2.5:14b"``
        - ``"ollama/qwen2.5:14b"`` with ``strip_source_prefix=True, strip_tag_suffix=True``
          -> ``"qwen2.5"``
    """
    name = _clean_non_empty_str(raw_model)
    if not name:
        return ""

    if strip_source_prefix:
        # Normalize Windows-style backslashes just in case and split on '/'
        normalized_path = name.replace("\\", "/")
        parts = [part.strip() for part in normalized_path.split("/") if part.strip()]
        if not parts:
            return ""
        name = parts[-1]

    if strip_tag_suffix and ":" in name:
        base_name = name.split(":", 1)[0].strip()
        if base_name:
            name = base_name

    return name


def render_footer(template: str, *, model: str, raw_model: str) -> str:
    """Render the footer template safely without crashing on custom braces."""
    if not template:
        return ""

    resolved = template.replace("\\n", "\n")
    return resolved.replace("{model}", model).replace("{raw_model}", raw_model)
