# Changelog

## v1.5.1

- 修复多轮工具调用场景下尾部模型名泄漏进对话历史的问题：`on_decorating_result` 改为浅拷贝 `result.chain` 并创建新的 `Plain` 组件替换末尾文本，不再原地修改共享的 `Plain` 对象或消息链列表，彻底避免污染 `LLMResponse.completion_text` 与数据库历史记录（防止模型自我模仿输出重复签名）。
- 优化多轮工具调用装饰时机：以 `on_llm_request` / `on_llm_response` 为界，自动跳过工具调用前的中间过渡回复，仅在最终正式回复追加模型名，同时避免首轮因未收到上游响应而回退到请求名导致的模型名/连字符格式不一致。
- 将防重复装饰标记改为绑定在每次产生的 `result` 对象自身，不再因同事件多次产出结果而跳过后续最终回复；并增加尾部防重复兜底检查。

## v1.5.0

- 将原有的 `strip_bracket_suffix` 与 `preserve_configured_suffix` 两个互相容易混淆的开关合并为单一正向开关 `show_bracket_suffix`（默认开启）：开启时保留末尾 `[...]` / `【...】` 倍率/备注，上游响应未返回备注时自动从提供商配置补回；关闭时统一隐藏。保留对旧配置键 `strip_bracket_suffix` 的兼容回退。
- 补回倍率/备注后缀时，若提供商 `model` 字段未带备注，进一步回退检查提供商 `id`（兼容把 `[0.5x]` 写在提供商 ID 里的配置习惯）。
- 全面精简 `_conf_schema.json` 设置项描述与提示文案，并按常用程度重新排序，改善 WebUI 配置面板可读性。
- 同步简化 `/modelfooter status` 状态项，使预览逻辑与实际运行行为保持一致；`/modelfooter bracket on|off`（及兼容别名 `/modelfooter suffix on|off`）统一控制 `show_bracket_suffix`。

## v1.4.1

- 修复 `strip_tag_suffix=True` 与 `strip_bracket_suffix=False` 同时生效时，冒号截断会连带删除末尾 `[...]` / `【...】` 备注的问题；统一抽取 `_split_trailing_bracket_suffix()`，先分离备注再处理主体。
- 修复 `/modelfooter connector " / " ` 引号后带有尾随空格时外层引号剥离失效的问题。
- 优化 `render_footer()`：改为单次正则替换占位符（防止变量值触发二次替换）；无推理强度时同时清理内联分隔符尾巴（如 `模型: {model} - {reasoning_effort}`、`模型: {model} - {effort_connector}{reasoning_effort}` → `模型: model-name`）。
- 优化 `on_llm_request()`：每次发起新请求前清空上轮响应缓存，避免重试、回退或多轮工具调用时混入上一轮的模型名或推理强度。
- 优化 `cmd_status()`：仅在 `auto` 模式且未开启「保留配置倍率备注」/「去除方括号后缀」时显示补回提示，避免与已开启的状态矛盾。
- 修复全连字符模型名在 `hyphen_mode="remove"` 下被清空的问题，保留原名兜底。
- 优化消息链尾部追加逻辑：清理尾随纯空白 `Plain` 组件；非文本组件（如图片）结尾时不再附加多余前导空行。
- 精简 `_toggle_config()` 与 `on`/`off` 命令实现，`preserve_configured_suffix` 改用 `extract_trailing_bracket_suffix()` 一致判断。

## v1.4.0

- 新增 `hyphen_mode`（`keep` / `remove` / `space`，默认 `keep`）：控制模型名主体中连字符 `-` 的显示，可原样保留、直接删除或替换为空格。实现上先分离末尾 `[...]` / `【...】` 备注，只改写主体，因此备注内的连字符、`preserve_configured_suffix` 补回的备注以及 `{raw_model}` 都不受影响。新增指令 `/modelfooter hyphen keep|remove|space`。
- 新增 `effort_connector`（默认 `·`）：自定义模型名与推理强度之间的连接符，留空即紧挨显示。新增指令 `/modelfooter connector <文本|none|space|"文本">`，支持引号包裹以保留前后空格。
- 与 `footer_template` 合并：新增 `{effort_connector}` 与 `{reasoning_effort_part}`（连接符 + 强度）两个占位符；模板含任一强度占位符时按模板位置渲染且不再自动追加，避免强度重复。消除了「默认追加的 `·` 硬编码、模板又写死连接符」造成的配置语义冲突；`/modelfooter status` 会检测并提示「模板写死连接符导致配置不生效」的情况。
- 修复关闭强度显示时模板留下空包装的问题：自动清理仅含强度占位符的 `()` / `[]` / `【】`，并去掉尾部多余空白。
- 统一 `render_footer()` 的占位符解析（新增 `\r\n` 归一化、连接符类型防护），`cmd_status` 预览同步反映连字符与连接符配置。
- 补充连字符三态、备注豁免、占位符优先级、空包装清理、命令注册与端到端渲染测试。

## v1.3.0

- 新增 `preserve_configured_suffix`（默认关闭）与管理指令 `/modelfooter suffix on|off`：当 `auto` / `response` 模式采用的上游响应名不含倍率备注时，可自动把配置名末尾的 `[...]` / `【...】` 备注补回显示名。这修正了「上游返回规范化模型名导致配置里的倍率备注看起来被删除」的根因。
- 显式跳过流式输出（`STREAMING_RESULT` / `STREAMING_FINISH`），避免对已发出的流式消息做无效装饰。
- 规范化模板前导换行：`blank_line_before_footer` 现在对「模板自带 `\n`」的情况同样生效，不再被忽略。
- 修复 `level="AUTO"` 且 `effort` 有值时推理强度漏检的问题。
- 修复 `strip_tag_suffix` 会误伤 `[备注: xxx]` 中冒号的问题，改为只截断括号外最后一个冒号。
- 简化 `render_footer()`：移除冗余的 `show_reasoning_effort` 参数；缓存单次装饰中的 provider 查询；抽取命令开关公共逻辑，减少重复代码。
- 补齐 `CHANGELOG.md`、`__init__.py`、`short_desc` 与 `astrbot_version` 元数据（消除 AstrBot 的 `has no changelog file` 警告）。
- 重构单元测试的 AstrBot stub 为 `patch.dict` 上下文，避免污染全局 `sys.modules`；补充倍率备注、流式跳过、模板换行、括号备注等测试。

## v1.2.0

- 新增 `strip_bracket_suffix`（默认关闭）与 `/modelfooter bracket on|off`：控制是否去除模型名末尾的 `[...]` / `【...】` 倍率或备注。
- 推理强度读取支持 AstrBot 原生 `gm_thinking_config.level` / `anth_thinking_config.effort`。
- 路径拆分改为忽略方括号内的 `/`，避免误切分备注。

## v1.1.0

- 模型信息行强制另起一行，新增 `blank_line_before_footer`。
- 新增推理强度显示（`show_reasoning_effort`）与 `·{effort}` 自动追加。
- 默认模板改为 `模型: {model}`；设置项示例改为通用名称。

## v1.0.0

- 初始版本：在 LLM 回复末尾附加模型名称，默认去除来源/渠道前缀。
