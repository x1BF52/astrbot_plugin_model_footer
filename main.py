from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import Plain
from astrbot.api.provider import LLMResponse, ProviderRequest
from astrbot.api.star import Context, Star, register

from .model_name_utils import (
    HYPHEN_MODES,
    extract_model_from_raw_completion,
    extract_reasoning_effort_from_provider_config,
    extract_reasoning_effort_from_raw_completion,
    extract_trailing_bracket_suffix,
    normalize_hyphen_mode,
    normalize_model_name,
    parse_hyphen_mode,
    render_footer,
)

PLUGIN_NAME = "astrbot_plugin_model_footer"

_EXTRA_RESPONSE_MODEL = "_model_footer_response_model"
_EXTRA_REQUEST_MODEL = "_model_footer_request_model"
_EXTRA_RESPONSE_EFFORT = "_model_footer_response_effort"
_EXTRA_LLM_REQUESTED = "_model_footer_llm_requested"
_EXTRA_LLM_RESPONDED = "_model_footer_llm_responded"
_RESULT_APPENDED_ATTR = "_model_footer_appended"

_STREAMING_CONTENT_TYPES = {"STREAMING_RESULT", "STREAMING_FINISH"}
_ON_VALUES = {"on", "true", "1"}
_OFF_VALUES = {"off", "false", "0"}


@register(
    PLUGIN_NAME,
    "0x1BF52",
    "在 LLM 回复结束时自动换行附加模型名称，支持来源前缀、连字符、倍率备注与推理强度连接符的自定义显示。",
    "v1.5.1",
    "https://github.com/x1BF52/astrbot_plugin_model_footer",
)
class ModelFooterPlugin(Star):
    """Append the active LLM model name (and optional reasoning effort) to LLM replies."""

    def __init__(
        self,
        context: Context,
        config: AstrBotConfig | dict[str, Any] | None = None,
    ) -> None:
        super().__init__(context)
        self.context = context
        self.config: AstrBotConfig | dict[str, Any] = (
            config if config is not None else {}
        )

    def _cfg_bool(self, key: str, default: bool) -> bool:
        val = self.config.get(key, default)
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in _ON_VALUES
        return bool(val)

    def _cfg_str(self, key: str, default: str) -> str:
        val = self.config.get(key, default)
        if val is None:
            return default
        return str(val)

    def _should_show_bracket_suffix(self) -> bool:
        """Resolve whether trailing [...] / 【...】 remarks should be shown.

        Prefers ``show_bracket_suffix`` (default True). Falls back to the legacy
        ``strip_bracket_suffix`` key if present in older config files.
        """
        if "show_bracket_suffix" in self.config:
            return self._cfg_bool("show_bracket_suffix", True)
        if "strip_bracket_suffix" in self.config:
            return not self._cfg_bool("strip_bracket_suffix", False)
        return True

    def _save_config_if_supported(self) -> None:
        save_fn = getattr(self.config, "save_config", None)
        if callable(save_fn):
            try:
                save_fn()
            except Exception as exc:
                logger.warning(f"[{PLUGIN_NAME}] failed to save config: {exc}")
        else:
            logger.debug(
                f"[{PLUGIN_NAME}] config has no save_config(); change is in-memory only"
            )

    def _get_using_provider(self, event: AstrMessageEvent) -> Any:
        umo = getattr(event, "unified_msg_origin", None)
        try:
            return self.context.get_using_provider(umo=umo)
        except Exception as exc:
            logger.debug(f"[{PLUGIN_NAME}] get_using_provider failed: {exc}")
            return None

    @staticmethod
    def _get_provider_model_name(provider: Any) -> str:
        if provider is None:
            return ""

        get_model = getattr(provider, "get_model", None)
        if callable(get_model):
            try:
                model = get_model()
                if isinstance(model, str) and model.strip():
                    return model.strip()
            except Exception as exc:
                logger.debug(f"[{PLUGIN_NAME}] provider.get_model failed: {exc}")

        meta_fn = getattr(provider, "meta", None)
        if callable(meta_fn):
            try:
                meta = meta_fn()
                model = getattr(meta, "model", None)
                if isinstance(model, str) and model.strip():
                    return model.strip()
            except Exception as exc:
                logger.debug(f"[{PLUGIN_NAME}] provider.meta failed: {exc}")

        return ""

    @staticmethod
    def _get_provider_id(provider: Any) -> str:
        if provider is None:
            return ""

        meta_fn = getattr(provider, "meta", None)
        if callable(meta_fn):
            try:
                meta = meta_fn()
                pid = getattr(meta, "id", None)
                if isinstance(pid, str) and pid.strip():
                    return pid.strip()
            except Exception as exc:
                logger.debug(f"[{PLUGIN_NAME}] provider.meta failed: {exc}")

        provider_config = getattr(provider, "provider_config", None)
        if isinstance(provider_config, Mapping):
            pid = provider_config.get("id")
            if isinstance(pid, str) and pid.strip():
                return pid.strip()

        return ""

    @classmethod
    def _get_provider_bracket_suffix(cls, provider: Any) -> str:
        configured_model = cls._get_provider_model_name(provider)
        suffix = extract_trailing_bracket_suffix(configured_model)
        if suffix:
            return suffix
        return extract_trailing_bracket_suffix(cls._get_provider_id(provider))

    @staticmethod
    def _get_provider_reasoning_effort(provider: Any) -> str:
        if provider is None:
            return ""
        provider_config = getattr(provider, "provider_config", None)
        return extract_reasoning_effort_from_provider_config(provider_config)

    def _resolve_raw_model_name(
        self, event: AstrMessageEvent, provider: Any
    ) -> str:
        source = self._cfg_str("model_source", "auto").strip().lower()
        response_model = str(event.get_extra(_EXTRA_RESPONSE_MODEL) or "").strip()
        request_model = str(event.get_extra(_EXTRA_REQUEST_MODEL) or "").strip()

        if source == "response":
            return response_model

        if source == "provider":
            return (
                self._get_provider_model_name(provider)
                or request_model
                or response_model
            )

        # Default "auto": prefer actual response metadata, then explicit
        # request model, then the configured provider model.
        return response_model or request_model or self._get_provider_model_name(provider)

    def _resolve_reasoning_effort(
        self, event: AstrMessageEvent, provider: Any
    ) -> str:
        response_effort = str(event.get_extra(_EXTRA_RESPONSE_EFFORT) or "").strip()
        if response_effort:
            return response_effort
        return self._get_provider_reasoning_effort(provider)

    @staticmethod
    def _is_streaming_result(result: Any) -> bool:
        content_type = getattr(result, "result_content_type", None)
        return getattr(content_type, "name", "") in _STREAMING_CONTENT_TYPES

    @staticmethod
    def _is_result_decorated(result: Any) -> bool:
        return bool(getattr(result, _RESULT_APPENDED_ATTR, False))

    @staticmethod
    def _mark_result_decorated(result: Any) -> None:
        try:
            setattr(result, _RESULT_APPENDED_ATTR, True)
        except (AttributeError, TypeError):
            pass

    @filter.on_llm_request()
    async def on_llm_request(
        self, event: AstrMessageEvent, req: ProviderRequest
    ) -> None:
        if not self._cfg_bool("enabled", True):
            return
        # Clear per-call metadata before each request so a retry, fallback, or
        # multi-round tool call never inherits stale values from an earlier call.
        event.set_extra(_EXTRA_RESPONSE_MODEL, "")
        event.set_extra(_EXTRA_RESPONSE_EFFORT, "")
        event.set_extra(_EXTRA_LLM_REQUESTED, True)
        event.set_extra(_EXTRA_LLM_RESPONDED, False)
        req_model = getattr(req, "model", None)
        event.set_extra(
            _EXTRA_REQUEST_MODEL,
            req_model.strip() if isinstance(req_model, str) else "",
        )

    @filter.on_llm_response()
    async def on_llm_response(
        self, event: AstrMessageEvent, resp: LLMResponse
    ) -> None:
        if not self._cfg_bool("enabled", True):
            return
        event.set_extra(_EXTRA_LLM_RESPONDED, True)
        raw_completion = getattr(resp, "raw_completion", None)
        raw_model = extract_model_from_raw_completion(raw_completion)
        if raw_model:
            event.set_extra(_EXTRA_RESPONSE_MODEL, raw_model)

        effort = extract_reasoning_effort_from_raw_completion(raw_completion)
        if effort:
            event.set_extra(_EXTRA_RESPONSE_EFFORT, effort)

    @filter.on_decorating_result(priority=-100)
    async def on_decorating_result(self, event: AstrMessageEvent) -> None:
        if not self._cfg_bool("enabled", True):
            return

        result = event.get_result()
        if result is None or not result.chain:
            return
        if self._is_result_decorated(result):
            return

        # Streaming output has already been sent; decorating it is a no-op and
        # can interfere with other plugins, so skip it explicitly.
        if self._is_streaming_result(result):
            return

        if self._cfg_bool("only_llm_result", True):
            is_llm_fn = getattr(result, "is_llm_result", None)
            if callable(is_llm_fn) and not is_llm_fn():
                return

        # In AstrBot's multi-step tool loop, on_llm_request fires once at the
        # start, while on_llm_response only fires (via on_agent_done) right
        # before the final answer. Skip intermediate pre-tool messages so only
        # the final answer carries the footer (with the real upstream model).
        if event.get_extra(_EXTRA_LLM_REQUESTED) and not event.get_extra(
            _EXTRA_LLM_RESPONDED
        ):
            return

        # Resolve the provider once per decoration to avoid repeated lookups.
        provider = self._get_using_provider(event)
        raw_model = self._resolve_raw_model_name(event, provider)
        if not raw_model:
            return

        show_bracket = self._should_show_bracket_suffix()
        display_model = normalize_model_name(
            raw_model,
            strip_source_prefix=self._cfg_bool("strip_source_prefix", True),
            strip_tag_suffix=self._cfg_bool("strip_tag_suffix", False),
            strip_bracket_suffix=not show_bracket,
            hyphen_mode=self._cfg_str("hyphen_mode", "keep"),
        )
        if not display_model:
            return

        # When upstream returns a normalized model id without remarks, restore
        # trailing "[0.08x]" / "【限时】" remarks from the provider config.
        if show_bracket and not extract_trailing_bracket_suffix(display_model):
            suffix = self._get_provider_bracket_suffix(provider)
            if suffix:
                display_model = f"{display_model} {suffix}"

        show_effort = self._cfg_bool("show_reasoning_effort", True)
        reasoning_effort = (
            self._resolve_reasoning_effort(event, provider) if show_effort else ""
        )

        template = self._cfg_str("footer_template", "模型: {model}")
        footer = render_footer(
            template,
            model=display_model,
            raw_model=raw_model,
            reasoning_effort=reasoning_effort,
            blank_line_before_footer=self._cfg_bool("blank_line_before_footer", True),
            effort_connector=self._cfg_str("effort_connector", "·"),
        )
        if not footer:
            return

        # Never mutate result.chain or its Plain components in-place: AstrBot's
        # run_agent shares llm_resp.result_chain.chain with MessageEventResult,
        # and LLMResponse.completion_text reads result_chain dynamically, so
        # in-place edits would leak the footer into saved conversation history.
        new_chain = list(result.chain)
        while (
            new_chain
            and isinstance(new_chain[-1], Plain)
            and not new_chain[-1].text.strip()
        ):
            new_chain.pop()
        if not new_chain:
            return

        footer_body = footer.lstrip("\n")
        last_comp = new_chain[-1]
        if isinstance(last_comp, Plain):
            stripped_tail = last_comp.text.rstrip()
            if stripped_tail.endswith(footer_body):
                self._mark_result_decorated(result)
                return
            new_chain[-1] = Plain(stripped_tail + footer)
        else:
            # Non-text tail (e.g. Image) already forms its own visual block.
            new_chain.append(Plain(footer_body))

        result.chain = new_chain
        self._mark_result_decorated(result)

    def _toggle_config(
        self,
        event: AstrMessageEvent,
        mode: str,
        key: str,
        on_msg: str,
        off_msg: str,
        usage: str,
    ):
        normalized = (mode or "").strip().lower()
        if normalized in _ON_VALUES:
            self.config[key] = True
            self._save_config_if_supported()
            return event.plain_result(on_msg)
        if normalized in _OFF_VALUES:
            self.config[key] = False
            self._save_config_if_supported()
            return event.plain_result(off_msg)
        return event.plain_result(usage)

    @staticmethod
    def _extract_command_tail(event: AstrMessageEvent, fallback: str) -> str:
        """Get the raw text after ``/modelfooter connector`` (keeps quoted spaces)."""
        getter = getattr(event, "get_message_str", None)
        raw = ""
        if callable(getter):
            try:
                raw = getter() or ""
            except Exception:
                raw = ""
        if not raw:
            raw = getattr(event, "message_str", "") or ""
        match = re.search(
            r"/?modelfooter\s+connector\s*(.*)$",
            raw,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if match is None:
            return (fallback or "").strip()
        return match.group(1).strip()

    @filter.command_group("modelfooter")
    def modelfooter(self) -> None:
        """回复尾部模型名称显示管理命令组"""

    @modelfooter.command("status")
    async def cmd_status(self, event: AstrMessageEvent):
        """查看当前模型名称尾部显示配置及当前会话预览"""
        provider = self._get_using_provider(event)
        enabled = self._cfg_bool("enabled", True)
        strip_prefix = self._cfg_bool("strip_source_prefix", True)
        strip_tag = self._cfg_bool("strip_tag_suffix", False)
        show_bracket = self._should_show_bracket_suffix()
        show_effort = self._cfg_bool("show_reasoning_effort", True)
        blank_line = self._cfg_bool("blank_line_before_footer", True)
        source = self._cfg_str("model_source", "auto")
        only_llm = self._cfg_bool("only_llm_result", True)
        template = self._cfg_str("footer_template", "模型: {model}")
        hyphen_mode = normalize_hyphen_mode(self._cfg_str("hyphen_mode", "keep"))
        connector = self._cfg_str("effort_connector", "·")

        raw_model = self._get_provider_model_name(provider)
        display_model = (
            normalize_model_name(
                raw_model,
                strip_source_prefix=strip_prefix,
                strip_tag_suffix=strip_tag,
                strip_bracket_suffix=not show_bracket,
                hyphen_mode=hyphen_mode,
            )
            if raw_model
            else ""
        )
        if (
            display_model
            and show_bracket
            and not extract_trailing_bracket_suffix(display_model)
        ):
            suffix = self._get_provider_bracket_suffix(provider)
            if suffix:
                display_model = f"{display_model} {suffix}"
        provider_effort = self._get_provider_reasoning_effort(provider)
        preview = (
            render_footer(
                template,
                model=display_model,
                raw_model=raw_model,
                reasoning_effort=provider_effort if show_effort else "",
                blank_line_before_footer=blank_line,
                effort_connector=connector,
            ).lstrip("\n")
            if display_model
            else "（当前会话未配置模型）"
        )

        hyphen_labels = {
            "keep": "保留原样",
            "remove": "直接删除",
            "space": "替换为空格",
        }
        lines = [
            "Model Footer 当前状态：",
            f"- 启用状态：{'开启' if enabled else '关闭'}",
            f"- 去除来源前缀：{'开启' if strip_prefix else '关闭'}",
            f"- 去除冒号标签：{'开启' if strip_tag else '关闭'}",
            f"- 显示倍率/备注后缀：{'开启' if show_bracket else '关闭'}",
            f"- 模型名连字符：{hyphen_mode}（{hyphen_labels[hyphen_mode]}，可选 {' / '.join(HYPHEN_MODES)}）",
            f"- 强度连接符：{connector!r}",
            f"- 显示推理强度：{'开启' if show_effort else '关闭'}",
            f"- 尾部前空一行：{'开启' if blank_line else '关闭'}",
            f"- 模型名来源：{source}",
            f"- 仅对 LLM 回复生效：{'开启' if only_llm else '关闭'}",
            f"- 显示模板：{template}",
            f"- 当前会话配置模型：{raw_model or '未知'}",
            f"- 当前本地推理强度配置：{provider_effort or '未配置'}",
            f"- 当前会话显示预览：{preview}",
        ]
        # A template that hardcodes its own connector silently ignores the
        # effort_connector switch; surface that instead of confusing users.
        hardcoded_connector = (
            "{reasoning_effort}" in template
            and "{effort_connector}" not in template
            and "{reasoning_effort_part}" not in template
        )
        if hardcoded_connector and show_effort:
            lines.append(
                "- 注意：当前模板写死了强度连接符，强度连接符配置不会生效；"
                "如需可配置请改用 {reasoning_effort_part} 或 "
                "{effort_connector}{reasoning_effort}"
            )
        connector_without_effort = (
            "{effort_connector}" in template
            and "{reasoning_effort}" not in template
            and "{reasoning_effort_part}" not in template
        )
        if connector_without_effort and show_effort:
            lines.append(
                "- 注意：当前模板只有 {effort_connector} 而没有强度占位符，"
                "强度值不会显示；请补上 {reasoning_effort} 或改用 {reasoning_effort_part}"
            )
        yield event.plain_result("\n".join(lines))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("on")
    async def cmd_enable(self, event: AstrMessageEvent):
        """开启回复尾部模型名称显示"""
        self.config["enabled"] = True
        self._save_config_if_supported()
        yield event.plain_result("已开启回复尾部模型名称显示。")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("off")
    async def cmd_disable(self, event: AstrMessageEvent):
        """关闭回复尾部模型名称显示"""
        self.config["enabled"] = False
        self._save_config_if_supported()
        yield event.plain_result("已关闭回复尾部模型名称显示。")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("strip")
    async def cmd_strip(self, event: AstrMessageEvent, mode: str = ""):
        """设置是否去除来源前缀：/modelfooter strip on|off"""
        yield self._toggle_config(
            event,
            mode,
            "strip_source_prefix",
            "已开启去除来源前缀（仅显示模型名）。",
            "已关闭去除来源前缀（显示完整原始模型名）。",
            "用法：/modelfooter strip on 或 /modelfooter strip off",
        )

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("effort")
    async def cmd_effort(self, event: AstrMessageEvent, mode: str = ""):
        """设置是否显示推理强度：/modelfooter effort on|off"""
        yield self._toggle_config(
            event,
            mode,
            "show_reasoning_effort",
            "已开启推理强度显示。",
            "已关闭推理强度显示。",
            "用法：/modelfooter effort on 或 /modelfooter effort off",
        )

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("bracket")
    async def cmd_bracket(self, event: AstrMessageEvent, mode: str = ""):
        """设置是否显示倍率/备注后缀：/modelfooter bracket on|off"""
        yield self._toggle_config(
            event,
            mode,
            "show_bracket_suffix",
            "已开启显示倍率/备注后缀（上游未返回时自动从配置补回）。",
            "已关闭显示倍率/备注后缀（统一隐藏末尾方括号备注）。",
            "用法：/modelfooter bracket on 或 /modelfooter bracket off",
        )

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("suffix")
    async def cmd_suffix(self, event: AstrMessageEvent, mode: str = ""):
        """设置是否显示倍率/备注后缀（bracket 的别名）：/modelfooter suffix on|off"""
        yield self._toggle_config(
            event,
            mode,
            "show_bracket_suffix",
            "已开启显示倍率/备注后缀（上游未返回时自动从配置补回）。",
            "已关闭显示倍率/备注后缀（统一隐藏末尾方括号备注）。",
            "用法：/modelfooter suffix on 或 /modelfooter suffix off",
        )

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("hyphen")
    async def cmd_hyphen(self, event: AstrMessageEvent, mode: str = ""):
        """设置模型名连字符显示方式：/modelfooter hyphen keep|remove|space"""
        parsed = parse_hyphen_mode(mode)
        if parsed is None:
            yield event.plain_result(
                "用法：/modelfooter hyphen " + "|".join(HYPHEN_MODES) + "\n"
                "keep=原样保留连字符；remove=直接删除；space=替换为空格。"
                "末尾 [...] / 【...】 备注不受影响"
            )
            return
        self.config["hyphen_mode"] = parsed
        self._save_config_if_supported()
        labels = {
            "keep": "原样保留连字符",
            "remove": "直接删除连字符",
            "space": "把连字符替换为空格",
        }
        yield event.plain_result(f"已设置模型名连字符显示方式：{parsed}（{labels[parsed]}）。")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("connector")
    async def cmd_connector(self, event: AstrMessageEvent, connector: str = ""):
        """设置模型名与推理强度之间的连接符：/modelfooter connector <文本|none|space>"""
        value = self._extract_command_tail(event, connector)
        lowered = value.strip().lower()
        if not lowered:
            yield event.plain_result(
                "用法：/modelfooter connector <连接符|none|space|\"文本\">\n"
                "none=不显示连接符；space=单个空格；引号包裹可保留前后空格。"
                "若模板写死了连接符，则以模板为准"
            )
            return
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("\"", "'"):
            value = value[1:-1]
        elif lowered in {"none", "off", "empty", "空"}:
            value = ""
        elif lowered in {"space", "blank", "空格"}:
            value = " "
        elif lowered == "dot":
            value = "·"
        self.config["effort_connector"] = value
        self._save_config_if_supported()
        hint = "（空，模型名与强度紧挨显示）" if not value else ""
        yield event.plain_result(f"已设置强度连接符：{value!r}{hint}")
