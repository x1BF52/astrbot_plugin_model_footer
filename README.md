# astrbot_plugin_model_footer

一个轻量、规范的 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 插件：在 LLM 回复结束时自动另起一行附加当前回复使用的模型名称，默认**仅显示模型名并去除来源/渠道前缀**，并支持可选显示**推理强度（reasoning effort）**。

显示效果示例：

```text
这是大模型的回复正文内容。

模型: gpt-5·high
```

未配置推理强度或非推理模型时，会自动省略强度部分：

```text
这是大模型的回复正文内容。

模型: gpt-4o
```

路径前缀清洗示例：

- `provider/vendor/model-name` → `model-name`
- `openai/gpt-4o-mini` → `gpt-4o-mini`
- `openrouter/anthropic/claude-sonnet-4` → `claude-sonnet-4`

## 功能特性

- **自动换行隔离**：默认在正文与模型信息行之间保留空行（可配置为单换行），即使在 WebUI 中直接修改模板也不会与正文挤在同一行。
- **无上下文污染**：通过 `on_llm_request` / `on_llm_response` 捕获元数据，并在 `on_decorating_result`（`priority=-100`）阶段附加到最终发出消息尾部，不污染 LLM 对话历史。
- **自动去除来源前缀**：默认开启 `strip_source_prefix`，自动提取 `/` 分隔路径末尾的模型名，隐藏中转渠道或提供商前缀。
- **推理强度显示（可选）**：开启 `show_reasoning_effort` 后，默认以 `模型: {model}·{reasoning_effort}` 展示；无推理强度信息时自动省略 `·...`。
- **仅作用于 LLM 回复**：默认通过 `result.is_llm_result()` 过滤，不会给普通插件/内置指令的回复附加模型名。
- **零第三方依赖**：纯 Python 标准库 + AstrBot 运行时 API。

## 关于推理强度（reasoning effort）获取的说明

- **优先读取云端响应元数据**：若上游接口在响应体中返回了 `reasoning.effort`（如 OpenAI Responses API 或显式透传该字段的网关），插件会优先显示响应中的值。
- **回退读取本地提供商配置**：绝大多数常规接口（如 OpenAI Chat Completions、Anthropic Messages、Gemini 标准接口等）**不会**在响应中回传实际生效的推理强度。此时插件会回退读取 AstrBot 本地提供商配置中的 `custom_extra_body`、`model_config`、`gm_thinking_config`（Gemini）、`anth_thinking_config`（Anthropic）等字段。
- **回复没有显示推理强度意味着什么**：意味着上游响应未返回 `reasoning.effort`，**且** AstrBot 本地该提供商配置中未显式写入推理强度（或值为 `AUTO` / 空）。此时并非模型没有思考，而是请求未显式指定档位、由服务端按模型默认策略处理。
- **关于云端路由/降级**：如果上游中转或服务端在云端将请求中的高强度（例如 `xhigh`）静默路由或降级为其他档位（例如 `high`），且响应体未回传实际生效的 `reasoning.effort`，客户端本地**无法感知**云端降级结果，此时显示的仅为本地请求配置的强度。

## 安装方式

### 方式一：通过 AstrBot WebUI 安装（推荐）

1. 打开 AstrBot 管理后台 → **插件管理** → **安装插件**。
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
| `strip_source_prefix` | `bool` | `true` | 仅显示模型名，去除 `/` 分隔的来源前缀（如 `provider/vendor/model-name` → `model-name`） |
| `strip_tag_suffix` | `bool` | `false` | 是否去除 `:` 后的标签后缀（如 `model:tag` → `model`） |
| `strip_bracket_suffix` | `bool` | `false` | 是否去除末尾 `[...]` 或 `【...】` 倍率/备注后缀（默认关闭，开启后如 `model-name [0.5x]` → `model-name`） |
| `show_reasoning_effort` | `bool` | `true` | 是否显示推理强度（有值时自动以 `·推理强度` 附加，无值时自动省略） |
| `blank_line_before_footer` | `bool` | `true` | 模型信息行前空一行；关闭则仅单换行 |
| `footer_template` | `string` | `模型: {model}` | 尾部显示模板，支持 `{model}`、`{raw_model}`、`{reasoning_effort}` |
| `model_source` | `string` | `auto` | 模型名获取策略：`auto`（优先响应元数据并回退当前提供商）、`provider`（优先当前提供商）、`response`（仅响应元数据） |
| `only_llm_result` | `bool` | `true` | 仅对 LLM 生成的回复生效 |

## 指令说明

| 指令 | 权限 | 说明 |
| --- | --- | --- |
| `/modelfooter status` | 所有人 | 查看当前配置、本地推理强度配置及显示预览 |
| `/modelfooter on` | 管理员 | 开启回复尾部模型名称显示 |
| `/modelfooter off` | 管理员 | 关闭回复尾部模型名称显示 |
| `/modelfooter strip on\|off` | 管理员 | 开启/关闭去除来源前缀 |
| `/modelfooter bracket on\|off` | 管理员 | 开启/关闭去除方括号倍率/备注后缀 |
| `/modelfooter effort on\|off` | 管理员 | 开启/关闭推理强度显示 |

## 注意事项

- 若在 AstrBot 中开启了**流式输出（Streaming）**，AstrBot 的 `on_decorating_result` 钩子无法修改已流式发出的消息片段，这是框架本身的机制限制。

## 开发与测试

```bash
python -m unittest discover -s tests -v
```

## License

[MIT](./LICENSE)
