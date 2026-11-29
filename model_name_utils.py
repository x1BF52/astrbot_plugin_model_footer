from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# Matches one or more trailing [...] / 【...】 remark blocks at the end of a
# model name, e.g. "model [0.5x] 【限时】".
_TRAILING_BRACKET_RE = re.compile(r"(?:\s*(?:\[[^\]]*\]|【[^】]*】))+\s*$")


def _clean_non_empty_str(value: Any) -> str:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return ""


def _normalize_effort_value(value: Any) -> str:
    """Normalize a reasoning effort / thinking level value to lowercase text."""
    text = _clean_non_empty_str(value)
    if not text:
        return ""
    lowered = text.lower()
    if lowered in {"auto", "default"}:
        return ""
    return lowered


def _get_field(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    try:
        if isinstance(obj, Mapping):
            return obj.get(key)
        return getattr(obj, key, None)
    except Exception:
        # Some provider SDK objects implement __getattr__ with side effects.
        return None


def extract_model_from_raw_completion(raw_completion: Any) -> str:
    """Extract the model name from an LLM provider's raw completion payload.

    Supports OpenAI ChatCompletion / Responses API, Anthropic Message,
    Google GenAI GenerateContentResponse, and dict-like payloads.
    """
    if raw_completion is None:
        return ""

    for key in ("model", "model_version", "model_name"):
        val = _clean_non_empty_str(_get_field(raw_completion, key))
        if val:
            return val

    return ""


def extract_reasoning_effort_from_raw_completion(raw_completion: Any) -> str:
    """Extract reasoning effort from a raw completion payload when available.

    OpenAI Responses API responses include ``reasoning.effort``. Most other
    endpoints (such as standard Chat Completions) do not echo the effective
    reasoning effort in their response payload.
    """
    if raw_completion is None:
        return ""

    reasoning = _get_field(raw_completion, "reasoning")
    if reasoning is not None:
        effort = _normalize_effort_value(_get_field(reasoning, "effort"))
        if effort:
            return effort

    for key in ("reasoning_effort", "thinking_level"):
        effort = _normalize_effort_value(_get_field(raw_completion, key))
        if effort:
            return effort

    return ""


def _extract_effort_from_mapping(data: Any) -> str:
    if not isinstance(data, Mapping):
        return ""

    for key in ("reasoning_effort", "thinking_level"):
        effort = _normalize_effort_value(data.get(key))
        if effort:
            return effort

    reasoning = data.get("reasoning")
    if isinstance(reasoning, Mapping):
        effort = _normalize_effort_value(reasoning.get("effort"))
        if effort:
            return effort

    for key in ("thinking", "gm_thinking_config", "anth_thinking_config"):
        thinking = data.get(key)
        if not isinstance(thinking, Mapping):
            continue
        # Check each field separately: ``level`` may be AUTO while ``effort``
        # still carries a real value (e.g. Anthropic thinking config).
        for field in ("level", "effort"):
            effort = _normalize_effort_value(thinking.get(field))
            if effort:
                return effort

    return ""


def extract_reasoning_effort_from_provider_config(provider_config: Any) -> str:
    """Extract configured reasoning effort from an AstrBot provider config dict.

    Checks ``custom_extra_body``, ``model_config``, and top-level provider
    config keys (including OpenAI ``reasoning_effort`` / ``reasoning.effort``,
    Gemini ``gm_thinking_config.level`` and Anthropic
    ``anth_thinking_config.effort``).
    """
    if not isinstance(provider_config, Mapping):
        return ""

    for subkey in ("custom_extra_body", "model_config"):
        effort = _extract_effort_from_mapping(provider_config.get(subkey))
        if effort:
            return effort

    return _extract_effort_from_mapping(provider_config)


def _scan_top_level(text: str, separator: str) -> int:
    """Return the index of the last ``separator`` outside [...] / 【...】 blocks."""
    depth = 0
    last = -1
    for i, ch in enumerate(text):
        if ch in "[【":
            depth += 1
        elif ch in "]】":
            if depth > 0:
                depth -= 1
        elif ch == separator and depth == 0:
            last = i
    return last


def _split_top_level_slashes(text: str) -> list[str]:
    """Split on '/' outside [...] or 【...】 blocks so slashes inside remarks stay intact."""
    parts: list[str] = []
    buf: list[str] = []
    bracket_depth = 0

    for ch in text:
        if ch in "[【":
            bracket_depth += 1
            buf.append(ch)
        elif ch in "]】":
            if bracket_depth > 0:
                bracket_depth -= 1
            buf.append(ch)
        elif ch == "/" and bracket_depth == 0:
            segment = "".join(buf).strip()
            if segment:
                parts.append(segment)
            buf = []
        else:
            buf.append(ch)

    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def extract_trailing_bracket_suffix(text: str) -> str:
    """Return trailing ``[...]`` / ``【...】`` remarks from a model name.

    Example: ``"model-name [0.5x] 【限时】"`` -> ``"[0.5x] 【限时】"``.
    """
    name = _clean_non_empty_str(text)
    if not name:
        return ""
    match = _TRAILING_BRACKET_RE.search(name)
    if not match:
        return ""
    return match.group(0).strip()


def normalize_model_name(
    raw_model: str,
    *,
    strip_source_prefix: bool = True,
    strip_tag_suffix: bool = False,
    strip_bracket_suffix: bool = False,
) -> str:
    """Normalize a raw model identifier for display.

    Examples:
        - ``"provider/vendor/model-name"`` with ``strip_source_prefix=True``
          -> ``"model-name"``
        - ``"openai/gpt-4o"`` with ``strip_source_prefix=True``
          -> ``"gpt-4o"``
        - ``"ollama/qwen2.5:14b"`` with ``strip_source_prefix=True, strip_tag_suffix=False``
          -> ``"qwen2.5:14b"``
        - ``"ollama/qwen2.5:14b"`` with ``strip_source_prefix=True, strip_tag_suffix=True``
          -> ``"qwen2.5"``
        - ``"provider/model-name [0.5x]"`` with ``strip_bracket_suffix=True``
          -> ``"model-name"``
    """
    name = _clean_non_empty_str(raw_model)
    if not name:
        return ""

    if strip_source_prefix:
        normalized_path = name.replace("\\", "/")
        parts = _split_top_level_slashes(normalized_path)
        if not parts:
            return ""
        name = parts[-1]

    if strip_bracket_suffix:
        cleaned = _TRAILING_BRACKET_RE.sub("", name).strip()
        if cleaned:
            name = cleaned

    if strip_tag_suffix:
        # Only cut at a colon outside bracket remarks, otherwise a colon inside
        # "[note: x]" would truncate the remark itself.
        idx = _scan_top_level(name, ":")
        if idx > 0:
            base_name = name[:idx].strip()
            if base_name:
                name = base_name

    return name


def render_footer(
    template: str,
    *,
    model: str,
    raw_model: str,
    reasoning_effort: str = "",
    blank_line_before_footer: bool = True,
) -> str:
    """Render the footer line with guaranteed, configurable newline separation.

    ``reasoning_effort`` is already gated by the caller: pass an empty string
    when effort display is disabled. When the template does not contain
    ``{reasoning_effort}`` and a non-empty effort is given, ``·{effort}`` is
    appended automatically.

    Leading newlines in the template are normalized so the
    ``blank_line_before_footer`` switch is always respected.
    """
    if not template:
        return ""

    resolved = template.replace("\\n", "\n")
    effort_text = reasoning_effort.strip()
    has_effort_placeholder = "{reasoning_effort}" in resolved

    rendered = (
        resolved.replace("{model}", model)
        .replace("{raw_model}", raw_model)
        .replace("{reasoning_effort}", effort_text)
    )

    if effort_text and not has_effort_placeholder:
        rendered = f"{rendered}·{effort_text}"

    body = rendered.lstrip("\n")
    if not body.strip():
        return ""

    prefix = "\n\n" if blank_line_before_footer else "\n"
    return f"{prefix}{body}"
