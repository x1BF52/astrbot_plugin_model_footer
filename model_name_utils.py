from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# Matches one or more trailing [...] / 【...】 remark blocks at the end of a
# model name, e.g. "model [0.5x] 【限时】".
_TRAILING_BRACKET_RE = re.compile(r"(?:\s*(?:\[[^\]]*\]|【[^】]*】))+\s*$")

# Placeholders that belong to the reasoning-effort part of the footer.
_EFFORT_MODEL_PLACEHOLDER = "{model}"
_EFFORT_RAW_PLACEHOLDER = "{raw_model}"
_EFFORT_PLACEHOLDER = "{reasoning_effort}"
_EFFORT_PART_PLACEHOLDER = "{reasoning_effort_part}"
_EFFORT_CONNECTOR_PLACEHOLDER = "{effort_connector}"

_PH = r"\{(?:reasoning_effort|reasoning_effort_part|effort_connector)\}"
# Matches wrapper groups that contain nothing but effort placeholders, so an
# empty effort does not leave behind things like "模型: x ()" or "模型: x []".
_EFFORT_WRAPPER_RE = re.compile(
    r"\s*(?:\(\s*(?:" + _PH + r"\s*)+\)"
    r"|\[\s*(?:" + _PH + r"\s*)+\]"
    r"|【\s*(?:" + _PH + r"\s*)+】)"
)
# Matches a dangling inline separator immediately before one or more effort
# placeholders, e.g. "模型: {model} - {effort_connector}{reasoning_effort}" ->
# "模型: {model}" when effort is empty.
_EFFORT_INLINE_SEP_RE = re.compile(
    r"\s*[-–—|/·•]+\s*(?:" + _PH + r"\s*)*" + _PH + r"(?=\s|$)"
)
_PLACEHOLDER_RE = re.compile(
    r"\{(?:model|raw_model|reasoning_effort|reasoning_effort_part|effort_connector)\}"
)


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


def _split_trailing_bracket_suffix(text: str) -> tuple[str, str]:
    """Split a model name into ``(body, trailing_bracket_suffix)``."""
    name = _clean_non_empty_str(text)
    if not name:
        return "", ""
    match = _TRAILING_BRACKET_RE.search(name)
    if not match:
        return name, ""
    suffix = match.group(0).strip()
    body = name[: match.start()].rstrip()
    return body, suffix


def extract_trailing_bracket_suffix(text: str) -> str:
    """Return trailing ``[...]`` / ``【...】`` remarks from a model name.

    Example: ``"model-name [0.5x] 【限时】"`` -> ``"[0.5x] 【限时】"``.
    """
    return _split_trailing_bracket_suffix(text)[1]


HYPHEN_MODES = ("keep", "remove", "space")

_HYPHEN_MODE_ALIASES = {
    "keep": "keep",
    "show": "keep",
    "on": "keep",
    "原样": "keep",
    "保留": "keep",
    "remove": "remove",
    "strip": "remove",
    "hide": "remove",
    "off": "remove",
    "去除": "remove",
    "删除": "remove",
    "space": "space",
    "blank": "space",
    "replace": "space",
    "空格": "space",
    "替换": "space",
}


def parse_hyphen_mode(value: Any) -> str | None:
    """Strictly parse a hyphen mode; return ``None`` for unknown values."""
    text = _clean_non_empty_str(value).lower()
    return _HYPHEN_MODE_ALIASES.get(text)


def normalize_hyphen_mode(value: Any) -> str:
    """Coerce a config/command value into one of ``HYPHEN_MODES``."""
    return parse_hyphen_mode(value) or "keep"


def apply_hyphen_mode(model: str, mode: str = "keep") -> str:
    """Apply the hyphen display mode to the model name body only.

    Trailing ``[...]`` / ``【...】`` remarks are split off first, so a hyphen
    inside a remark is never rewritten and ``preserve_configured_suffix`` can
    safely append an untouched remark later.
    """
    name = _clean_non_empty_str(model)
    normalized = normalize_hyphen_mode(mode)
    if not name or normalized == "keep":
        return name

    orig_body, suffix = _split_trailing_bracket_suffix(name)
    body = orig_body
    if normalized == "remove":
        body = body.replace("-", "")
    else:  # "space"
        body = re.sub(r"\s*-\s*", " ", body)
        body = re.sub(r"\s{2,}", " ", body)
    result = body.strip()
    if orig_body and not result:
        # Never wipe out a model name consisting solely of hyphens.
        result = orig_body
    if suffix:
        return f"{result} {suffix}" if result else suffix
    return result


def normalize_model_name(
    raw_model: str,
    *,
    strip_source_prefix: bool = True,
    strip_tag_suffix: bool = False,
    strip_bracket_suffix: bool = False,
    hyphen_mode: str = "keep",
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
        - ``"provider/model-name-flash"`` with ``hyphen_mode="remove"``
          -> ``"modelnameflash"``
        - ``"provider/model-name-flash"`` with ``hyphen_mode="space"``
          -> ``"model name flash"``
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

    body, suffix = _split_trailing_bracket_suffix(name)

    if strip_bracket_suffix and body:
        suffix = ""

    if strip_tag_suffix and body:
        # Only cut at a colon outside bracket remarks, otherwise a colon inside
        # "[note: x]" would truncate the remark itself.
        idx = _scan_top_level(body, ":")
        if idx > 0:
            base_name = body[:idx].strip()
            if base_name:
                body = base_name

    if suffix:
        name = f"{body} {suffix}" if body else suffix
    else:
        name = body

    return apply_hyphen_mode(name, hyphen_mode)


def render_footer(
    template: str,
    *,
    model: str,
    raw_model: str,
    reasoning_effort: str = "",
    blank_line_before_footer: bool = True,
    effort_connector: str = "·",
) -> str:
    """Render the footer line with guaranteed, configurable newline separation.

    ``reasoning_effort`` is already gated by the caller: pass an empty string
    when effort display is disabled.

    Effort placeholders:
      - ``{reasoning_effort}``: bare effort value (e.g. ``high``).
      - ``{effort_connector}``: the configured connector.
      - ``{reasoning_effort_part}``: connector + effort (e.g. ``·high``).

    If none of them appear in the template, ``{reasoning_effort_part}`` is
    appended automatically. An explicit template always wins over
    ``effort_connector``: writing ``模型: {model} - {reasoning_effort}``
    hardcodes the connector, so the config switch has no effect there.

    Leading newlines in the template are normalized so the
    ``blank_line_before_footer`` switch is always respected.
    """
    if not template:
        return ""

    resolved = template.replace("\\n", "\n").replace("\r\n", "\n")
    effort_text = (reasoning_effort or "").strip()
    connector = effort_connector if isinstance(effort_connector, str) else "·"
    effort_part = f"{connector}{effort_text}" if effort_text else ""

    has_explicit_effort = any(
        placeholder in resolved
        for placeholder in (
            _EFFORT_PLACEHOLDER,
            _EFFORT_PART_PLACEHOLDER,
            _EFFORT_CONNECTOR_PLACEHOLDER,
        )
    )

    if effort_text:
        values = {
            _EFFORT_MODEL_PLACEHOLDER: model,
            _EFFORT_RAW_PLACEHOLDER: raw_model,
            _EFFORT_PLACEHOLDER: effort_text,
            _EFFORT_CONNECTOR_PLACEHOLDER: connector,
            _EFFORT_PART_PLACEHOLDER: effort_part,
        }
        rendered = _PLACEHOLDER_RE.sub(lambda m: values[m.group(0)], resolved)
        if not has_explicit_effort:
            rendered = f"{rendered}{effort_part}"
    else:
        # Avoid leftovers such as "模型: x ()" or "模型: x -" when effort is hidden.
        cleaned = _EFFORT_WRAPPER_RE.sub("", resolved)
        cleaned = _EFFORT_INLINE_SEP_RE.sub("", cleaned)
        values = {
            _EFFORT_MODEL_PLACEHOLDER: model,
            _EFFORT_RAW_PLACEHOLDER: raw_model,
            _EFFORT_PLACEHOLDER: "",
            _EFFORT_CONNECTOR_PLACEHOLDER: "",
            _EFFORT_PART_PLACEHOLDER: "",
        }
        rendered = _PLACEHOLDER_RE.sub(lambda m: values[m.group(0)], cleaned)

    body = rendered.lstrip("\n").rstrip()
    if not body.strip():
        return ""

    prefix = "\n\n" if blank_line_before_footer else "\n"
    return f"{prefix}{body}"
