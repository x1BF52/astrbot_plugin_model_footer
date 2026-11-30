from __future__ import annotations

import asyncio
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR.parent) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR.parent))

from astrbot_plugin_model_footer.model_name_utils import (
    HYPHEN_MODES,
    apply_hyphen_mode,
    extract_model_from_raw_completion,
    extract_reasoning_effort_from_provider_config,
    extract_reasoning_effort_from_raw_completion,
    extract_trailing_bracket_suffix,
    normalize_hyphen_mode,
    normalize_model_name,
    parse_hyphen_mode,
    render_footer,
)


def _build_fake_astrbot_modules() -> dict:
    """Build minimal AstrBot API stubs without touching the real runtime."""
    astrbot_mod = types.ModuleType("astrbot")
    api_mod = types.ModuleType("astrbot.api")
    event_mod = types.ModuleType("astrbot.api.event")
    comp_mod = types.ModuleType("astrbot.api.message_components")
    provider_mod = types.ModuleType("astrbot.api.provider")
    star_mod = types.ModuleType("astrbot.api.star")

    class _Logger:
        def debug(self, *_args, **_kwargs): ...
        def info(self, *_args, **_kwargs): ...
        def warning(self, *_args, **_kwargs): ...
        def error(self, *_args, **_kwargs): ...

    class AstrBotConfig(dict):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.saved = False

        def save_config(self):
            self.saved = True

    class Plain:
        def __init__(self, text: str):
            self.text = text

    class FakeResult:
        def __init__(
            self,
            chain: list,
            llm_result: bool = True,
            result_content_type=None,
        ):
            self.chain = chain
            self._llm_result = llm_result
            self.result_content_type = result_content_type

        def is_llm_result(self) -> bool:
            return self._llm_result

    class AstrMessageEvent:
        def __init__(self, result: FakeResult | None = None, umo: str = "umo:test"):
            self._result = result
            self._extras: dict = {}
            self.unified_msg_origin = umo

        def get_result(self):
            return self._result

        def set_extra(self, key: str, value):
            self._extras[key] = value

        def get_extra(self, key: str, default=None):
            return self._extras.get(key, default)

        def plain_result(self, text: str):
            return FakeResult([Plain(text)], llm_result=False)

    class _CommandGroup:
        """Mimics AstrBot's RegisteringCommandable returned by command_group."""

        def command(self, *_args, **_kwargs):
            def _dec(f):
                return f

            return _dec

    class _Filter:
        class PermissionType:
            ADMIN = "admin"

        def on_llm_request(self, **_kwargs):
            return lambda f: f

        def on_llm_response(self, **_kwargs):
            return lambda f: f

        def on_decorating_result(self, **_kwargs):
            return lambda f: f

        def command_group(self, *_args, **_kwargs):
            return lambda f: _CommandGroup()

        def permission_type(self, *_args, **_kwargs):
            return lambda f: f

    class LLMResponse:
        def __init__(self, raw_completion=None):
            self.raw_completion = raw_completion

    class ProviderRequest:
        def __init__(self, model: str | None = None):
            self.model = model

    class Context:
        def __init__(self, provider=None):
            self._provider = provider

        def get_using_provider(self, umo=None):
            return self._provider

    class Star:
        def __init__(self, context):
            self.context = context

    def register(*_args, **_kwargs):
        return lambda cls: cls

    api_mod.AstrBotConfig = AstrBotConfig
    api_mod.logger = _Logger()
    event_mod.AstrMessageEvent = AstrMessageEvent
    event_mod.filter = _Filter()
    comp_mod.Plain = Plain
    provider_mod.LLMResponse = LLMResponse
    provider_mod.ProviderRequest = ProviderRequest
    star_mod.Context = Context
    star_mod.Star = Star
    star_mod.register = register

    return {
        "astrbot": astrbot_mod,
        "astrbot.api": api_mod,
        "astrbot.api.event": event_mod,
        "astrbot.api.message_components": comp_mod,
        "astrbot.api.provider": provider_mod,
        "astrbot.api.star": star_mod,
    }


class PluginTestCase(unittest.TestCase):
    """Isolate plugin imports behind fresh AstrBot stubs for every test."""

    def setUp(self) -> None:
        self._patcher = patch.dict(sys.modules, _build_fake_astrbot_modules())
        self._patcher.start()
        # Force main.py to re-import against the current stub set.
        sys.modules.pop("astrbot_plugin_model_footer.main", None)

    def tearDown(self) -> None:
        self._patcher.stop()
        sys.modules.pop("astrbot_plugin_model_footer.main", None)


class TestModelNameUtils(unittest.TestCase):
    def test_strip_source_prefix_examples(self) -> None:
        self.assertEqual(
            normalize_model_name("provider/vendor/model-name"),
            "model-name",
        )
        self.assertEqual(
            normalize_model_name("openai/gpt-4o-mini"),
            "gpt-4o-mini",
        )
        self.assertEqual(
            normalize_model_name("openrouter/anthropic/claude-sonnet-4"),
            "claude-sonnet-4",
        )
        self.assertEqual(
            normalize_model_name("  provider/vendor/model-name/  "),
            "model-name",
        )
        self.assertEqual(
            normalize_model_name("provider\\vendor\\model-name"),
            "model-name",
        )
        self.assertEqual(normalize_model_name("gpt-4o"), "gpt-4o")

    def test_keep_full_name_when_strip_disabled(self) -> None:
        self.assertEqual(
            normalize_model_name(
                "provider/vendor/model-name",
                strip_source_prefix=False,
            ),
            "provider/vendor/model-name",
        )

    def test_tag_suffix_handling(self) -> None:
        self.assertEqual(
            normalize_model_name("ollama/qwen2.5:14b", strip_tag_suffix=False),
            "qwen2.5:14b",
        )
        self.assertEqual(
            normalize_model_name("ollama/qwen2.5:14b", strip_tag_suffix=True),
            "qwen2.5",
        )

    def test_tag_suffix_ignores_colon_inside_brackets(self) -> None:
        self.assertEqual(
            normalize_model_name(
                "model [note: x]:14b",
                strip_tag_suffix=True,
            ),
            "model [note: x]",
        )

    def test_bracket_suffix_handling(self) -> None:
        self.assertEqual(
            normalize_model_name(
                "provider/model-flash [0.08x]",
                strip_bracket_suffix=False,
            ),
            "model-flash [0.08x]",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model-free [0x · 限时免费]",
                strip_bracket_suffix=False,
            ),
            "model-free [0x · 限时免费]",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model-free [0x / 限时免费]",
                strip_bracket_suffix=False,
            ),
            "model-free [0x / 限时免费]",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model-flash [0.08x]",
                strip_bracket_suffix=True,
            ),
            "model-flash",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model-free [0x · 限时免费]",
                strip_bracket_suffix=True,
            ),
            "model-free",
        )
        self.assertEqual(
            normalize_model_name("model-pro [0.5x] 【限时】", strip_bracket_suffix=True),
            "model-pro",
        )
        self.assertEqual(
            normalize_model_name("[0.5x]", strip_bracket_suffix=True),
            "[0.5x]",
        )

    def test_extract_trailing_bracket_suffix(self) -> None:
        self.assertEqual(
            extract_trailing_bracket_suffix("model-flash [0.08x]"),
            "[0.08x]",
        )
        self.assertEqual(
            extract_trailing_bracket_suffix("model-pro [0.5x] 【限时】"),
            "[0.5x] 【限时】",
        )
        self.assertEqual(extract_trailing_bracket_suffix("model-pro"), "")
        self.assertEqual(extract_trailing_bracket_suffix(""), "")

    def test_empty_and_slash_only(self) -> None:
        self.assertEqual(normalize_model_name(""), "")
        self.assertEqual(normalize_model_name("   "), "")
        self.assertEqual(normalize_model_name("///"), "")

    def test_extract_model_from_raw_completion(self) -> None:
        openai_obj = types.SimpleNamespace(model="provider/vendor/model-name")
        google_obj = types.SimpleNamespace(model_version="models/gemini-2.5-pro")
        dict_obj = {"model": "openai/gpt-4o"}

        self.assertEqual(
            extract_model_from_raw_completion(openai_obj),
            "provider/vendor/model-name",
        )
        self.assertEqual(
            extract_model_from_raw_completion(google_obj),
            "models/gemini-2.5-pro",
        )
        self.assertEqual(extract_model_from_raw_completion(dict_obj), "openai/gpt-4o")
        self.assertEqual(extract_model_from_raw_completion(None), "")
        self.assertEqual(extract_model_from_raw_completion("not-an-object"), "")

    def test_extract_reasoning_effort(self) -> None:
        responses_obj = types.SimpleNamespace(
            reasoning=types.SimpleNamespace(effort="HIGH")
        )
        self.assertEqual(
            extract_reasoning_effort_from_raw_completion(responses_obj), "high"
        )
        self.assertEqual(
            extract_reasoning_effort_from_raw_completion(
                {"reasoning": {"effort": "xhigh"}}
            ),
            "xhigh",
        )
        self.assertEqual(
            extract_reasoning_effort_from_raw_completion(
                {"reasoning": {"effort": "auto"}}
            ),
            "",
        )

        self.assertEqual(
            extract_reasoning_effort_from_provider_config(
                {"custom_extra_body": {"reasoning_effort": "medium"}}
            ),
            "medium",
        )
        self.assertEqual(
            extract_reasoning_effort_from_provider_config(
                {"custom_extra_body": {"reasoning": {"effort": "high"}}}
            ),
            "high",
        )
        self.assertEqual(
            extract_reasoning_effort_from_provider_config(
                {"thinking": {"level": "LOW"}}
            ),
            "low",
        )
        self.assertEqual(
            extract_reasoning_effort_from_provider_config(
                {"gm_thinking_config": {"budget": None, "level": "HIGH"}}
            ),
            "high",
        )
        self.assertEqual(
            extract_reasoning_effort_from_provider_config(
                {"gm_thinking_config": {"budget": None, "level": "AUTO"}}
            ),
            "",
        )
        self.assertEqual(
            extract_reasoning_effort_from_provider_config(
                {
                    "anth_thinking_config": {
                        "type": "enabled",
                        "budget": 0,
                        "effort": "medium",
                    }
                }
            ),
            "medium",
        )

    def test_effort_auto_level_does_not_hide_effort_field(self) -> None:
        self.assertEqual(
            extract_reasoning_effort_from_provider_config(
                {"gm_thinking_config": {"level": "AUTO", "effort": "high"}}
            ),
            "high",
        )

    def test_render_footer_newline_and_effort(self) -> None:
        self.assertEqual(
            render_footer(
                "模型: {model}",
                model="model-name",
                raw_model="provider/model-name",
                reasoning_effort="high",
                blank_line_before_footer=True,
            ),
            "\n\n模型: model-name·high",
        )
        self.assertEqual(
            render_footer(
                "模型: {model}",
                model="model-name",
                raw_model="provider/model-name",
                reasoning_effort="",
                blank_line_before_footer=False,
            ),
            "\n模型: model-name",
        )
        self.assertEqual(
            render_footer(
                "模型: {model} ({reasoning_effort})",
                model="model-name",
                raw_model="provider/model-name",
                reasoning_effort="medium",
                blank_line_before_footer=True,
            ),
            "\n\n模型: model-name (medium)",
        )

    def test_render_footer_normalizes_template_leading_newlines(self) -> None:
        self.assertEqual(
            render_footer(
                "\n模型: {model}",
                model="model-name",
                raw_model="provider/model-name",
                reasoning_effort="high",
                blank_line_before_footer=True,
            ),
            "\n\n模型: model-name·high",
        )
        self.assertEqual(
            render_footer(
                "\n\n模型: {model}",
                model="model-name",
                raw_model="provider/model-name",
                blank_line_before_footer=False,
            ),
            "\n模型: model-name",
        )

    def test_render_footer_empty_template(self) -> None:
        self.assertEqual(
            render_footer("", model="x", raw_model="x"),
            "",
        )

    def test_hyphen_mode_parsing(self) -> None:
        self.assertEqual(HYPHEN_MODES, ("keep", "remove", "space"))
        self.assertEqual(normalize_hyphen_mode("keep"), "keep")
        self.assertEqual(normalize_hyphen_mode("REMOVE"), "remove")
        self.assertEqual(normalize_hyphen_mode("空格"), "space")
        self.assertEqual(normalize_hyphen_mode("unknown"), "keep")
        self.assertIsNone(parse_hyphen_mode("unknown"))
        self.assertEqual(parse_hyphen_mode("space"), "space")

    def test_apply_hyphen_mode_three_states(self) -> None:
        raw = "provider/model-name-1.2-lite"
        self.assertEqual(apply_hyphen_mode(raw, "keep"), raw)
        self.assertEqual(apply_hyphen_mode(raw, "remove"), "provider/modelname1.2lite")
        self.assertEqual(
            apply_hyphen_mode(raw, "space"), "provider/model name 1.2 lite"
        )
        self.assertEqual(apply_hyphen_mode("", "remove"), "")

    def test_apply_hyphen_mode_keeps_remarks_intact(self) -> None:
        self.assertEqual(
            apply_hyphen_mode(
                "model-name-flash [0.08x] 【限时-活动】", "remove"
            ),
            "modelnameflash [0.08x] 【限时-活动】",
        )
        self.assertEqual(
            apply_hyphen_mode("model-name-flash [0.08x]", "space"),
            "model name flash [0.08x]",
        )
        self.assertEqual(apply_hyphen_mode("  [0.5x]  ", "remove"), "[0.5x]")
        self.assertEqual(
            apply_hyphen_mode("model-name - flash", "space"),
            "model name flash",
        )

    def test_normalize_model_name_with_hyphen_mode(self) -> None:
        self.assertEqual(
            normalize_model_name(
                "provider/model-name-flash", hyphen_mode="remove"
            ),
            "modelnameflash",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model-name-flash [0.08x]", hyphen_mode="space"
            ),
            "model name flash [0.08x]",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model-name-flash [0.08x]",
                strip_bracket_suffix=True,
                hyphen_mode="remove",
            ),
            "modelnameflash",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model-name:tag",
                strip_tag_suffix=True,
                hyphen_mode="remove",
            ),
            "modelname",
        )

    def test_render_footer_custom_connector(self) -> None:
        self.assertEqual(
            render_footer(
                "模型: {model}",
                model="model-name",
                raw_model="provider/model-name",
                reasoning_effort="high",
                effort_connector=" / ",
            ),
            "\n\n模型: model-name / high",
        )
        self.assertEqual(
            render_footer(
                "模型: {model}",
                model="model-name",
                raw_model="provider/model-name",
                reasoning_effort="high",
                effort_connector="",
            ),
            "\n\n模型: model-namehigh",
        )
        self.assertEqual(
            render_footer(
                "模型: {model}",
                model="x",
                raw_model="x",
                reasoning_effort="high",
                effort_connector=None,
            ),
            "\n\n模型: x·high",
        )

    def test_render_footer_effort_placeholders(self) -> None:
        self.assertEqual(
            render_footer(
                "模型: {model}{reasoning_effort_part}",
                model="x",
                raw_model="raw-x",
                reasoning_effort="high",
                effort_connector=" - ",
            ),
            "\n\n模型: x - high",
        )
        self.assertEqual(
            render_footer(
                "模型: {model}{effort_connector}{reasoning_effort}",
                model="x",
                raw_model="raw-x",
                reasoning_effort="high",
                effort_connector=" - ",
            ),
            "\n\n模型: x - high",
        )
        # A hardcoded connector in the template wins over the config switch.
        self.assertEqual(
            render_footer(
                "模型: {model} - {reasoning_effort}",
                model="x",
                raw_model="raw-x",
                reasoning_effort="high",
                effort_connector="·",
            ),
            "\n\n模型: x - high",
        )

    def test_render_footer_no_effort_cleans_wrappers(self) -> None:
        cases = [
            "模型: {model} ({reasoning_effort})",
            "模型: {model} [{reasoning_effort_part}]",
            "模型: {model} 【{effort_connector}{reasoning_effort}】",
            "模型: {model}{effort_connector}{reasoning_effort}",
        ]
        for template in cases:
            with self.subTest(template=template):
                self.assertEqual(
                    render_footer(template, model="x", raw_model="raw-x"),
                    "\n\n模型: x",
                )

    def test_render_footer_no_effort_cleans_inline_separator(self) -> None:
        cases = [
            "模型: {model} - {reasoning_effort}",
            "模型: {model} | {reasoning_effort}",
            "模型: {model} · {reasoning_effort_part}",
            "模型: {model}/{reasoning_effort}",
            "模型: {model} – {reasoning_effort}",
            "模型: {model} - {effort_connector}{reasoning_effort}",
            "模型: {model} - {effort_connector} {reasoning_effort}",
        ]
        for template in cases:
            with self.subTest(template=template):
                self.assertEqual(
                    render_footer(template, model="x", raw_model="raw-x"),
                    "\n\n模型: x",
                )
        # Separators are preserved when an effort value exists.
        self.assertEqual(
            render_footer(
                "模型: {model} - {reasoning_effort}",
                model="x",
                raw_model="raw-x",
                reasoning_effort="high",
            ),
            "\n\n模型: x - high",
        )

    def test_render_footer_replaces_placeholders_once(self) -> None:
        # A model name containing a placeholder token must not be re-expanded.
        self.assertEqual(
            render_footer(
                "{model}:{raw_model}",
                model="x{raw_model}",
                raw_model="raw",
            ),
            "\n\nx{raw_model}:raw",
        )

    def test_tag_suffix_preserves_trailing_remark(self) -> None:
        self.assertEqual(
            normalize_model_name(
                "provider/model:tag [0.08x]",
                strip_tag_suffix=True,
                strip_bracket_suffix=False,
            ),
            "model [0.08x]",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model:tag [0.08x] 【限时】",
                strip_tag_suffix=True,
                strip_bracket_suffix=False,
                hyphen_mode="remove",
            ),
            "model [0.08x] 【限时】",
        )
        self.assertEqual(
            normalize_model_name(
                "provider/model:tag [0.08x]",
                strip_tag_suffix=True,
                strip_bracket_suffix=True,
            ),
            "model",
        )

    def test_hyphen_mode_all_hyphens_fallback(self) -> None:
        for mode in ("remove", "space"):
            with self.subTest(mode=mode):
                self.assertEqual(apply_hyphen_mode("---", mode), "---")
        self.assertEqual(
            apply_hyphen_mode("--- [0.5x]", "remove"),
            "--- [0.5x]",
        )


class TestModelFooterPlugin(PluginTestCase):
    def _import_plugin(self):
        from astrbot.api.event import AstrMessageEvent
        from astrbot.api.message_components import Plain
        from astrbot.api.provider import LLMResponse
        from astrbot.api.star import Context
        from astrbot_plugin_model_footer.main import ModelFooterPlugin

        return AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin

    def test_command_group_is_registering_commandable(self) -> None:
        from astrbot_plugin_model_footer.main import ModelFooterPlugin

        self.assertTrue(hasattr(ModelFooterPlugin.modelfooter, "command"))

    def test_appends_model_and_response_effort_on_new_line(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )

        provider = types.SimpleNamespace(
            get_model=lambda: "provider/vendor/model-name",
            provider_config={"custom_extra_body": {"reasoning_effort": "xhigh"}},
        )
        plugin = ModelFooterPlugin(Context(provider=provider), config={})
        result = types.SimpleNamespace(
            chain=[Plain("你好，这是一条回复。\n")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(
                model="provider/vendor/model-name",
                reasoning=types.SimpleNamespace(effort="high"),
            )
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "你好，这是一条回复。\n\n模型: model-name·high",
        )

    def test_fallback_to_local_provider_effort(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )

        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={"custom_extra_body": {"reasoning_effort": "xhigh"}},
        )
        plugin = ModelFooterPlugin(Context(provider=provider), config={})
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="provider/model-name")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: model-name·xhigh",
        )

    def test_preserve_configured_suffix_from_response_name(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )

        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-flash [0.08x]",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"preserve_configured_suffix": True, "show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="model-flash")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: model-flash [0.08x]",
        )

    def test_model_source_provider_keeps_configured_name(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )

        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name [0.5x]",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"model_source": "provider", "show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="normalized-name")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: model-name [0.5x]",
        )

    def test_streaming_result_is_skipped(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )

        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={},
        )
        plugin = ModelFooterPlugin(Context(provider=provider), config={})
        result = types.SimpleNamespace(
            chain=[Plain("流式正文")],
            is_llm_result=lambda: True,
            result_content_type=types.SimpleNamespace(name="STREAMING_FINISH"),
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(result.chain[-1].text, "流式正文")

    def test_blank_line_disabled(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )

        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"blank_line_before_footer": False, "show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(result.chain[-1].text, "正文内容\n模型: model-name")

    def test_skips_non_llm_result_by_default(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )

        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={},
        )
        plugin = ModelFooterPlugin(Context(provider=provider), config={})
        result = types.SimpleNamespace(
            chain=[Plain("帮助菜单")],
            is_llm_result=lambda: False,
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(result.chain[-1].text, "帮助菜单")

    def test_hides_effort_when_disabled(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )

        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={"custom_extra_body": {"reasoning_effort": "high"}},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("测试回复")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(result.chain[-1].text, "测试回复\n\n模型: model-name")

    def test_hyphen_mode_end_to_end(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name-flash [0.08x]",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"hyphen_mode": "remove", "show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: modelnameflash [0.08x]",
        )

    def test_custom_connector_end_to_end(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={"custom_extra_body": {"reasoning_effort": "high"}},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"effort_connector": " / "},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: model-name / high",
        )

    def test_preserved_suffix_not_rewritten_by_hyphen_mode(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-flash [限时-免费]",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={
                "preserve_configured_suffix": True,
                "hyphen_mode": "remove",
                "show_reasoning_effort": False,
            },
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="model-flash")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: modelflash [限时-免费]",
        )

    def test_new_commands_registered(self) -> None:
        from astrbot_plugin_model_footer.main import ModelFooterPlugin

        for name in ("cmd_status", "cmd_hyphen", "cmd_connector"):
            self.assertTrue(hasattr(ModelFooterPlugin, name), name)

    def test_status_reports_new_options_and_conflict(self) -> None:
        AstrMessageEvent, _Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={"custom_extra_body": {"reasoning_effort": "high"}},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={
                "hyphen_mode": "space",
                "effort_connector": " - ",
                "footer_template": "模型: {model} ({reasoning_effort})",
            },
        )
        event = AstrMessageEvent()

        async def collect():
            return [r async for r in plugin.cmd_status(event)]

        text = asyncio.run(collect())[0].chain[0].text
        self.assertIn("模型名连字符：space", text)
        self.assertIn("' - '", text)
        self.assertIn("模板写死了强度连接符", text)
        self.assertIn("model name", text)

    def test_connector_command_parses_tail(self) -> None:
        AstrMessageEvent, _Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        plugin = ModelFooterPlugin(Context(), config={})

        def run_command(text: str, fallback: str = ""):
            event = AstrMessageEvent()
            event.message_str = text

            async def collect():
                return [r async for r in plugin.cmd_connector(event, fallback)]

            return asyncio.run(collect())[0].chain[0].text

        run_command('/modelfooter connector " / "')
        self.assertEqual(plugin.config["effort_connector"], " / ")
        run_command("/modelfooter connector none")
        self.assertEqual(plugin.config["effort_connector"], "")
        run_command("/modelfooter connector space")
        self.assertEqual(plugin.config["effort_connector"], " ")
        usage = run_command("/modelfooter connector")
        self.assertIn("用法", usage)

    def test_hyphen_command(self) -> None:
        AstrMessageEvent, _Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        plugin = ModelFooterPlugin(Context(), config={})
        event = AstrMessageEvent()

        async def collect():
            return [r async for r in plugin.cmd_hyphen(event, "space")]

        text = asyncio.run(collect())[0].chain[0].text
        self.assertEqual(plugin.config["hyphen_mode"], "space")
        self.assertIn("space", text)

    def test_connector_command_trailing_space_after_quote(self) -> None:
        AstrMessageEvent, _Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        plugin = ModelFooterPlugin(Context(), config={})
        event = AstrMessageEvent()
        event.message_str = '/modelfooter connector " / "   '

        async def collect():
            return [r async for r in plugin.cmd_connector(event)]

        asyncio.run(collect())
        self.assertEqual(plugin.config["effort_connector"], " / ")

    def test_toggle_commands_return_single_reply(self) -> None:
        AstrMessageEvent, _Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        plugin = ModelFooterPlugin(Context(), config={})
        event = AstrMessageEvent()

        async def collect(agen):
            return [r async for r in agen]

        replies = asyncio.run(collect(plugin.cmd_strip(event, "on")))
        self.assertEqual(len(replies), 1)
        self.assertIs(plugin.config["strip_source_prefix"], True)
        replies = asyncio.run(collect(plugin.cmd_effort(event, "off")))
        self.assertEqual(len(replies), 1)
        self.assertIs(plugin.config["show_reasoning_effort"], False)
        replies = asyncio.run(collect(plugin.cmd_disable(event)))
        self.assertEqual(len(replies), 1)
        self.assertIs(plugin.config["enabled"], False)
        replies = asyncio.run(collect(plugin.cmd_enable(event)))
        self.assertEqual(len(replies), 1)
        self.assertIs(plugin.config["enabled"], True)

    def test_tag_suffix_preserves_remark_end_to_end(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model:tag [0.08x]",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"strip_tag_suffix": True, "show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: model [0.08x]",
        )

    def test_whitespace_plain_tail_is_trimmed(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容"), Plain("   "), Plain("\n")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(len(result.chain), 1)
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: model-name",
        )

    def test_non_text_tail_has_no_leading_newline(self) -> None:
        AstrMessageEvent, Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[object()],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        asyncio.run(plugin.on_decorating_result(event))
        self.assertEqual(len(result.chain), 2)
        self.assertIsInstance(result.chain[-1], Plain)
        self.assertEqual(result.chain[-1].text, "模型: model-name")

    def test_on_llm_request_clears_stale_response_metadata(self) -> None:
        from astrbot.api.provider import ProviderRequest

        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/fallback-model",
            provider_config={},
        )
        plugin = ModelFooterPlugin(Context(provider=provider), config={})
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        async def run():
            await plugin.on_llm_request(
                event, ProviderRequest(model="first-model")
            )
            await plugin.on_llm_response(
                event,
                LLMResponse(
                    raw_completion=types.SimpleNamespace(
                        model="first-model",
                        reasoning=types.SimpleNamespace(effort="high"),
                    )
                ),
            )
            # Second LLM call on the same event without effort in response.
            await plugin.on_llm_request(
                event, ProviderRequest(model="second-model")
            )
            await plugin.on_llm_response(
                event,
                LLMResponse(
                    raw_completion=types.SimpleNamespace(model="second-model")
                ),
            )
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: second-model",
        )

    def test_show_bracket_suffix_enabled_by_default_restores_configured_remark(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "local_workbuddy/minimax-m3.1-flash [0.08x]",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="minimax-m3.1-flash")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: minimax-m3.1-flash [0.08x]",
        )

    def test_show_bracket_suffix_restores_from_provider_id(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "gpt-4o",
            provider_config={"id": "relay/gpt-4o [0.5x]"},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(raw_completion=types.SimpleNamespace(model="gpt-4o"))

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: gpt-4o [0.5x]",
        )

    def test_show_bracket_suffix_false_hides_remarks(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-flash [0.08x]",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_bracket_suffix": False, "show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="model-flash [0.08x]")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: model-flash",
        )

    def test_legacy_strip_bracket_suffix_fallback(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-flash [0.08x]",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"strip_bracket_suffix": True, "show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="model-flash")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "正文内容\n\n模型: model-flash",
        )

    def test_bracket_and_suffix_commands_toggle_show_bracket_suffix(self) -> None:
        AstrMessageEvent, _Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        plugin = ModelFooterPlugin(Context(), config={})
        event = AstrMessageEvent()

        async def collect(gen):
            return [r async for r in gen]

        asyncio.run(collect(plugin.cmd_bracket(event, "off")))
        self.assertIs(plugin.config["show_bracket_suffix"], False)
        asyncio.run(collect(plugin.cmd_suffix(event, "on")))
        self.assertIs(plugin.config["show_bracket_suffix"], True)

    def test_status_preview_includes_provider_id_bracket_suffix(self) -> None:
        AstrMessageEvent, _Plain, _LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "gpt-4o",
            provider_config={"id": "relay/gpt-4o [0.5x]"},
        )
        plugin = ModelFooterPlugin(Context(provider=provider), config={})
        event = AstrMessageEvent()

        async def collect():
            return [r async for r in plugin.cmd_status(event)]

        text = asyncio.run(collect())[0].chain[0].text
        self.assertIn("显示倍率/备注后缀：开启", text)
        self.assertIn("模型: gpt-4o [0.5x]", text)

    def test_tool_loop_skips_intermediate_and_decorates_final_with_response_model(self) -> None:
        from astrbot.api.provider import ProviderRequest

        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "local_wb/hy4flash [0.03x]",
            provider_config={"custom_extra_body": {"reasoning_effort": "high"}},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"hyphen_mode": "space", "show_bracket_suffix": False},
        )
        intermediate_result = types.SimpleNamespace(
            chain=[Plain("我先搜一下再答。")],
            is_llm_result=lambda: True,
        )
        final_result = types.SimpleNamespace(
            chain=[Plain("这是核准后的最终回答。")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=intermediate_result)

        async def run():
            await plugin.on_llm_request(
                event, ProviderRequest(model="hy4flash [0.03x]")
            )
            # Intermediate tool-call step arrives before on_llm_response.
            await plugin.on_decorating_result(event)
            self.assertEqual(intermediate_result.chain[-1].text, "我先搜一下再答。")

            # Final step triggers on_llm_response before decorating the final result.
            await plugin.on_llm_response(
                event,
                LLMResponse(
                    raw_completion=types.SimpleNamespace(model="hy4-flash")
                ),
            )
            event._result = final_result
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            final_result.chain[-1].text,
            "这是核准后的最终回答。\n\n模型: hy4 flash·high",
        )

    def test_does_not_mutate_shared_result_chain_or_plain_in_place(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_reasoning_effort": False},
        )
        original_plain = Plain("原始正文")
        shared_chain = [original_plain]
        result = types.SimpleNamespace(
            chain=shared_chain,
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="model-name")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(result.chain[-1].text, "原始正文\n\n模型: model-name")
        # Shared list and original Plain must remain untouched so conversation
        # history / LLMResponse.completion_text is never polluted.
        self.assertIsNot(result.chain, shared_chain)
        self.assertEqual(original_plain.text, "原始正文")
        self.assertEqual(len(shared_chain), 1)
        self.assertEqual(shared_chain[0].text, "原始正文")

    def test_trailing_duplicate_footer_is_not_appended_twice(self) -> None:
        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/model-name",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("正文内容\n\n模型: model-name")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)
        resp = LLMResponse(
            raw_completion=types.SimpleNamespace(model="model-name")
        )

        async def run():
            await plugin.on_llm_response(event, resp)
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(result.chain[-1].text, "正文内容\n\n模型: model-name")

    def test_on_llm_response_without_raw_completion_still_decorates_final(self) -> None:
        from astrbot.api.provider import ProviderRequest

        AstrMessageEvent, Plain, LLMResponse, Context, ModelFooterPlugin = (
            self._import_plugin()
        )
        provider = types.SimpleNamespace(
            get_model=lambda: "provider/fallback-model",
            provider_config={},
        )
        plugin = ModelFooterPlugin(
            Context(provider=provider),
            config={"show_reasoning_effort": False},
        )
        result = types.SimpleNamespace(
            chain=[Plain("最终回答")],
            is_llm_result=lambda: True,
        )
        event = AstrMessageEvent(result=result)

        async def run():
            await plugin.on_llm_request(event, ProviderRequest(model=""))
            await plugin.on_llm_response(event, LLMResponse(raw_completion=None))
            await plugin.on_decorating_result(event)

        asyncio.run(run())
        self.assertEqual(
            result.chain[-1].text,
            "最终回答\n\n模型: fallback-model",
        )


if __name__ == "__main__":
    unittest.main()
