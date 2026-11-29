# astrbot_plugin_model_footer

一个轻量、规范的 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 插件：在 LLM 回复结束时自动附加当前回复所使用的模型名称，默认**仅显示模型名并自动去除来源/渠道前缀**。

例如：

- `mp/ai-studio/gemini-4-hydrogen` -> `gemini-4-hydrogen`
- `openai/gpt-4o-mini` -> `gpt-4o-mini`
- `openrouter/anthropic/claude-3.7-sonnet` -> `claude-3.7-sonnet`

## 功能特性

- **无上下文污染**：通过 `on_llm_response` / `on_llm_request` 记录本次回复的模型信息，并在 `on_decorating_result`（低优先级 `priority=-100`）阶段附加到最终消息尾部，不污染 LLM 对话历史。
- **自动去除来源前缀**：默认开启 `strip_source_prefix`，自动提取路径末尾的模型名，隐藏中转渠道或提供商前缀。
- **多来源兼容**：支持 OpenAI / Anthropic / Google GenAI 等原始响应字段，并自动回退到请求参数或当前会话配置的提供商模型名。
- **仅作用于 LLM 回复**：默认通过 `result.is_llm_result()` 过滤，不会给普通插件/内置指令的回复附加模型名。
- **高度可配置**：支持自定义尾部模板（`{model}` / `{raw_model}`）、是否去除冒号标签后缀（如 `:14b` / `:free`）、模型来源策略以及快捷管理指令。
- **零第三方依赖**：纯 Python 标准库 + AstrBot 运行时 API。

## 安装方式

### 方式一：通过 AstrBot WebUI 安装（推荐）

1. 打开 AstrBot 管理后台 -> **插件管理** -> **安装插件**。
2. 输入本仓库地址：
   ```text
   https://github.com/x1BF52/astrbot_plugin_model_footer
   ```
3. 安装并启用插件即可。

### 方式二：手动克隆安装

```bash
cd <AstrBot目录>/data/plugins
git clone https://github.com/x1BF52/astrbot_plugin_model_footer.git
```

随后重启 AstrBot 或在管理后台重载插件。

## 配置说明

可在 AstrBot WebUI 插件配置面板中直接修改（对应 `_conf_schema.json`）：

| 配置项 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `enabled` | `bool` | `true` | 是否启用回复尾部模型名称显示 |
| `strip_source_prefix` | `bool` | `true` | 仅显示模型名，去除 `/` 分隔的来源前缀（如 `mp/ai-studio/gemini-4-hydrogen` -> `gemini-4-hydrogen`） |
| `strip_tag_suffix` | `bool` | `false` | 是否去除 `:` 后的标签后缀（如 `qwen2.5:14b` -> `qwen2.5`） |
| `footer_template` | `string` | `\n\nModel: {model}` | 回复尾部模板，支持 `{model}`（处理后的模型名）和 `{raw_model}`（原始模型名） |
| `model_source` | `string` | `auto` | 模型名获取策略：`auto`（自动，优先响应元数据并回退当前提供商）、`provider`（优先当前提供商）、`response`（仅响应元数据） |
| `only_llm_result` | `bool` | `true` | 仅对 LLM 生成的回复生效 |

## 指令说明

| 指令 | 权限 | 说明 |
| --- | --- | --- |
| `/modelfooter status` | 所有人 | 查看当前插件配置及当前会话的模型显示效果预览 |
| `/modelfooter on` | 管理员 | 开启回复尾部模型名称显示 |
| `/modelfooter off` | 管理员 | 关闭回复尾部模型名称显示 |
| `/modelfooter strip on` | 管理员 | 开启去除来源前缀（仅显示模型名） |
| `/modelfooter strip off` | 管理员 | 关闭去除来源前缀（显示原始完整模型名） |

## 注意事项

- 若在 AstrBot 中开启了**流式输出（Streaming）**，AstrBot 的 `on_decorating_result` 钩子无法修改已流式发出的消息片段，这是框架本身的机制限制。

## 开发与测试

```bash
python -m unittest discover -s tests -v
```

## License

[MIT](./LICENSE)
