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
    extract_model_from_raw_completion,
    extract_reasoning_effort_from_provider_config,
    extract_reasoning_effort_from_raw_completion,
    extract_trailing_bracket_suffix,
    normalize_model_name,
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


if __name__ == "__main__":
    unittest.main()
