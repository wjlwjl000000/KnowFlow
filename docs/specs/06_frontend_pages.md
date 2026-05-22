# 前端页面

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 v1 Vue 前端信息架构、页面布局、核心组件和交互规则。

## 当前决策

前端基线技术栈：Vue。

前端体验定位为企业级 RAG 评估工作台，而不是通用聊天产品或营销页。

设计目标：

- 让员工能快速获得带引用的制度和流程答案。
- 让平台开发者和知识治理用户能同时查看答案、检索过程、权威排序和上下文构建。
- 让评估结果、成本和配置差异可以被快速比较。
- 保持界面克制、数据密集、可扫描、可追踪。

## 视觉设计系统

v1 使用浅色优先的 Minimal / Swiss dashboard 风格。

颜色：

| 用途 | 色值 | 说明 |
|---|---|---|
| 页面背景 | `#F8FAFC` | 主背景。 |
| 主文本 | `#1E293B` | 正文和标题。 |
| 次级文本 | `#475569` | 辅助说明、表格次级字段。 |
| 边框 | `#CBD5E1` | 面板、表格和分隔线。 |
| 主操作 | `#2563EB` | 运行、提交、查看详情等主要操作。 |
| 成功 | `#047857` | completed、grounded_answer。 |
| 警告 | `#B45309` | partial_evidence、running。 |
| 错误 | `#B91C1C` | failed、cannot_execute。 |
| 中性 | `#64748B` | no_evidence、disabled。 |

字体：

- 正文建议使用 `Fira Sans` 或同类清晰无衬线字体。
- Trace、chunk id、config、score、token usage 建议使用 `Fira Code` 或等宽字体。

布局原则：

- 使用左侧主导航、顶部上下文栏、主工作区。
- 页面不使用 hero、营销式大标题或装饰性渐变背景。
- 面板用于工具区、结果区、Trace、表格和图表，不做嵌套卡片。
- 页面应优先支持 1440px、1024px、768px 和 375px 宽度。
- 1024px 及以上可使用多栏布局；低于 1024px 时应改为单列或上下分区，避免横向滚动。
- 768px 及以下 Trace Inspector 不再固定在右侧，应移动到主内容下方或作为可访问 tab 区展示。

## 页面结构

```text
App Shell
  - Side Navigation
  - Top Context Bar
  - Main Workspace

Ask
  - Input Panel
  - Answer Panel
  - Trace Inspector

Evaluate
  - Run Evaluation
  - Runs
  - Run Detail
  - Case Detail
  - Optimization
      - Weight Controls
      - Metrics Comparison Table
      - Cost-Performance Pareto Chart
```

## 全局框架

App Shell 包含：

- `SideNav`：一级导航，包含 Ask 和 Evaluate。
- `TopContextBar`：显示当前页面标题、当前 dataset / run / case 的上下文摘要。
- `MainWorkspace`：页面主体区域。

导航规则：

- Ask 和 Evaluate 是一级入口。
- Evaluate 内部使用二级 tab：`Run Evaluation`、`Runs`、`Optimization`。
- Run Detail 从 Runs 表格进入。
- Case Detail 从 Run Detail 的 case 列表进入。
- Case Detail 应保留返回 Run Detail 的入口。
- v1 不嵌入 Phoenix UI，也不把 Phoenix 作为 Evaluation 主页面。Phoenix / OpenInference 仅作为后端可选观测集成；前端仍以 KnowFlow 自有 Evaluation 信息架构为准。

## Ask

Ask 用于模拟员工问答入口。

布局：

```text
Input Panel | Answer Panel | Trace Inspector
```

在桌面端使用三栏布局：

- 左栏：输入和运行上下文。
- 中栏：答案和引用。
- 右栏：Trace Inspector。

在窄屏下改为单列：

1. Input Panel
2. Answer Panel
3. Trace Inspector

响应式规则：

- 1440px 及以上优先使用三栏布局。
- 1024px 到 1439px 可压缩左栏宽度，但 Trace Inspector 仍应可完整阅读。
- 768px 到 1023px 改为两段布局：Input Panel 在上方，Answer Panel 与 Trace Inspector 分区展示。
- 低于 768px 改为单列，Trace Inspector 位于 Answer Panel 下方，并保持 tab 键盘可达。
- 任一断点都不得出现正文、按钮或表格列互相遮挡。

控件：

- 问题输入框
- 用户角色选择
- 提交按钮

输入规则：

- 问题输入框必须有明确 label。
- 用户角色选择使用 select 或 segmented control，选项必须来自 [配置管理](08_configuration_management.md) 的角色注册表。
- 提交按钮在创建 Ask run 和 Trace 轮询期间 disabled，并显示 loading 状态。
- 错误消息显示在输入区附近，并使用可被辅助技术读取的错误区域。
- 表单提交成功后，前端获得 `trace_id` 和 `status = running`，并通过 `GET /api/traces/{trace_id}` 轮询。
- 轮询在 Trace 进入 `completed` 或 `failed` 后停止。

结果：

- `response_type`
- 回答正文
- 引用卡片
- `partial_evidence` 场景下的相关 chunk
- Trace Inspector

Answer Panel 规则：

- `response_type` 使用文字标签和颜色共同表达，不能只依赖颜色。
- 回答正文放在结果区主位置。
- 引用卡片显示 `title`、`section_path`、`doc_id` 和引用片段。
- `partial_evidence` 的相关 chunk 应与正式引用分区展示。
- `no_evidence` 不显示空引用列表，应显示当前知识库无匹配内容。
- `cannot_execute` 应突出不能执行的原因和可替代动作。
- `no_evidence`、`partial_evidence` 和 `cannot_execute` 都是合法 `AnswerOutput.response_type`，不得渲染为 API error。
- API error 必须显示在独立错误区域，不得伪装成答案卡片或 `no_evidence`。
- API error 区域应展示可读错误摘要；如果响应包含 `trace_id`，应提供复制入口。
- `completed` Trace 的 `answer_output` 用于渲染 Answer Panel。`running` Trace 不渲染假答案，Answer Panel 保持 loading 或 pending 状态。
- `failed` Trace 显示失败摘要和 Trace Inspector，不渲染为 `no_evidence`。

Trace Inspector 在桌面端展示在右侧，不默认折叠为一个大面板。低于 768px 时进入 Answer Panel 下方或可访问 tab 区。它包含四个 tab：

- Retrieval candidates
- Authority ranking
- Context building
- Generation output

Trace Inspector 规则：

- 每个 Trace 阶段必须有状态：`not_started`、`running`、`completed` 或 `failed`。
- 阶段状态来自后端 `Trace.stage_statuses`，不得由前端仅凭字段是否存在自行猜测。
- `not_started` 阶段显示“该阶段未开始”；`running` 阶段显示 loading skeleton；`failed` 阶段显示失败摘要。
- 失败 Trace 必须展示 `failed_stage`、`error.type`、`error.message` 和 `error.retryable`，并避免让整页崩溃。
- Retrieval tab 展示 `chunk_id`、`doc_id`、`title`、`keyword_score`、`vector_score`、`retrieval_score`。
- Retrieval tab 同时展示 `access_filter.user_role`、`access_filter.access_filter_applied` 和 `access_filter.filter_mode`。
- 当 `access_filter.filtered_out_count` 为 `null` 时，前端应显示“权限过滤已在检索前生效，未统计权限外候选数量”，不得显示为 0。
- Authority tab 展示 `authority_level`、`version_status_score`、`authority_score`、`final_score`。
- Context tab 展示进入 prompt 的 selected chunks、`context_token_count` 和 `prompt_context_preview`。
- Generation tab 展示 structured output，包括 `response_type`、`answer`、`citations`、`related_chunks`。
- Generation tab 必须展示 `generation.attempts` 时间线，按发生顺序显示 `primary`、`primary_repair`、`fallback`、`fallback_repair` 的 `model`、`attempt_type`、`status` 和脱敏错误摘要。
- 当 generation 使用 fallback 时，应明确展示 `fallback_used`、`fallback_llm_model` 和 `fallback_reason`。
- 分数默认保留 3 位小数。
- chunk id、doc id、trace id、config 摘要应支持复制。
- 如果 Trace 包含外部观测引用，前端最多提供“复制外部 trace 链接”或“在新窗口打开”的辅助操作；不得在 Ask 或 Evaluate 中 iframe 嵌入 Phoenix UI。

## Evaluate / 运行评估

控件：

- 数据集选择
- 运行配置 preset 选择
- Ragas metrics 选择
- 运行按钮

布局：

- 左侧为评估运行表单。
- 右侧为当前 preset 摘要，包括 retriever、top_k、权重、llm_model、fallback_llm_model、prompt_id 和 metrics。

交互规则：

- Ragas metrics 使用 checkbox group。
- 运行按钮在提交中 disabled。
- 表单提交成功后立即跳转到新建 run 的 Run Detail，并显示 `running` 状态。
- Runs 表应同步出现新建 run，状态为 `running`。
- Run Detail 通过 `GET /api/evaluation-runs/{run_id}` 轮询聚合状态，通过 `GET /api/evaluation-runs/{run_id}/cases` 轮询 case 进度。
- 轮询在 run 进入 `completed`、`partial_failed` 或 `failed` 后停止。
- 如果创建 run 的 API 请求失败，停留在表单页并显示 API error，不创建本地假 run。

## Evaluate / 评估运行列表

每一行对应一个 `EvaluationRun`。

列：

- Run 名称
- 配置摘要
- Ragas 原始指标
- 平均 total tokens
- 平均延迟不属于 v1 必需字段；如后端未提供，不展示该列。
- 状态
- Run Detail 入口

表格规则：

- 支持按创建时间、状态、display score、平均 total tokens 排序。
- 支持状态过滤。
- 配置摘要应压缩展示，不展开完整 JSON。
- Ragas 原始指标以短数值列展示，hover 或展开行可查看完整指标。
- Run Detail 入口使用文本按钮或图标按钮，并提供可访问名称。
- `running` 行显示运行中状态、已完成 case 数和总 case 数；聚合指标未完成前显示为 pending，不用 0 代替。
- `completed` 行显示完整聚合指标和 token usage。
- `partial_failed` 行显示完成指标、失败 case 数和进入失败 case 列表的入口。
- `failed` 行显示失败原因摘要；如果没有有效聚合指标，不展示误导性的 Ragas 平均分。

## Evaluate / 评估运行详情

展示：

- Run 配置
- 聚合 Ragas 指标
- 平均 token usage
- case 列表

布局：

- 顶部显示 Run 配置摘要、状态、创建时间和 dataset。
- 中部显示聚合 Ragas 指标和平均 token usage。
- 下方显示 case 列表。
- `running` 状态下，中部显示进度摘要和 loading skeleton，不显示尚未计算完成的聚合分。
- `partial_failed` 状态下，顶部显示失败 case 数和失败原因分布，下方 case 列表默认支持按 failed 过滤。
- `failed` 状态下，顶部显示失败摘要和 `retryable` 信息；如果 run 在 case 执行前失败，case 列表可为空。
- `completed` 状态下，展示完整聚合指标、平均 token usage 和 case 列表。
- 失败 case 不参与 Ragas 平均分，页面必须标注聚合指标的统计口径。

Run Detail 应展示模型 fallback 摘要：

- primary model：`llm_model`
- fallback model：`fallback_llm_model`
- fallback used cases count
- fallback reasons，如果后端有统计

case 列表列：

- case id
- question
- expected_response_type
- actual response_type
- Ragas case scores
- total tokens
- Trace / Case Detail 入口

## Evaluate / 样本详情

展示：

- Golden case
- AnswerOutput
- Ragas case scores
- Token usage
- 完整 Trace

布局：

```text
Case Evidence Panel | Trace Inspector
```

Case Evidence Panel 包含：

- Golden case：`question`、`user_role`、`expected_doc_ids`、`expected_response_type`、`reference`。
- AnswerOutput：`response_type`、answer、citations、related_chunks。
- Expected vs Actual 对比区。
- Ragas case scores。
- Token usage。
- generation 模型信息：`llm_model`、`fallback_used`、`fallback_llm_model`、`fallback_reason`。

Expected vs Actual 对比区：

- `expected_response_type` vs actual `response_type`。
- `expected_doc_ids` vs actual citations `doc_id`。
- `expected_chunks_content` vs Trace `context_building.selected_chunks[].content`。
- `reference` vs actual answer。
- 对比状态使用 `matched`、`missing`、`unexpected`、`partial`，并同时用文字和颜色表达。
- 缺失项应显示缺失原因，例如“未进入上下文”“无 citation”“case 失败未生成答案”。
- 对比区只展示可解释差异，不直接替代 Ragas 分数。

右侧复用 Ask 页的 Trace Inspector。

## Evaluate / 优化分析

展示：

- Ragas 指标权重控制
- 指标对比一览表
- 成本-性能 Pareto 曲线

前端负责计算：

- 基于当前指标权重的 display score
- Pareto frontier

持久化数据只保存原始指标和 token usage。

布局：

- 顶部：Weight Controls。
- 中部：Metrics Comparison Table。
- 下方：Cost-Performance Pareto Chart。

Weight Controls：

- 每个 Ragas metric 使用 slider 或 number input。
- 权重只影响前端现场计算的 display score，不写回后端。
- 权重变化应立即更新 comparison table 和 Pareto chart。
- 每个权重取值范围为 `0.0 - 1.0`。
- 默认权重来自当前选中的 Ragas metrics，默认对所有已选 metric 等权。
- 所有权重之和为 0 时，不计算 display score，并在 Weight Controls 附近显示校验错误。
- 如果某个 run 缺失参与计算的 metric，该 run 的 display score 显示为“不可计算”，不得将缺失 metric 静默当作 0。

Metrics Comparison Table：

- 每行对应一个 EvaluationRun。
- 展示原始 Ragas 指标、当前 display score、平均 total tokens、配置摘要。
- display score 必须标注为前端计算结果。
- 按 display score 排序时必须使用当前前端权重，并保留“前端计算”标注。
- display score 不可计算的 run 排在可计算 run 之后。

Cost-Performance Pareto Chart：

- 图表类型使用散点图。
- x 轴：`avg_token_usage.total_tokens`。
- y 轴：`display_score`。
- 每个点代表一个 EvaluationRun。
- Pareto frontier 使用折线或强调样式标出。
- 图表必须提供表格替代数据。

## 组件清单

v1 前端建议拆分为以下组件：

- `AppShell`
- `SideNav`
- `TopContextBar`
- `AskWorkspace`
- `AskInputPanel`
- `AnswerPanel`
- `CitationList`
- `TraceInspector`
- `EvaluationRunForm`
- `RunsTable`
- `RunDetailView`
- `CaseDetailView`
- `MetricWeightControls`
- `MetricsComparisonTable`
- `ParetoChart`

组件原则：

- Trace Inspector 在 Ask 和 Case Detail 中复用。
- CitationList 在 AnswerPanel 和 Case Detail 中复用。
- 表格组件应接受原始数据，不在组件内部请求 API。
- 图表组件只负责展示，display score 和 Pareto frontier 计算可由页面层完成。
- 不新增 `PhoenixEmbedFrame` 或 Phoenix 专用页面组件。外部观测链接只能作为 Trace 辅助操作出现。

## 可访问性与交互要求

- 所有表单控件必须有 label。
- icon-only 按钮必须有 `aria-label`。
- 错误提示应靠近出错控件，并使用 `role="alert"` 或等效机制。
- 所有可点击控件应有明确 hover、focus 和 disabled 状态。
- 交互目标最小尺寸为 44px。
- 不得只用颜色表达状态，必须同时有文字或图标。
- 键盘 tab 顺序应与视觉顺序一致。
- 图表必须有数值标签、tooltip 和表格替代数据。
- loading 状态必须保留区域高度，避免内容跳动。
- tab 组件应使用 `tablist`、`tab`、`tabpanel` 或等效语义；左右方向键切换 tab，Tab 键进入当前 panel 内容。
- 表格排序控件应是可聚焦按钮，并通过 `aria-sort` 或等效文本说明当前排序状态。
- 表格行的详情入口必须有明确可访问名称，例如“查看 run run_001 详情”。
- 图表 tooltip 信息必须可通过键盘访问；同一数据必须在表格替代视图中完整呈现。
- loading skeleton 应预留最终内容的主要高度，避免运行状态刷新时页面跳动。
- API error、表单校验错误和运行失败摘要都必须使用可被辅助技术读取的错误区域。

## 开放问题

- v1 前端页面暂无开放问题。Vue UI 组件库和图表库见 [技术选型](13_technical_stack.md)。

## 变更记录

- 2026-05-22: 明确 Ask 用户角色选择来自角色注册表，不由前端隐式硬编码。
- 2026-05-22: 明确权限过滤为检索前置过滤，Trace Inspector 不将未统计的权限外候选显示为 0。
- 2026-05-22: 根据技术选型关闭 UI 组件库和图表库开放问题。
- 2026-05-22: 修复设计审查问题，补齐 Trace 失败阶段、Evaluation 状态、Case 期望对比、display score 权重、响应式和可访问性规则。
- 2026-05-22: 明确 v1 不嵌入 Phoenix UI，Phoenix / OpenInference 只作为后端可选观测集成，前端最多展示外部 trace 链接。
- 2026-05-22: 明确平均延迟不是 v1 必需后端字段，缺失时前端不展示该列。
- 2026-05-22: 增加模型 fallback 在 Run Detail 和 Case Detail 中的展示要求。
- 2026-05-22: 扩展前端页面 spec，补充设计系统、页面布局、核心组件、Trace Inspector、优化分析图表和可访问性规则。
- 2026-05-21: 初始化并确认前端页面设计。
