# 10 Frontend

Status: Accepted
Last Updated: 2026-07-03
Owner: KnowFlow

## 职责

Frontend v1 只实现 Ask 页面 MVP 和 Phoenix 外链入口。

不实现 Trace viewer、Evaluation 页面、Experiment dashboard 或 Ask 历史页。

支持双模式问答展示：
- RuntimeRAG：单线检索结果 + citations
- AgenticRAG：迭代研究结果 + sources + unanswerable

## Ask 页面

Ask 页面采用单栏工作台布局，只服务一次问答请求与结果查看，不表现为多轮聊天产品。

页面结构：

```text
Top Bar
  KnowFlow
  模式切换（RAG / Agentic）
  Phoenix 外链

Main Content（桌面端最大宽度约 880px）
  Question Composer
    模式选择器（runtime_rag / agentic_rag）
    问题输入框
    提问按钮

  Request Status Row
    当前模式
    请求状态 + 阶段
    total tokens
    latency
    Phoenix trace 外链（收到 trace 事件后显示）

  Answer Section
    最终答案

  Unanswerable Section（仅 AgenticRAG + 存在无法回答内容时）
    无法回答的部分及原因

  Sources Section（仅 AgenticRAG + 存在 sources 时）
    来源原文列表

  Citations Section（仅 RuntimeRAG + 存在 citations 时）
    引用来源列表
```

布局规则：

- 首屏直接展示提问输入区，不增加欢迎页、功能宣传区或示例问题卡片。
- 不增加侧栏、对话历史列表、聊天气泡或 Evaluation 内嵌区域。
- 提问输入区、模式选择器、状态行、答案区、引用区按用户阅读顺序纵向排列。
- 结果尚未返回时为答案区预留稳定空间，避免 SSE 更新导致明显布局跳动。

## 组件

### Top Bar

- 左侧展示产品名 `KnowFlow`。
- 右侧提供跳转 Phoenix 首页的文本按钮或外链图标按钮。
- 顶栏不承担页面导航、账号菜单或知识库切换。

### Question Composer

- 包含模式选择器：`runtime_rag`（单线检索）和 `agentic_rag`（Agent 研究），通过 radio 或 segmented control 切换。
- 使用带可见 label 的多行输入框。
- 支持输入较长问题，默认高度约 3 至 5 行。
- 使用明确的主操作按钮”提问”。
- 请求执行中禁用提交按钮和模式切换，避免重复创建 Ask request。
- 输入为空时不得提交。

### Request Status Row

展示当前模式、整体 `request_status` 与当前 `stage`。

RuntimeRAG 阶段：

```text
queued → retrieving → selecting_context → building_prompt → generating
```

AgenticRAG 阶段：

```text
queued → researching → synthesizing
```

- `researching` 阶段可能持续较长时间（多轮 tool calling），使用 spinner 或动画指示。
- `request_status = running` 时使用阶段文字和轻量进度指示。
- 完成后展示 `total_tokens` 与 `latency`。
- 收到 SSE `trace` 事件后显示”在 Phoenix 中查看 Trace”链接。
- `request_status = failed` 时在状态行附近展示错误信息和失败 `stage`，并允许用户修改问题后重新提交。

### Answer Section

- 回答正文采用适合长文本阅读的排版，不使用消息气泡。
- 支持段落与列表内容展示。
- RuntimeRAG：对 `partial_evidence` 和 `no_evidence` 使用文本状态标识。
- AgenticRAG：展示 `answerable` 段落内容，无 `response_type` 状态标识。

### Unanswerable Section（新增）

- 仅在 `mode = agentic_rag` 且 `unanswerable` 不为空时展示。
- 使用与 Answer Section 区分开的视觉样式（如浅橙色/黄色背景边框）。
- 标题：”无法回答的部分”。
- 内容以段落文本展示，保留 agent 输出的原因说明。

### Sources Section（新增）

- 仅在 `mode = agentic_rag` 且 `sources` 不为空时展示。
- 与 RuntimeRAG 的 Citations Section 使用相同的列表展示风格，但使用”参考来源”作为标题。
- 每条 source 是原始 chunk 文本，按返回顺序纵向展示。
- 不再重复展示 agent answer 中已写出的推理内容。

### Citations Section

- RuntimeRAG 模式下，citations 按后端返回顺序纵向展示。
- 每条 citation 是独立引用条目，不嵌套到答案正文中。
- 默认展示标题和 quote 全文。
- 引用内容允许换行，不能以固定高度截断 v1 所需的完整依据。

## 模式切换行为

- 用户可在 `Question Composer` 中选择模式。
- 切换模式时不清空已输入的问题文本。
- 正在执行请求时（`request_status = running`），模式选择器禁用。
- 请求完成后，模式选择器恢复可用。
- AgenticRAG 模式下的结果（answer + unanswerable + sources）与 RuntimeRAG 模式下的结果（answer + citations）在相同的 Answer / Sources 区域展示，不使用完全不同的布局。

## 响应展示

### RuntimeRAG

`grounded_answer`：
- 展示 final answer。
- 展示 citations。
- 状态标识为”已有依据”。

`partial_evidence`：
- 展示后端生成的 final answer。
- 展示 final answer 中实际拼接的 `display_context` 对应 citations。
- 状态标识为”依据不足，仅供参考”。

`no_evidence`：
- 展示固定 no evidence 文案。
- 不展示 citations。
- 状态标识为”无可用依据”。

### AgenticRAG

- 总是展示 `answer`（对应 agent 输出的 `<answerable>` 内容）。
- 当 `unanswerable` 不为空时展示 Unanswerable Section，标题为”无法回答的部分”。
- 当 `sources` 不为空时展示 Sources Section，标题为”参考来源”。
- 不展示 RuntimeRAG 的 `response_type` 状态标识。

## Citation / Source 展示

RuntimeRAG Citation 最小展示：

```text
[1] title
    quote
```

AgenticRAG Source 最小展示：

```text
[1] 原文片段原文片段原文...
    ...
```

## 视觉规范

- 风格：克制的企业内部工具界面，以信息可读性和操作效率为主。
- 背景：浅灰页面背景，内容区使用白色或无边框的正文布局。
- 主色：蓝色只用于提问按钮、键盘 focus ring 和可点击链接。
- Unanswerable Section：浅橙色/黄色背景（`#fff8e1`），边框色 `#ffc107`，与错误信息区分开。
- 文本：深色正文，次要 metadata 使用对比度充足的灰色。
- 字体：无衬线字体，正文最小 `16px`，答案正文行高建议 `1.6`。
- 边界：输入框、引用条目与状态区域使用轻量边框分隔，不添加装饰性阴影或渐变。
- 图标：需要图标时使用 Lucide icons；图标按钮必须有 tooltip 或 `aria-label`。

## 响应式

- 桌面端：主内容居中，最大宽度约 `880px`。
- 移动端：页面保持单列；顶栏、输入区、状态行和引用内容均不得产生横向滚动。
- 小屏状态行允许分行排列，Trace 链接移到指标下方。
- 交互控件最小触控区域为 `44px`。

## 可访问性与交互状态

- 输入框必须有可见 label。
- 所有按钮和链接必须支持键盘聚焦，并显示明显 focus ring。
- 运行状态变化应使用可被辅助技术感知的 live region。
- 请求中提交按钮显示 loading 状态并禁用。
- 错误信息与状态文本同时出现，不以颜色作为唯一提示方式。
- 动画仅使用轻量颜色或透明度过渡，并尊重 `prefers-reduced-motion`。

## Phoenix 外链

- 全局入口可以跳转 `phoenix.endpoint`。
- Ask 页面收到 SSE trace 事件后显示”在 Phoenix 中查看 Trace”。
- 不使用 iframe 嵌入 Phoenix。
- 前端不直接依赖 Phoenix SDK。
