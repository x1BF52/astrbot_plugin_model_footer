from __future__ import annotations

from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import Plain
from astrbot.api.provider import LLMResponse, ProviderRequest
from astrbot.api.star import Context, Star, register

from .model_name_utils import (
    extract_model_from_raw_completion,
    extract_reasoning_effort_from_provider_config,
    extract_reasoning_effort_from_raw_completion,
    normalize_model_name,
    render_footer,
)

PLUGIN_NAME = "astrbot_plugin_model_footer"

_EXTRA_RESPONSE_MODEL = "_model_footer_response_model"
_EXTRA_REQUEST_MODEL = "_model_footer_request_model"
_EXTRA_RESPONSE_EFFORT = "_model_footer_response_effort"
_EXTRA_APPENDED = "_model_footer_appended"


@register(
    PLUGIN_NAME,
    "0x1BF52",
    "在 LLM 回复结束时自动换行附加模型名称，支持去除来源前缀与可选显示推理强度。",
    "v1.2.0",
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
            return val.strip().lower() in {"1", "true", "yes", "on"}
        return bool(val)

    def _cfg_str(self, key: str, default: str) -> str:
        val = self.config.get(key, default)
        if val is None:
            return default
        return str(val)

    def _save_config_if_supported(self) -> None:
        save_fn = getattr(self.config, "save_config", None)
        if callable(save_fn):
            try:
                save_fn()
            except Exception as exc:
                logger.warning(f"[{PLUGIN_NAME}] failed to save config: {exc}")

    def _get_using_provider(self, event: AstrMessageEvent) -> Any:
        umo = getattr(event, "unified_msg_origin", None)
        try:
            return self.context.get_using_provider(umo=umo)
        except Exception as exc:
            logger.debug(f"[{PLUGIN_NAME}] get_using_provider failed: {exc}")
            return None

    def _get_provider_model_name(self, event: AstrMessageEvent) -> str:
        provider = self._get_using_provider(event)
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

    def _get_provider_reasoning_effort(self, event: AstrMessageEvent) -> str:
        provider = self._get_using_provider(event)
        if provider is None:
            return ""

        provider_config = getattr(provider, "provider_config", None)
        return extract_reasoning_effort_from_provider_config(provider_config)

    def _resolve_raw_model_name(self, event: AstrMessageEvent) -> str:
        source = self._cfg_str("model_source", "auto").strip().lower()
        response_model = str(event.get_extra(_EXTRA_RESPONSE_MODEL) or "").strip()
        request_model = str(event.get_extra(_EXTRA_REQUEST_MODEL) or "").strip()

        if source == "response":
            return response_model

        if source == "provider":
            provider_model = self._get_provider_model_name(event)
            return provider_model or request_model or response_model

        if response_model:
            return response_model
        if request_model:
            return request_model
        return self._get_provider_model_name(event)

    def _resolve_reasoning_effort(self, event: AstrMessageEvent) -> str:
        response_effort = str(event.get_extra(_EXTRA_RESPONSE_EFFORT) or "").strip()
        if response_effort:
            return response_effort
        return self._get_provider_reasoning_effort(event)

    @filter.on_llm_request()
    async def on_llm_request(
        self, event: AstrMessageEvent, req: ProviderRequest
    ) -> None:
        if not self._cfg_bool("enabled", True):
            return
        req_model = getattr(req, "model", None)
        if isinstance(req_model, str) and req_model.strip():
            event.set_extra(_EXTRA_REQUEST_MODEL, req_model.strip())

    @filter.on_llm_response()
    async def on_llm_response(
        self, event: AstrMessageEvent, resp: LLMResponse
    ) -> None:
        if not self._cfg_bool("enabled", True):
            return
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

        if event.get_extra(_EXTRA_APPENDED):
            return

        result = event.get_result()
        if result is None or not result.chain:
            return

        if self._cfg_bool("only_llm_result", True):
            is_llm_fn = getattr(result, "is_llm_result", None)
            if callable(is_llm_fn) and not is_llm_fn():
                return

        raw_model = self._resolve_raw_model_name(event)
        if not raw_model:
            return

        display_model = normalize_model_name(
            raw_model,
            strip_source_prefix=self._cfg_bool("strip_source_prefix", True),
            strip_tag_suffix=self._cfg_bool("strip_tag_suffix", False),
            strip_bracket_suffix=self._cfg_bool("strip_bracket_suffix", False),
        )
        if not display_model:
            return

        show_effort = self._cfg_bool("show_reasoning_effort", True)
        reasoning_effort = (
            self._resolve_reasoning_effort(event) if show_effort else ""
        )

        template = self._cfg_str("footer_template", "模型: {model}")
        footer = render_footer(
            template,
            model=display_model,
            raw_model=raw_model,
            reasoning_effort=reasoning_effort,
            show_reasoning_effort=show_effort,
            blank_line_before_footer=self._cfg_bool("blank_line_before_footer", True),
        )
        if not footer:
            return

        last_comp = result.chain[-1]
        if isinstance(last_comp, Plain) and last_comp.text.strip():
            last_comp.text = last_comp.text.rstrip() + footer
        else:
            result.chain.append(Plain(footer))

        event.set_extra(_EXTRA_APPENDED, True)

    @filter.command_group("modelfooter")
    def modelfooter(self) -> None:
        """回复尾部模型名称显示管理命令组"""

    @modelfooter.command("status")
    async def cmd_status(self, event: AstrMessageEvent):
        """查看当前模型名称尾部显示配置及当前会话预览"""
        enabled = self._cfg_bool("enabled", True)
        strip_prefix = self._cfg_bool("strip_source_prefix", True)
        strip_tag = self._cfg_bool("strip_tag_suffix", False)
        strip_bracket = self._cfg_bool("strip_bracket_suffix", False)
        show_effort = self._cfg_bool("show_reasoning_effort", True)
        blank_line = self._cfg_bool("blank_line_before_footer", True)
        source = self._cfg_str("model_source", "auto")
        only_llm = self._cfg_bool("only_llm_result", True)
        template = self._cfg_str("footer_template", "模型: {model}")

        raw_model = self._get_provider_model_name(event)
        display_model = (
            normalize_model_name(
                raw_model,
                strip_source_prefix=strip_prefix,
                strip_tag_suffix=strip_tag,
                strip_bracket_suffix=strip_bracket,
            )
            if raw_model
            else ""
        )
        provider_effort = self._get_provider_reasoning_effort(event)
        preview = (
            render_footer(
                template,
                model=display_model,
                raw_model=raw_model,
                reasoning_effort=provider_effort,
                show_reasoning_effort=show_effort,
                blank_line_before_footer=blank_line,
            ).lstrip("\n")
            if display_model
            else "（当前会话未配置模型）"
        )

        lines = [
            "Model Footer 当前状态：",
            f"- 启用状态：{'开启' if enabled else '关闭'}",
            f"- 去除来源前缀：{'开启' if strip_prefix else '关闭'}",
            f"- 去除冒号标签：{'开启' if strip_tag else '关闭'}",
            f"- 去除方括号后缀：{'开启' if strip_bracket else '关闭'}",
            f"- 显示推理强度：{'开启' if show_effort else '关闭'}",
            f"- 尾部前空一行：{'开启' if blank_line else '关闭'}",
            f"- 模型来源策略：{source}",
            f"- 仅对 LLM 回复生效：{'开启' if only_llm else '关闭'}",
            f"- 显示模板：{template}",
            f"- 当前会话原始模型：{raw_model or '未知'}",
            f"- 当前本地推理强度配置：{provider_effort or '未配置'}",
            f"- 当前会话显示预览：{preview}",
        ]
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
        normalized = mode.strip().lower()
        if normalized in {"on", "true", "1"}:
            self.config["strip_source_prefix"] = True
            self._save_config_if_supported()
            yield event.plain_result("已开启去除来源前缀（仅显示模型名）。")
        elif normalized in {"off", "false", "0"}:
            self.config["strip_source_prefix"] = False
            self._save_config_if_supported()
            yield event.plain_result("已关闭去除来源前缀（显示完整原始模型名）。")
        else:
            yield event.plain_result("用法：/modelfooter strip on 或 /modelfooter strip off")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("effort")
    async def cmd_effort(self, event: AstrMessageEvent, mode: str = ""):
        """设置是否显示推理强度：/modelfooter effort on|off"""
        normalized = mode.strip().lower()
        if normalized in {"on", "true", "1"}:
            self.config["show_reasoning_effort"] = True
            self._save_config_if_supported()
            yield event.plain_result("已开启推理强度显示。")
        elif normalized in {"off", "false", "0"}:
            self.config["show_reasoning_effort"] = False
            self._save_config_if_supported()
            yield event.plain_result("已关闭推理强度显示。")
        else:
            yield event.plain_result("用法：/modelfooter effort on 或 /modelfooter effort off")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @modelfooter.command("bracket")
    async def cmd_bracket(self, event: AstrMessageEvent, mode: str = ""):
        """设置是否去除方括号倍率/备注后缀：/modelfooter bracket on|off"""
        normalized = mode.strip().lower()
        if normalized in {"on", "true", "1"}:
            self.config["strip_bracket_suffix"] = True
            self._save_config_if_supported()
            yield event.plain_result("已开启去除方括号倍率/备注后缀。")
        elif normalized in {"off", "false", "0"}:
            self.config["strip_bracket_suffix"] = False
            self._save_config_if_supported()
            yield event.plain_result("已关闭去除方括号倍率/备注后缀（保留原标注）。")
        else:
            yield event.plain_result("用法：/modelfooter bracket on 或 /modelfooter bracket off")
