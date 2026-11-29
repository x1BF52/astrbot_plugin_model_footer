# astrbot_plugin_model_footer

一个轻量、规范的 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 插件：在 LLM 回复结束时自动另起一行附加当前回复使用的模型名称，默认**仅显示模型名并去除来源/渠道前缀**，并支持可选显示**推理强度（reasoning effort）**、**倍率备注**，以及自定义**模型名连字符**与**模型名 / 推理强度连接符**。

显示效果示例：

```text
这是大模型的回复正文内容。

模型: model-name·high
```

未配置推理强度或非推理模型时，会自动省略强度部分：

```text
这是大模型的回复正文内容。

模型: model-name
```

连接符可自定义，例如把 `·` 换成 ` / `：

```text
这是大模型的回复正文内容。

模型: model-name / high
```

路径前缀清洗示例：

- `provider/vendor/model-name` → `model-name`
- `openai/gpt-4o-mini` → `gpt-4o-mini`
- `openrouter/anthropic/claude-sonnet-4` → `claude-sonnet-4`

## 功能特性

- **自动换行隔离**：默认在正文与模型信息行之间保留空行（可配置为单换行）。模板里不需要手写 `\n`，插件会统一规范化前导换行，不会与正文挤在同一行。
- **无上下文污染**：通过 `on_llm_request` / `on_llm_response` 捕获元数据，并在 `on_decorating_result`（`priority=-100`）阶段附加到最终发出消息尾部，不污染 LLM 对话历史。
- **自动去除来源前缀**：默认开启 `strip_source_prefix`，自动提取 `/` 分隔路径末尾的模型名，隐藏中转渠道或提供商前缀。
- **倍率备注可控**：`strip_bracket_suffix` 控制是否去除末尾 `[...]` / `【...】` 备注；`preserve_configured_suffix` 可在上游响应名不含备注时把配置名里的备注补回。
- **连字符显示可控**：`hyphen_mode` 可保留、删除模型名主体里的 `-`，或替换为空格；末尾备注内的连字符不受影响。
- **强度连接符可自定义**：`effort_connector` 控制模型名与推理强度之间的连接符，留空即紧挨显示；也可通过模板占位符精确控制位置。
- **推理强度显示（可选）**：开启 `show_reasoning_effort` 后，默认以 `模型: {model}·{reasoning_effort}` 展示；无推理强度信息时自动省略，并清理模板里因此产生的空括号。
- **仅作用于 LLM 回复**：默认通过 `result.is_llm_result()` 过滤，并显式跳过流式输出，不会给普通指令回复附加模型名。
- **零第三方依赖**：纯 Python 标准库 + AstrBot 运行时 API。

## 关于推理强度（reasoning effort）获取的说明

- **优先读取云端响应元数据**：若上游接口在响应体中返回了 `reasoning.effort`（如 OpenAI Responses API 或显式透传该字段的网关），插件会优先显示响应中的值。
- **回退读取本地提供商配置**：绝大多数常规接口（如 OpenAI Chat Completions、Anthropic Messages、Gemini 标准接口等）**不会**在响应中回传实际生效的推理强度。此时插件会回退读取 AstrBot 本地提供商配置中的 `custom_extra_body`、`model_config`、`gm_thinking_config`（Gemini）、`anth_thinking_config`（Anthropic）等字段。
- **回复没有显示推理强度意味着什么**：意味着上游响应未返回 `reasoning.effort`，**且** AstrBot 本地该提供商配置中未显式写入推理强度（或值为 `AUTO` / 空）。此时并非模型没有思考，而是请求未显式指定档位、由服务端按模型默认策略处理。
- **关于云端路由/降级**：如果上游中转或服务端在云端将请求中的高强度（例如 `xhigh`）静默路由或降级为其他档位（例如 `high`），且响应体未回传实际生效的 `reasoning.effort`，客户端本地**无法感知**云端降级结果，此时显示的仅为本地请求配置的强度。

## 模型名来源与倍率备注

默认 `model_source=auto` 会**优先采用上游响应里的 `model` 字段**，因为它更贴近实际生成回复的模型。但很多中转/聚合服务返回的是规范化后的模型 ID，不含你在 AstrBot 配置里写的倍率或活动备注，例如：

| 配置名 | 上游响应名 | 默认显示 |
| --- | --- | --- |
| `provider/model-free [0x · 限时免费]` | `model-free` | `model-free` |
| `provider/model-flash [0.08x]` | `model-flash` | `model-flash` |

这不是插件把备注删掉了，而是响应名本身没有备注。可用以下任一方式保留：

1. 把 `model_source` 设为 `provider`（优先当前提供商配置名）；
2. 或开启 `preserve_configured_suffix`（默认关闭）：当采用的响应名不含 `[...]` / `【...】` 而配置名末尾有时，自动补回，例如 `model-flash [0.08x]`。

`strip_bracket_suffix`（默认关闭）则相反：开启后会主动去除末尾备注。两个开关同时开启时，以「去除」为准。

## 模型名连字符与强度连接符

### 连字符三种显示方式

`hyphen_mode` 只作用于**模型名主体**，末尾 `[...]` / `【...】` 备注会先被分离，因此备注里的连字符不会被改写；`preserve_configured_suffix` 后续补回的备注同样保持原样。以 `model-name-1.2-lite` 为例：

| `hyphen_mode` | 显示结果 |
| --- | --- |
| `keep`（默认） | `model-name-1.2-lite` |
| `remove` | `modelname1.2lite` |
| `space` | `model name 1.2 lite` |

可在 WebUI 配置，也可用 `/modelfooter hyphen keep|remove|space` 调整。带备注时：`model-name-flash [0.08x]` 在 `remove` 下显示为 `modelnameflash [0.08x]`。

### 连接符配置与模板合并

`effort_connector` 默认 `·`，可设为任意文本（含空格），留空表示模型名与强度紧挨显示。可用 `/modelfooter connector <连接符|none|space|"文本">` 修改；`none` = 空、`space` = 单个空格，引号包裹可保留前后空格。

它和 `footer_template` 的关系（**已做合并，不再是两套逻辑**）：

| 模板写法 | 效果（连接符 `·`，强度 `high`） | `effort_connector` 是否生效 |
| --- | --- | --- |
| `模型: {model}`（默认） | `模型: model-name·high` | ✅ 自动追加 |
| `模型: {model}{reasoning_effort_part}` | `模型: model-name·high` | ✅ 位置可控 |
| `模型: {model}{effort_connector}{reasoning_effort}` | `模型: model-name·high` | ✅ 位置可控 |
| `模型: {model} - {reasoning_effort}` | `模型: model-name - high` | ❌ 模板写死了 `-` |

**冲突点**：最后一种写法里连接符是模板硬编码的，改 `effort_connector` 不会生效；模板里一旦出现任何强度占位符，插件就按模板位置渲染、不再自动追加，避免重复出现强度。若想让连接符可配置，请改用 `{reasoning_effort_part}` 或 `{effort_connector}{reasoning_effort}`。`/modelfooter status` 会检测这种写法并给出提示。

关闭 `show_reasoning_effort`（或本轮没有强度值）时，所有强度占位符会被清空，仅含占位符的空包装（如 `({reasoning_effort})`、`[{reasoning_effort_part}]`）以及末尾的内联分隔符（如 `模型: {model} - {reasoning_effort}`）也会一并清理，不会留下 `模型: model-name ()` 或 `模型: model-name -` 这种残留。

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
| `strip_tag_suffix` | `bool` | `false` | 是否去除括号外最后一个 `:` 后的标签后缀（如 `model:tag` → `model`） |
| `strip_bracket_suffix` | `bool` | `false` | 是否去除末尾 `[...]` 或 `【...】` 倍率/备注后缀 |
| `preserve_configured_suffix` | `bool` | `false` | 上游响应名不含备注时，是否把配置名末尾的倍率/备注补回 |
| `hyphen_mode` | `string` | `keep` | `keep`（原样）/ `remove`（删除 `-`）/ `space`（替换为空格），仅作用于模型名主体 |
| `effort_connector` | `string` | `·` | 模型名与推理强度之间的连接符，留空表示紧挨显示 |
| `show_reasoning_effort` | `bool` | `true` | 是否显示推理强度（有值时按模板/连接符附加，无值时自动省略） |
| `blank_line_before_footer` | `bool` | `true` | 模型信息行前空一行；关闭则仅单换行 |
| `footer_template` | `string` | `模型: {model}` | 尾部显示模板，占位符见下表 |
| `model_source` | `string` | `auto` | `auto`（优先响应元数据）、`provider`（优先当前提供商配置名）、`response`（仅响应元数据） |
| `only_llm_result` | `bool` | `true` | 仅对 LLM 生成的回复生效 |

模板占位符：

| 占位符 | 含义 |
| --- | --- |
| `{model}` | 处理后的显示名（受来源前缀、标签、备注、连字符等开关影响） |
| `{raw_model}` | 本次采用的原始模型名（可能是上游响应名，也可能是配置名，**不做连字符处理**） |
| `{reasoning_effort}` | 推理强度值本身（`high` 等），不含连接符 |
| `{effort_connector}` | 配置的 `effort_connector` 值 |
| `{reasoning_effort_part}` | 连接符 + 强度（如 `·high`），无强度时为空 |

模板未写任何强度占位符且开启强度显示时，会在末尾自动追加 `{reasoning_effort_part}`；写了则以模板位置为准，不再追加。

## 指令说明

| 指令 | 权限 | 说明 |
| --- | --- | --- |
| `/modelfooter status` | 所有人 | 查看当前配置、本地推理强度配置及显示预览（含冲突提示） |
| `/modelfooter on` | 管理员 | 开启回复尾部模型名称显示 |
| `/modelfooter off` | 管理员 | 关闭回复尾部模型名称显示 |
| `/modelfooter strip on\|off` | 管理员 | 开启/关闭去除来源前缀 |
| `/modelfooter bracket on\|off` | 管理员 | 开启/关闭去除方括号倍率/备注后缀 |
| `/modelfooter suffix on\|off` | 管理员 | 开启/关闭保留配置名中的倍率备注 |
| `/modelfooter hyphen keep\|remove\|space` | 管理员 | 设置模型名连字符显示方式 |
| `/modelfooter connector <文本\|none\|space\|"文本">` | 管理员 | 设置模型名与推理强度连接符 |
| `/modelfooter effort on\|off` | 管理员 | 开启/关闭推理强度显示 |

## 注意事项

- 若在 AstrBot 中开启了**流式输出（Streaming）**，AstrBot 的 `on_decorating_result` 钩子无法修改已流式发出的消息片段，这是框架本身的机制限制；插件已显式跳过 `STREAMING_RESULT` / `STREAMING_FINISH`，不会做无效装饰。
- `hyphen_mode` 只改写显示用的 `{model}`，`{raw_model}` 始终保持原样，方便排查上游返回名；末尾 `[...]` / `【...】` 备注也会先分离，不会被改写。极端输入（模型名全由 `-` 组成）在 `remove` / `space` 模式下会保留原名，避免模型名被清空。
- 如果模板里额外写了说明文字包围强度占位符（如 `(强度: {reasoning_effort})`），关闭强度显示后括号内的文字仍会保留；需要完全消失时请改用 `{reasoning_effort_part}` 且不带额外文字。
- 消息链以纯文本结尾时按 `blank_line_before_footer` 处理；以非文本组件（如图片）结尾时会追加一个不带前导空行的独立文本组件，避免部分平台出现多余空行。尾随的纯空白文本组件会先被清理。

## 开发与测试

```bash
python -m unittest discover -s tests -v
```

变更记录见 [CHANGELOG.md](./CHANGELOG.md)。

## License

[MIT](./LICENSE)
