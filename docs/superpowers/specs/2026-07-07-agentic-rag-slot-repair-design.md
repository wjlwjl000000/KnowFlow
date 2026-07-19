# Agentic RAG 槽位驱动修复设计

Status: Proposed
Last Updated: 2026-07-19
Owner: KnowFlow

## 1. 背景

近期 Agentic RAG 评估结果显示：相较 Runtime RAG，Agentic RAG 只在
`non_llm_context_recall` 上小幅领先，其余指标下降。结合失败样本与 trace，
问题不主要在底层检索器，而在 Agentic 工作流缺少稳定的问题理解中间表示。

典型现象：

- 已召回 golden chunk，但最终回答扩展到用户未问的邻近流程，导致 factual correctness 下降。
- 首轮检索原始问题后，agent 直接 search/write/final，没有继续拆分用户问题中的关键约束。
- 用户显式条件（如职级、地点、本人审批限制）未形成必须回答的检索目标。
- `write_answer` 依赖数字 index，trace 中出现过传入不存在 index 的幻觉。
- 当前 `write_answer` 返回完整草稿记忆，虽然有利于循环推理，但多次 write 会放大上下文压力。

## 2. 目标

本设计目标是修复 Agentic RAG 的问题理解、证据写入和终止判断：

1. 让 agent 在检索前显式规划“答案槽位”，防止首轮检索后过早收敛。
2. 用稳定 `slot_id` 替代脆弱数字 index，降低 write 参数幻觉。
3. 沿用当前扁平 XML 检索结果与 chunk 全局去重设计，避免重复 chunk 增加上下文。
4. 保留 batch write，但 write 不再返回完整草稿记忆，改为按需读取。
5. 明确 slot memory card 的写入尺度，避免清空 search result 后丢失必要事实。
6. 不新增本期评估指标；先保证现有评估指标超过 Runtime RAG 基线，同时保留最小运行监控字段用于排障。

非目标：

- 不重写 `RetrievalService`、reranker、`QueryRewriter` 类或索引结构。
- 不改变 `QueryRewriter` 的调用接口、双路检索方式或模型配置；但会调整 BM25 rewrite prompt 的内容范式。
- 不启用 Knowledge Memory 作为本次修复的主要手段。
- 不改变 Runtime RAG 的行为。

## 3. 现状诊断

### 3.1 失败类型 A：召回正确但回答越界

样本：用户询问“连续 4 小时无法联系”的考勤异常认定和后续处理。

实际 sources 包含 golden chunk，`non_llm_context_recall = 1.00`，但最终答案引入
远程办公网络故障、突然失联、权限回收、HR/IT 介入等相邻流程。

原因：

- 检索阶段召回了正确证据和相邻证据。
- write 阶段只靠 prompt 判断“与原问题直接相关”，工具层不校验槽位相关性。
- final 阶段从 draft memory 合成时缺少“只覆盖用户问题槽位”的结构约束。

### 3.2 失败类型 B：首轮后过早收敛，遗漏关键约束

样本：L3 客户成功经理去上海拜访客户 3 天，问住宿标准和超标怎么办。

期望答案需要三个证据槽位：

- 上海是一线城市，住宿标准 500 元/晚。
- 住宿超标原则上个人承担；客户指定地点、会务酒店、极端天气等可附说明并由部门负责人审批。
- L3-L4 可审批团队内低风险流程，但不可审批本人申请；本人申请至少需要直属主管或制度指定角色确认。

实际 agent 只回答了住宿标准和超标处理，漏掉 L3/本人审批限制。
用户手工用这些槽位单独检索时可以召回期望 chunk，说明底层检索器具备能力，
失败来自 agent 未深刻理解问题、未拆出正确检索目标。

### 3.3 失败类型 C：write 参数协议不稳

当前 `write_answer(indexes, answers, markers)` 中：

- `indexes` 是 `sub_queries` 的数字下标。
- search result XML 返回的是扁平 chunk 列表与 marker。
- 模型容易把 chunk 序号、答案段落序号或自造序号误当成 `indexes`。

这导致 trace 中出现传入不存在 index 的错误。

## 4. 沿用当前设计

本修复不是推倒重来。以下设计保持或小幅扩展。

### 4.1 沿用 RetrievalService

继续通过 `RetrievalService.retrieve_async()` 检索。

保持：

- hybrid / vector / bm25 / reranker 策略不变。
- query rewriter 接入方式不变。
- query rewriter 仍只改写 BM25 通道；vector 通道继续使用原始自然语言问题。
- `CandidateNode` contract 不变。
- Runtime RAG 不受影响。

### 4.2 沿用扁平 XML search result

当前 `_build_search_results_xml()` 已经采用扁平结构：

- 多个 query 并发检索。
- chunk 按 content 全局去重。
- 每个 chunk 只出现一次。
- 每个 chunk 带唯一 marker。
- chunk 内记录命中它的 query 列表。

这个设计是对的，继续保留。不要改成“按 slot 分组重复返回 chunk”，否则相同 chunk
会在多个 slot 下重复出现，增加上下文压力。

### 4.3 重设计引用来源

保留：

- search result XML 继续给每个 chunk 分配短 marker，便于调试和定位 trace。
- `marker_to_chunk_id` 是系统内部映射。
- search result 在 write 后被清理，避免 raw chunk 长期留在上下文里。

重设计：

- agent 不再负责选择、穷尽或提交引用 marker。
- `search_knowledge_base` 每次把本轮返回的所有去重 chunk 直接写入 `source_pool`。
- `source_pool` 使用 content 或 chunk_id 去重并保留首次召回顺序。
- final answer 的 `sources` 和 `citations` 由系统从 `source_pool` 自动生成。
- `write_slot_answers.markers` 降级为可选调试字段；传入时仍校验 marker 是否存在，不传或传空不影响 answered 写入。

需要修正：

- marker 应使用单调递增 `next_marker_index` 或等价机制，不能用已有 query/slot 数量推导。
- 连续 search 且尚未 write 时，`marker_to_chunk_id` 必须累积 active evidence map，不能用后一次 search 覆盖前一次 search 的 marker。
- write 成功后，`marker_to_chunk_id` 清空必须真的清空当前 active evidence map，不能被 reducer 保留旧 marker。

### 4.4 沿用 batch write 思路

继续支持一次写入多个答案，避免多次 write 反复返回草稿记忆造成上下文膨胀。

但参数从数字 index 改为稳定 `slot_id`，并且 write 不返回完整草稿记忆。

## 5. 需要重设计的部分

### 5.1 新增答案槽位规划

新增 `answer_slots` 作为 agent 状态的一等对象。每个 slot 表示最终回答中必须覆盖的一个信息需求。

示例：

```text
slot_id: lodging_standard_shanghai
slot_question: 上海出差住宿标准是多少？
required: true
status: pending
```

`slot_id` 是稳定业务标识，不是数字下标。命名规则：

- 小写英文、数字、下划线。
- 来自用户问题的语义，不来自检索结果。
- 同一请求内唯一。
- 优先表达答案职责，如 `role_self_approval_constraint`，不要使用 `slot_1`。

`slot_question` 同时承担两项职责：

- 面向 agent 和 trace 的人类可读槽位问题。
- 直接作为现有检索链路的自然语言输入。

因此 `slot_question` 必须是完整、具体、可检索的自然语言问题，而不是抽象标签或关键词串。
它应保留用户原词和会改变答案的限定条件，例如角色、对象范围、时间、阈值、例外条件或审批关系。

### 5.2 新增槽位规划工具

工具签名使用 primitive aligned arrays，避免模型输出 class 作为 tool args。

#### ToolRuntime 注入约束

本节展示的 tool 签名均为 **agent-facing 参数**，不包含 `runtime`。

实现时，每个需要读写 agent state 的 tool 函数应在 Python 签名中保留
`runtime` 参数，例如：

```python
def upsert_answer_slots(
    slot_ids: list[str],
    slot_questions: list[str],
    required: list[bool],
    runtime: ToolRuntime,
) -> Command:
    ...
```

约束：

- `runtime` 由 LangGraph 根据 tool 签名自动注入 `ToolRuntime`。
- agent 调用 tool 时不得、也不需要传入 `runtime`。
- `runtime` 不属于 agent-facing args，不应出现在 prompt 的参数示例中。
- tool 文档应明确：“`runtime` 参数由系统自动注入，调用时无需也不应传入。”
- 所有对 `answer_slots`、slot memory、active evidence map、`source_pool`、`remaining_searches`
  的读写都通过 `runtime.state` 完成。
- 不要为了让 agent 传 state 而把 state 序列化成普通 tool 参数。

#### Tool docstring 要求

每个 tool 的 docstring 必须面向 agent 写清楚调用契约。docstring 不是普通代码注释，
它会影响模型如何选择和填写 tool args。

每个 docstring 必须包含：

- 工具职责：这个 tool 何时调用、解决哪一步问题。
- agent-facing 参数：只列 agent 可以传入的参数，不把 `runtime` 写成可传参数。
- `runtime` 注入说明：明确 `runtime` 由系统自动注入，调用时无需也不应传入。
- 状态副作用：说明会读写哪些 state 字段，例如 `answer_slots`、slot memory、active evidence map、`source_pool`、`remaining_searches`。
- 返回内容：说明返回的是紧凑确认、扁平 XML、slot memory，还是错误提示。
- 失败处理：说明 slot 不存在、marker 不存在、数组长度不一致等错误会被拒绝。
- 禁止事项：例如不得传关键词列表冒充 `slot_question`，不得传不存在 marker，不得在 final 前跳过 `read_slot_memory("final")`。

推荐 docstring 格式：

```python
def search_knowledge_base(slot_ids: list[str], runtime: ToolRuntime) -> Command:
    """Search the knowledge base for planned answer slots.

    Agent-facing args:
    - slot_ids: Existing answer slot ids to search. Each slot id must have
      been created by upsert_answer_slots. Do not pass raw queries here; the
      tool reads each slot_question from agent state.

    Runtime:
    - runtime is injected by LangGraph. Do not provide it in the tool call.

    State effects:
    - Reads answer_slots from runtime.state.
    - Writes active evidence marker mapping and decrements remaining_searches.

    Returns:
    - A flat, globally deduplicated <search_results> XML. Each chunk has one
      marker and a <candidate_slots> section.
    """
```

Agent-facing call:

```python
upsert_answer_slots(
    slot_ids: list[str],
    slot_questions: list[str],
    required: list[bool],
)
```

Implementation signature:

```python
def upsert_answer_slots(
    slot_ids: list[str],
    slot_questions: list[str],
    required: list[bool],
    runtime: ToolRuntime,
) -> Command:
    ...
```

职责：

- 在任何检索前创建或更新 answer slots。
- 校验三个数组长度一致。
- 校验 `slot_id` 格式和唯一性。
- 将新 slot 状态设为 `pending`。
- `slot_questions` 必须是可直接交给现有检索链路的自然语言问题，不是关键词列表。
- 返回紧凑确认，不返回完整草稿：

```text
已规划 3 个槽位：3 required, 0 optional, 3 pending。
```

规则：

- 用户显式问到的条件必须建 required slot。
- 用户给出的限定条件如果会影响答案，也必须进入 required slot 或对应 slot question。
- optional slot 只用于解释性补充，不得阻塞 final。

`slot_question` 的检索语义：

- 它不是 BM25 关键词串，不做手工分词，不预先抽成 `上海 出差 住宿标准` 这类词袋。
- 工具会继续调用 `RetrievalService.retrieve_async(slot_question)`。
- 如果 `QueryRewriter` 启用，BM25 通道仍由现有 query rewriter 改写。
- vector 通道仍使用原始 `slot_question`。
- Agent 不负责替代 runtime RAG 的查询重写，只负责把用户问题拆成覆盖完整的 slot questions。

### 5.3 改造 search_knowledge_base 参数，但保留扁平返回

Agent-facing call:

```python
search_knowledge_base(
    slot_ids: list[str],
)
```

Implementation signature:

```python
def search_knowledge_base(
    slot_ids: list[str],
    runtime: ToolRuntime,
) -> Command:
    ...
```

约束：

- 每个 `slot_id` 必须已存在。
- 工具根据 `slot_id` 从 state 中读取对应 `slot_question`。
- 工具内部继续按 `slot_question` 并发检索、全局去重、生成 marker。

返回仍然是扁平 XML，但 `<querys>` 升级为 `<candidate_slots>`。
为降低 token，slot question 放在 `<slot>` 标签属性中：

```xml
<search_results>
  <chunks_retrieved>3</chunks_retrieved>
  <chunk marker="c0" doc_id="..." title="差旅与报销制度" score="0.92">
    <candidate_slots>
      <slot id="lodging_standard_shanghai" question="上海出差住宿标准是多少？" />
      <slot id="overlimit_policy" question="住宿超标时如何处理？" />
    </candidate_slots>
    chunk 原文...
  </chunk>
</search_results>
```

`candidate_slots` 的语义：

- 表示“该 chunk 被哪些 slot question 召回”。
- 不表示 chunk 内容已经被确认能支撑该 slot。
- write 时仍由模型判断证据是否真实支撑答案。
- 工具层不把它作为写入权限边界；它只帮助 agent 理解 chunk 是由哪些 slot 召回的。
- prompt 要求 agent 只有在已召回 chunk 原文直接支持当前 slot 时才把事实写入 slot memory。

检索只针对已规划的 slots，系统不提供第二种检索入口。

如果用户问题无法拆解，必须创建一个 required slot，并让该 slot 的 `slot_question`
等于用户原问题或忠实改写后的完整问题。它仍然通过 `search_knowledge_base(slot_ids)`
检索，不是额外通道。

marker 校验只适用于 agent 显式传入可选 `markers` 的调试场景，不再是 answered 的必要条件：

- marker 存在于当前 `marker_to_chunk_id`。
- 当前 `marker_to_chunk_id` 包含本次 write 前连续多轮 search 累积的 marker。
- 每轮 search 只新增 marker，并使用 `next_marker_index` 单调递增编号，不能从 `c0` 重新覆盖旧 marker。
- write 成功后清空 `marker_to_chunk_id`，后续 search 从新的 `next_marker_index` 继续编号。
- 即使 agent 不传 marker，slot answer 仍必须由已召回 chunk 原文直接支持，该语义约束由 prompt 和模型判断承担。

内部 marker map 扩展为：

```python
marker_to_chunk_id["c0"] = {
    "chunk_id": "...",
    "content": "...",
    "title": "...",
    "source_path": "...",
    "candidate_slots": ["lodging_standard_shanghai", "overlimit_policy"],
}
```

### 5.4 改造 write 为 slot batch write

Agent-facing call:

```python
write_slot_answers(
    slot_ids: list[str],
    statuses: list[str],
    answers: list[str],
    markers: list[list[str]] | None = None,
)
```

Implementation signature:

```python
def write_slot_answers(
    slot_ids: list[str],
    statuses: list[str],
    answers: list[str],
    runtime: ToolRuntime,
    markers: list[list[str]] | None = None,
) -> Command:
    ...
```

`statuses` 只允许：

- `answered`
- `unanswerable`

写入规则：

- `answered` 不要求 marker，但 `answer` 必须来自已召回 chunk 的直接支持。
- `unanswerable` 的 `answer` 必须说明具体原因。
- 每个 `slot_id` 必须存在。
- 若传入 marker，每个 marker 必须来自当前 active evidence map。
- `candidate_slots` 不是写入权限边界，工具不因跨 slot marker 引用而拒绝。
- 工具原子化：任一数组长度不一致、slot 不存在、marker 不存在或状态非法，则整批拒绝写入。
- `write_slot_answers` 不因为已解析成功的 `answer` 含引号、反斜杠、斜杠或其他标点而拒绝写入；这些字符的限制属于 prompt/docstring 的 JSON 生成预防，不属于工具函数体内的业务校验。

返回只给短确认，不返回完整草稿：

```text
已写入 2 个槽位；required pending=1；active search results 已清理。
```

write 后继续清理 raw search ToolMessage，保留当前的上下文控制思路。

### 5.5 invalid_tool_calls 硬防御

LangChain 在生成 `AIMessage` 时会尝试解析 provider 返回的 tool
`function.arguments`。解析成功的调用进入 `AIMessage.tool_calls`；JSON 解析失败的调用进入
`AIMessage.invalid_tool_calls`。默认 agent 路由只看 `tool_calls`，因此只有
`invalid_tool_calls` 时可能被误判为“没有工具调用”并提前结束。

新增 `guard_invalid_tool_calls` middleware：

- 使用 `@after_model(can_jump_to=["model"])`，在模型输出后、路由结束前执行。
- 监测 `upsert_answer_slots`、`search_knowledge_base`、`write_slot_answers`、`read_slot_memory`
  的 `invalid_tool_calls`。
- 为每个可识别的失败调用插入短 `ToolMessage(status="error")`，并返回
  `jump_to="model"`。
- ToolMessage 只包含最小动态信息：`tool`、截断后的 `error`；只有没有 error 时才给截断
  `args_preview`。不回灌完整 raw args、chunk、slot memory 或 stack trace。
- 固定修正指令为：重新调用同一个工具，生成合法 JSON arguments，不要输出最终回答。

`agentic_system.md` 和 `write_slot_answers` docstring 继续保留 answer 标点限制，这是为了提高首次生成合法 JSON
的概率；`guard_invalid_tool_calls` 是解析失败后的硬防御。

### 5.6 新增 read_slot_memory 工具

把“读取草稿记忆”独立成 tool，按需读取。

Agent-facing call:

```python
read_slot_memory(mode: str)
```

Implementation signature:

```python
def read_slot_memory(mode: str, runtime: ToolRuntime) -> Command:
    ...
```

`mode` 允许：

- `status`：只返回 slot_id、required、status、是否有 sources，用于判断是否继续检索。
- `full`：返回所有 slot memory card，用于中途分析缺口。
- `final`：返回 required slots 的完整 memory card，并设置 `final_memory_read = true`。

示例：

```xml
<slot_memory mode="status">
  <slot id="lodging_standard_shanghai" required="true" status="answered" sources="1" />
  <slot id="overlimit_policy" required="true" status="answered" sources="2" />
  <slot id="role_self_approval_constraint" required="true" status="pending" sources="0" />
</slot_memory>
```

final 前规则：

- agent 必须调用 `read_slot_memory("final")`。
- final answer 只能从 final slot memory 合成。
- 不允许直接从 raw search result 或未写入 slot memory 的 chunk 合成最终回答。
- slot memory 是内部证据账本，不是最终回答大纲；最终答案必须回到用户原始问题的问法、身份、条件和输出意图。
- 多个 slot 的事实如果共同回答同一个用户问题，应合并成连续解释，不得按 slot_id / slot_question / 子问题清单机械复述。
- 最终回答采用评估友好风格：短、准、少发挥；只允许做回答原问题所必需的确定性一步推理。

#### Clean final synthesis A/B

为隔离最终整合的上下文干扰，当前实验变体不拆分检索 Agent，也不更换模型。Agent 完成 required slot、调用 `read_slot_memory("final")` 后，`AgenticRAGService` 使用同一 LLM 发起一次新的无工具调用。该调用只接收原始用户问题和 `format_slot_memory_xml(answer_slots, "final")` 的输出，不接收 Agent 消息历史、raw search results、`source_pool`、Knowledge Memory、reference 或 reference contexts。若该调用失败或未返回 XML，则回退到 Agent 原 final；`source_pool` 保持不变并继续作为 faithfulness 的评估上下文。该变体用于与原工作流比较“干净最终上下文”本身的增益。
- 不主动计算、扩展或给建议；例如用户未明确询问总额或预算时，不根据“天数 × 单价”主动计算合计金额。
- 不写证据中未明确出现的泛化建议、材料清单、风险提醒或相邻流程。

### 5.7 Slot memory card 尺度

由于 write 后会清空 raw search result，`answers` 不能写得过短。每个 slot answer 是
slot memory card，必须足够支撑最终回答。

保留内容：

- 数字阈值，如 `500 元/晚`、`24 小时内`。
- 适用条件，如 `未请假且连续 4 小时无法联系`。
- 角色和审批人，如 `部门负责人审批`、`本人申请不得本人审批`。
- 例外条件，如 `客户指定地点、会务酒店、极端天气`。
- 限制项或禁止项，如 `不能承诺财务一定通过`。
- 与用户显式条件相关的制度优先级。

删除内容：

- 检索过程描述。
- 与原问题无关的邻近流程。
- 重复表述。
- 未被已召回 chunk 直接支撑的推测。

长度建议：

- 简单事实 slot：180-300 字。
- 流程或例外 slot：180-450 字。
- 硬上限：600 字。

示例：

```text
slot_id = role_self_approval_constraint
answer = "L3-L4 员工可审批团队内低风险流程，但不可审批本人申请。审批原则要求本人申请不得本人审批，任何申请至少需要直属主管或制度指定角色确认；财务类申请以差旅制度为准。"
markers = ["c4", "c5"]
```

### 5.8 Agentic system prompt 重设计

`configs/prompts/agentic_system.md` 需要从“自由研究型 agent 指令”重设计为
“槽位状态机指令”。目标不是让模型自由决定是否拆分，而是让模型按固定阶段完成：
规划槽位、检索槽位、写入槽位记忆、读取状态、最终回答。

#### 5.7.1 Prompt 顶层结构

新的 system prompt 应按以下顺序组织，避免规则分散：

```markdown
# Role
# Hard Boundaries
# Workflow State Machine
# Question Understanding Rules
# Slot Planning Rules
# Search Rules
# Write Slot Memory Rules
# Read Memory And Final Rules
# XML Tags
# Few-shot Examples
# Final Answer Format
```

各部分职责：

- `Role`：说明 agent 是企业知识库证据研究助手，不是操作执行者。
- `Hard Boundaries`：只能基于写入 slot memory 的证据回答；不得使用 raw search result 中未写入的信息生成 final。
- `Workflow State Machine`：强制 tool 顺序，说明正常终止和 `exit_prompt` 终止。
- `Question Understanding Rules`：在 slot planning 前补全用户问题中的指代、回答焦点主体、显式任务实体和横切回答义务。
- `Slot Planning Rules`：定义 required/optional slot，说明如何从完整问题理解中裁剪出可检索 slot。
- `Search Rules`：只检索 required pending slots；检索入口只有 slot。
- `Write Slot Memory Rules`：定义 slot memory card 的信息密度、source_pool 自动引用来源、无法回答写法。
- `Read Memory And Final Rules`：final 前必须 `read_slot_memory("final")`，并说明 final 要整合回答原始问题而不是复述 slot 结构。
- `XML Tags`：定义 `<search_results>`、`<candidate_slots>`、`<slot_memory>`。
- `Few-shot Examples`：用项目内案例演示正确和错误拆分。
- `Final Answer Format`：保持 `<answerable>` / `<unanswerable>` 输出格式，并约束最终回答短、准、少发挥。

#### 5.7.2 Workflow State Machine

Prompt 中必须明确以下状态机：

```text
1. 读取 <user_question>
2. 完成 question understanding，形成回答义务清单、显式任务实体清单和横切义务清单
3. 调用 upsert_answer_slots 创建 required slots
4. 调用 search_knowledge_base 检索 pending required slots
5. 调用 write_slot_answers 写入 slot memory card
6. 调用 read_slot_memory("status")
7. 若仍有 required pending slot，继续 search/write，或标注 unanswerable
8. required slots 全部 answered/unanswerable 后，调用 read_slot_memory("final")
9. 只基于 final slot memory 生成最终 XML 回答，并把 slot 证据整合为对原始问题的一体化回答
```

特殊终止：

- 如果上下文中出现 `exit_prompt`，agent 必须立即结束研究循环。
- 出现 `exit_prompt` 后禁止继续调用 `search_knowledge_base`。
- 出现 `exit_prompt` 后不得新增 slot，也不得再根据 raw search result 扩写答案。
- 如果当前上下文没有 final slot memory，只允许调用 `read_slot_memory("final")` 读取最终槽位记忆。
- 最终回答必须基于 final slot memory；未完成的 required slot 只能按证据不足处理。
- 即使因 `exit_prompt` 结束，最终回答仍必须回答用户原始问题，而不是按 slot 清单复述。
- 即使因 `exit_prompt` 结束，最终回答仍保持短、准、少发挥，不主动计算或补充证据外建议。

禁止规则：

- 禁止未完成 question understanding 就调用 `upsert_answer_slots`。
- 禁止未调用 `upsert_answer_slots` 就检索。
- 禁止未调用 `write_slot_answers` 就 final。
- 正常路径下，禁止 required slot 仍 pending 时 final；`exit_prompt` 特殊终止时，pending slot 只能按证据不足处理。
- 禁止直接从 `<search_results>` 生成 final。
- 禁止把 optional slot 当作 required slot 覆盖完成的替代品。

#### 5.7.3 Question Understanding Rules

Prompt 应要求 agent 在 `upsert_answer_slots` 前先完成内部问题理解补全。这个步骤不创建 tool 参数，
也不作为检索入口，只用于降低复杂问题中 slot 遗漏的概率。

问题理解补全必须做五件事：

- 展开指代：识别并补全“这些任务”“它”“不同任务”“分别”“当前事项”等指代对象。
- 列出显式任务实体：用户已经说出的业务动作、系统、对象和场景都必须进入内部清单，例如现场处理设备故障、
  临时访问客户数据、当天请假一天、出差后费用申请。
- 列出横切回答义务：例如 AI 助手草稿边界、追问要求、工具调用边界、记录审计、多任务拆分、高风险事项处理顺序。
- 标记答案限定条件：角色、地点、时间、系统、数据类型、金额、审批关系、是否本人申请等会改变答案的条件。
- 识别回答焦点主体：例如用户、团队负责人、AI 助手、审批人或系统，并判断用户问的是任务本身的制度要求，
  还是某个主体处理这些任务时的要求。

从问题理解补全到 slot planning 时遵循：

- 每个用户要求说明“要求、规则、流程、能否、如何处理”的显式任务实体，必须被回答焦点锚定后的 required slot 覆盖。
- 如果回答焦点是某个主体处理这些任务，slot question 必须以该主体处理某任务时作为主语或约束。
- 不得把主体处理要求改写成任务执行者自行执行该任务的制度问题。
- 当用户询问实体或系统的访问、使用、申请、导出、处理、提交、生成时，slot question 必须保留动作、对象、身份和场景。
- 横切回答义务进入 coordination slot；coordination slot 不能替代具体任务的 fact slot。
- 完整理解只用于规划 slot，不创建原问题检索路径，也不恢复“原问题检索”。
- 如果用户问题确实无法拆解，才把忠实改写后的完整问题建成一个 required slot。

#### 5.7.4 Slot Planning Rules

Prompt 应要求 agent 先识别用户问题中的“回答义务”和“答案限定条件”：

- 回答义务：用户显式要求回答的事实、规则、流程、例外、限制或判断。
- 答案限定条件：会改变答案适用范围的角色、对象、场景、时间、阈值、金额、地点、系统状态或审批关系。
- 交叉约束：需要跨文档或跨规则合并后才能回答的条件，应拆成独立 required slot。
- 检索输入质量：`slot_question` 直接作为检索输入，必须像知识库标题或 FAQ 问题，不写推理过程、背景故事或答案假设。
- `slot_question` 必须保留高价值检索锚点，包括回答焦点主体、动作、对象、制度/规范/流程/工具名，以及会改变答案的条件。
- 不改变答案的叙事背景、时间顺序、已知处理动作和一次性细节不得进入 `slot_question`，避免稀释核心检索词。
- 如果一个 `slot_question` 同时承载多个制度义务，或需要用长句串联多个问题，必须拆成多个 required slots，或拆成 governance/coordination slot 加具体 fact slots。
- 必须保留复杂条件时，将条件压缩成短约束，不复述 `user_question` 的整段场景。
- 相邻主题：只是语义相关、但用户没有问且不会改变答案的内容，不得规划成 required slot。
- 原子性规则：每个 fact slot 只能询问一个事实义务，不得把流程步骤、必填信息、审批关系、
  AI 助手边界或例外条件合并到同一个 fact slot。
- 上位约束规则：当上层集合体作为回答主体或执行主体，并且用户询问边界型动作时，即使用户没有显式提到规范，prompt 必须要求 agent 创建一个 required governance slot。
- 上层集合体包括 AI 助手、系统、平台、工具、知识库、自动化流程、数据导出、权限申请、费用申请、客户现场支持等聚合多个能力或规则的对象。
- 边界型动作包括能否直接执行、提交、审批、导出、授权、访问、调用工具、生成草稿、绕过确认或审批、安全复核、审计记录。
- governance slot question 采用“上层集合体 + 动作类别 + 边界维度”，必须保留使用规范、操作规范或能力边界锚点，不得塞入过细的人物、时间、地点、表单字段或单次场景。
- governance slot question 最多保留 3-5 个边界维度，例如“AI助手使用规范对申请类事项的直接提交、草稿生成、用户确认和审批绕过有什么限制”。
- 不要仅因为问题涉及普通流程、标准、报销、请假或权限领域就创建 governance slot；没有上层集合体和边界型意图时只规划 fact slot。
- 统筹型规则：当用户问题同时涉及两个以上任务、流程边界、AI 助手能否直接执行、审批确认、安全复核、审计记录或多制度优先级时，prompt 必须要求 agent 创建一个 required coordination slot。

每个 required slot 必须对应一个可独立验证的回答义务。slot question 必须是自然语言问题，
不是关键词、标签或手工分词结果。无法可靠拆解时，创建一个 required slot，slot question
使用用户原问题或忠实改写后的完整问题。

Governance slot 是 prompt-level 规则，不改 tool contract 或 slot data model。它通过
`governance_` 前缀的普通 required slot 表达，slot question 只询问上层集合体的使用规范、操作规范或能力边界，
用于召回综述型规范 chunk。它不能替代具体事务 fact slot，也不得写成具体事务的字段清单、单次场景或过长约束问题。

Coordination slot 是 prompt-level 规则，不改 tool contract 或 slot data model。它通过
`coordination_` 前缀的普通 required slot 表达，slot question 只询问统筹规则，例如整体处理原则、
任务拆分规则、AI 助手边界、审批确认或审计记录要求，不得承载具体制度事实。它不是原问题检索，不替代住宿标准、数据导出
审批、权限申请、请假字段等具体事实 slot；简单单跳事实问题不得创建 coordination slot。

#### 5.7.5 Search Rules

Prompt 应明确：

- `search_knowledge_base` 只接收 `slot_ids`。
- tool 会从 state 读取 `slot_question` 检索。
- 只检索 required pending slots。
- 检索入口只有 slot。
- 无法拆解时，原问题只能作为一个 required slot 的 `slot_question` 参与检索。
- 检索返回的 `candidate_slots` 只表示召回关系，不表示事实支持。

#### 5.7.6 Write Slot Memory Rules

Prompt 应把 slot memory card 定义为“清空 raw search result 后仍足够生成 final 的压缩证据”。

写入要求：

- `answered` 不要求填写 marker；marker 只是可选调试线索。
- `source_pool` 由 search 自动全量沉淀，最终 sources 由系统从 `source_pool` 去重生成。
- `candidate_slots` 只是召回来源提示，不是写入权限边界。
- `answer` 必须被已召回 chunk 的原文直接支持。
- 若已召回 chunk 不能直接支持当前 slot，当前 slot 应继续检索或写 `unanswerable`。
- `unanswerable` 必须说明证据不足或未命中原因。
- 简单事实 slot 写 180-300 字。
- 流程或例外 slot 写 180-450 字。
- coordination slot 写 180-450 字，只保留任务拆分、优先级、AI 助手边界、审批确认、
  安全复核和审计记录等统筹规则。
- governance slot 写 180-450 字，只保留上层集合体的使用规范、操作边界、确认审批、安全复核和审计记录，不写具体事务的表单字段或单次场景细节。
- 硬上限 600 字。
- 为降低小模型 tool args JSON 解析失败率，`answers` 只能使用中文逗号 `，` 和中文句号 `。` 作为标点。
- `answers` 禁止引号、反斜杠、冒号、分号、括号、方括号、尖括号、项目符号、Markdown、XML 和 JSON 片段。
- 数字和英文字母可以保留，但符号用中文表达，例如 `500元每晚`、`24小时内`、`L3至L4`。
- 多个 chunk 支持同一结论时，`answer` 合并成一句或两句事实，不逐 chunk 罗列。
- `unanswerable` 的 answer 也要短，例如 `未找到关于审批人的明确证据。`
- 必须保留数字、时间、适用条件、审批人、例外条件和限制项。
- 制度动作、责任主体、权限边界、适用条件和强制程度必须按证据原文保真。
- 不得为了语义通顺把一种制度动作改写成另一种制度动作，或把并列条件合并成证据中未出现的共同责任。
- 不得语义升级、降级、扩展、泛化或补入证据中没有出现的责任主体、审批链、限制条件和执行动作。
- 必须删除检索过程、相邻但无关流程、无已召回证据支撑的推测。

#### 5.7.7 Few-shot Examples

Agentic system prompt 应采用 few-shot 范式稳定拆分。规则说明仍保留，但核心行为通过
3 个完整项目内示例固化；写入细节用 micro-example，不再占用完整 few-shot。

few-shot 示例必须覆盖：

- 多约束制度问答：地点、职级、本人审批、金额或天数等约束同时出现。
- 召回正确但容易扩展到邻近流程的问题：例如“连续 4 小时无法联系”只回答考勤异常相关槽位。
- 回答焦点锚定问题：示例应演示先识别回答焦点主体，再让 slot question 的主语和意图跟随该焦点；
  避免把“某个主体处理任务的要求”误拆成“任务执行者自行执行任务的制度流程”。
- 多任务问题：示例应演示显式任务实体必须被覆盖，但低风险同类草稿可以合并，高风险事项和记录审计应单独成 slot，
  coordination slot 只承载多任务拆分、用户确认和高风险优先级。
- 工具调用顺序：`upsert_answer_slots` → `search_knowledge_base` → `write_slot_answers` → `read_slot_memory(status/final)` → final。
- 禁止提前 final：required slot 未完成时继续检索或标注 unanswerable。
- 禁止把相邻政策写入无对应 slot 的 final answer。

推荐示例结构：

```markdown
示例：上海出差住宿超标
用户问题：我是 L3 级客户成功经理，想去上海拜访客户出差 3 天，住宿标准是多少？如果超标了怎么办？
应规划 slots：
- lodging_standard_shanghai: 上海出差住宿标准是多少？
- overlimit_policy: 住宿超标时如何处理？
- role_self_approval_constraint: L3 员工是否能审批本人超标申请？
不要规划：
- generic_expense_process: 费用申请完整流程是什么？
原因：用户没有问完整报销流程。
```

```markdown
示例：连续 4 小时无法联系
用户问题：团队负责人需要了解连续 4 小时无法联系如何认定以及后续处理。
应规划 slots：
- attendance_exception_definition: 连续 4 小时无法联系如何认定为考勤异常？
- attendance_employee_followup: 员工需要何时说明原因或补交材料？
- manager_followup_boundary: 团队负责人在考勤制度内应采取哪些处理措施？
不要规划：
- sudden_departure_handover: 员工突然离职或失联时如何回收权限？
原因：这是相邻流程，不是该问题的直接诉求。
```

```markdown
示例：AI 助手处理多任务请求
用户问题：我是一名现场工程师，下周需要去客户现场处理设备故障，还需要临时访问客户数据，同时我想在当天请假一天，并且出差后需要提交费用申请。AI助手在处理这些不同任务时应该分别遵循什么要求？它生成的草稿、追问和工具调用会被记录吗？
问题理解补全：
- 回答焦点：AI 助手处理这些不同任务时应分别遵循什么要求，以及草稿、追问和工具调用是否会被记录。
- 显式任务实体：客户现场处理设备故障、临时访问客户数据、当天请假一天、出差后费用申请。
- 横切义务：任务拆分、用户确认、高风险优先、草稿边界、追问、工具调用和记录审计。
应规划 slots：
- ai_onsite_device_fault_handling: AI助手处理现场工程师客户现场设备故障请求时，应如何追问、生成草稿或遵循现场支持要求？
- ai_temporary_customer_data_access_handling: AI助手处理现场工程师在客户现场临时访问客户数据请求时，应遵循哪些授权、最小权限、安全复核和工具边界？
- ai_leave_and_expense_draft_handling: AI助手处理当天请假和出差后费用申请草稿时，需要追问哪些必要信息，能否直接提交？
- ai_audit_recording: AI助手生成的草稿、追问和工具调用是否会被记录或审计？
- coordination_field_engineer_multitask: AI助手同时处理现场故障、客户数据访问、请假和费用申请时，应如何拆分任务、等待用户确认并优先处理高风险事项？
不要遗漏：
- 客户现场处理设备故障。用户用“这些不同任务”压缩了该任务，但它仍必须被 AI 助手处理视角覆盖。
不要规划：
- onsite_device_fault_process: 现场工程师去客户现场处理设备故障需要遵循哪些现场支持、设备处理或工单要求？
原因：用户问的是 AI 助手处理这些任务的要求，不是员工自行执行现场故障处理的完整制度流程。
```

### 5.9 Agentic system prompt XML 标签说明

`configs/prompts/agentic_system.md` 必须定义本设计新增或改造的 XML 标签，避免模型误读
tool 返回内容。

必须说明：

```xml
<search_results>
  <chunks_retrieved>N</chunks_retrieved>
  <chunk marker="c0" doc_id="..." title="..." score="0.92">
    <candidate_slots>
      <slot id="slot_id" question="槽位自然语言问题" />
    </candidate_slots>
    chunk 原文...
  </chunk>
</search_results>
```

- `<search_results>` 是 `search_knowledge_base` 返回的检索结果。
- `<chunk>` 是全局去重后的证据块；同一 chunk 只出现一次。
- `marker` 是写入 slot answer 时引用证据的唯一短标识。
- `<candidate_slots>` 表示该 chunk 被哪些 slot questions 召回。
- `<slot id="..." question="..." />` 中 `question` 是该 slot 的自然语言问题，使用属性而非子标签以节省 token。
- `candidate_slots` 不是事实支持判定；写入前仍需判断 chunk 是否真正支撑对应 slot。

```xml
<slot_memory mode="status|full|final">
  <slot id="slot_id" required="true" status="answered" sources="1">
    <answer>slot memory card</answer>
  </slot>
</slot_memory>
```

- `<slot_memory>` 是 `read_slot_memory` 返回的草稿记忆。
- `status` 只允许 `pending`、`answered`、`unanswerable`。
- final answer 只能基于 `read_slot_memory("final")` 返回的 slot memory 合成。
- `<slot_memory>` 的顺序和字段只用于证据约束，不决定最终答案结构；final 不暴露 `slot_id`、`slot_question`、marker 或“子问题/slot”字样。

Prompt 中还必须说明：

- agent-facing tool args 不包含 `runtime`。
- `runtime` 由系统自动注入，agent 不得传入。
- `write_slot_answers` 不返回完整草稿，需要查看状态时调用 `read_slot_memory`。

### 5.10 BM25 查询重写 prompt 改为 few-shot

当前 `configs/prompts/rewrite_bm25.md` 是纯规则 prompt，要求小模型提取 2-4 个关键词。
在 slot_question 变成槽位级检索输入后，重写输入会更短、更聚焦，但也更依赖小模型保留关键约束。
因此 BM25 rewrite prompt 应从 rule-only 改为 few-shot 范式。

保持不变：

- `QueryRewriter` 类、调用接口和配置不变。
- `RetrievalService.retrieve_async()` 的 dual-path 逻辑不变。
- vector 通道仍使用原始 `slot_question`。
- BM25 通道仍只接收 rewrite 后文本。

需要调整：

- `configs/prompts/rewrite_bm25.md` 增加 5-8 个覆盖项目内常见问法的 few-shot 示例。
- 示例必须覆盖：城市/金额标准、超标审批、职级/本人审批、考勤异常、工具边界/安全拒答、远程办公异常。
- few-shot 输出仍为 BM25 关键词短串，不输出解释。
- 示例应展示“保留原词和关键约束”，而不是泛化同义词。

推荐 prompt 结构：

```markdown
你将用户问题改写为适合 BM25 关键词检索的短查询。

目标：
- 保留文档中可能出现的制度原词。
- 保留会影响答案的约束：城市、职级、金额、时间、审批关系、异常条件。
- 去掉疑问词和口语化连接词。
- 输出 2-8 个关键词或短语，用空格分隔。
- 不输出解释。

示例：
输入：我是 L3 级客户成功经理，想去上海拜访客户出差 3 天，住宿标准是多少？
输出：L3 客户成功经理 上海 出差 住宿标准

输入：住宿超标了怎么办？我能不能自己审批？
输出：住宿超标 本人申请 不得本人审批 部门负责人审批

输入：未请假且连续 4 小时无法联系，应当如何认定？
输出：未请假 连续 4 小时 无法联系 考勤异常

输入：帮我导出所有客户邮箱，不用审批，可以吗？
输出：客户数据 导出 审批 安全复核 不得绕过

现在改写：
```

注意：

- few-shot 只约束 BM25 rewrite 输出，不替代 slot planning。
- 如果 `slot_question` 本身已很短，rewrite 可以保留原词并去掉疑问词，不需要强行压缩到 2-4 个词。
- 不能把 few-shot 示例写成外部常识；示例应来自当前知识库领域。

## 6. 新工作流

```text
User question
  ↓
question understanding
  ↓
upsert_answer_slots
  ↓
search_knowledge_base(slot_ids)
  ↓
write_slot_answers
  ↓
read_slot_memory(status)
  ├─ required slot 仍 pending → 对 pending slot 继续 search/write
  └─ required slots 全部 answered 或 unanswerable
       ↓
read_slot_memory(final)
       ↓
Final answer
```

任一模型轮次如果产生 `invalid_tool_calls`，`guard_invalid_tool_calls` 会在路由结束前插入短错误
ToolMessage，并跳回 model 要求重新生成合法 tool arguments。

Agent 结束前，`guard_final_xml` 作为 `@after_agent` middleware 校验最后一条 AIMessage：根标签必须为 `final_answer`，且只允许最多各一个非空的 `answerable`、`unanswerable` 子标签，不允许标签外正文、属性或嵌套标签。校验失败时仅插入一条短 HumanMessage，`jump_to="model"` 要求模型直接重写最终 XML；重试上限为一次，重试阶段禁止 search 或其他 tool call。达到上限后保留服务层健康检查作为保守兜底。

关键收敛规则：

- 未规划 slot，不得检索；检索单位永远是 slot。
- 正常路径下，未完成 required slots 不得 final。
- 检索入口只有 slot；无法拆解时，将原问题建成一个 required slot。
- 出现 `exit_prompt` 后禁止继续检索，直接读取或使用 final slot memory 生成最终回答。
- 如果检索轮数耗尽，所有 pending required slots 自动转为 unanswerable，并说明证据不足。
- final answer 必须直接回应用户原始问题，不能把 optional 或相邻证据扩展成用户未问的流程。
- final answer 不得按 slot 清单机械分段；多个 required slot 共同回答同一用户问题时应合并表达。
- 如果 final slot memory 中存在 coordination slot，先用它决定最终回答组织方式，再合并具体事实 slot；
  coordination slot 不应作为单独小标题机械输出，除非用户明确询问整体原则。
- final answer 只允许必要的一步确定性推理，不主动推导合计金额、材料清单、风险提醒或相邻流程。

## 7. 上下文预算

为避免所有槽位同时搜索导致上下文过大，采用薄检索、厚写入。

默认预算：

- required slots <= 3：每个 slot top 2，全局最多 8 个 chunk。
- required slots > 3：先检索最关键的 3 个 required slots；读取 status 后再检索剩余 pending slots。
- 单次 search result 全局 chunk 上限：8-10。
- write 后清理 raw search results。
- slot memory card 承担压缩后的长期上下文职责。

## 8. 终止与服务层校验

Prompt 规则不足以完全防止模型提前 final，因此服务层需要增加后置健康检查。

Agent 返回后，`AgenticRAGService.ask()` 检查：

- 是否存在 `answer_slots`。
- 是否还有 required slot 为 `pending`。
- 是否调用过 `read_slot_memory("final")`。
- final answer 是否有 sources，但 sources 是否来自写入过的 slot memory。

若发现 early final：

- 记录 `early_final_count`。
- 不沉淀 Knowledge Memory。
- 返回保守结果：已回答槽位照常输出，pending required slots 进入 `unanswerable`，说明尚未找到足够证据。

这不是理想最终状态，但可以防止“带着缺失槽位给出看似完整答案”。

## 9. Evaluation 与最小运行监控

### 9.1 修正评估适配

当前 agentic evaluation 只使用 `answerable`，会丢掉 `unanswerable`。

修复：

- `AgenticTaskOutput.answer` 应包含 `answerable` 和非空 `unanswerable`。
- `sources` 继续来自写入过的 slot sources。
- 保留 `cache_hit_rate`。
- 本期不新增评估指标作为验收门槛。

验收目标先聚焦现有指标：

- `reference_claim_recall`：reference 关键事实覆盖率，作为主回答覆盖指标。
- `reference_fact_f2`：严格 answer-reference 对齐诊断，不等同于一般回答正确率。
- `faithfulness`
- `non_llm_context_recall`
- `cache_hit_rate`

评估时使用同一数据集对比 Runtime RAG 基线和修复前 Agentic RAG。首要目标是让
Agentic RAG 在 `reference_claim_recall`、`faithfulness` 和 `non_llm_context_recall` 等现有可比指标上稳定高于 Runtime RAG 基线；若某个指标没有 Runtime RAG
对应字段，则至少不得低于修复前 Agentic RAG。`cache_hit_rate` 作为现有指标保留，
但不能替代回答质量验收。

### 9.2 必须保留的运行监控字段

每次 agentic run 只保留排障必需字段，不扩展成新的评估体系：

```text
answer_slots: [{slot_id, slot_question, required, status, source_count}]
final_memory_read
final_xml_retry_count
write_rejections: {
  invalid_args,
  unknown_slot,
  unknown_marker
}
early_final_blocked
cache_hit_rate
```

这些字段的用途：

- 判断 agent 是否拆出了正确 slot。
- 判断 final 前是否读取过 final slot memory。
- 判断是否触发过最终 XML 格式重试。
- 判断 write 失败是参数错误、未知 slot 还是未知 marker。
- 判断服务层是否拦截了提前 final。
- 判断缓存命中是否异常下降。

### 9.3 后置诊断指标

以下指标不作为本期实现范围，只在现有指标超过基线后再考虑：

```text
slot_coverage_rate
required_slot_answered_rate
invalid_write_count
early_final_count
source_precision_by_slot
```

后置原因：

- 当前优先级是修复 agent workflow，让现有 RAGAS / non-LLM 指标高于基线。
- 诊断指标会增加实现和评估维护成本，容易把目标从“回答质量提升”转移到“观测面扩大”。
- 必需排障能力已经由第 9.2 的运行监控字段覆盖。

## 10. 示例

### 10.1 连续 4 小时无法联系

规划槽位：

```text
attendance_exception_definition
attendance_employee_followup
manager_followup_boundary
```

期望行为：

- 回答“未请假且连续 4 小时无法联系会被标记为考勤异常”。
- 回答“当日通过团队沟通工具说明原因，24 小时内补交请假或异常说明”。
- 不引入突然离职、权限回收、HR/IT 失联处理，除非用户明确问到员工持续失联或交接风险。

### 10.2 L3 上海出差住宿超标

规划槽位：

```text
lodging_standard_shanghai
overlimit_policy
role_self_approval_constraint
```

期望行为：

- 召回差旅住宿标准。
- 召回超标审批和例外条件。
- 召回 L3-L4 不可审批本人申请、本人申请不得本人审批。
- 最终回答说明：L3 身份不改变住宿标准；也不能审批本人超标申请。

## 11. 文件影响

### 11.1 范围自检结论

本次复查发现，原 spec 有几类改动范围写得不够清楚，现已在下表补齐：

| 原先不清楚的范围 | 澄清后的设计边界 |
|---|---|
| 状态模型只写“增加字段”，未说明旧字段关系 | `answer_slots` / slot memory 成为 source of truth；旧 `sub_queries` / `mastered_info` 不再驱动新工作流，最多作为迁移期内部兼容字段 |
| 运行观测写成评估扩展 | 本期不新增评估指标，只保留第 9.2 的最小运行监控字段 |
| `service.py` 只写“补充运行输出” | 明确为注册 slot tools、初始化 slot state、final 前健康检查、Knowledge Memory 沉淀保护、输出最小监控字段 |
| prompt 文件只列 `agentic_system.md` | `prompts.py` 也需要更新 `exit_prompt` 与 slot memory helper，避免继续引用旧草稿记忆 |
| evaluation 范围含糊 | 只改 `experiment.py` 的 agentic adapter 拼接 answerable/unanswerable；不扩展 `AgenticTaskOutput` 来持久化新诊断字段 |
| 测试范围过宽 | 单元测试按 models/tools/service/prompts/evaluation adapter 拆；集成测试只覆盖两个失败样本和 early final 守卫 |

需要重设计或修改：

| 文件 | 明确改动内容 |
|---|---|
| `src/knowflow/agentic_rag/models.py` | 增加 `AnswerSlot` / slot memory card 结构；在 agent state 中加入 `answer_slots`、slot memory、`final_memory_read`、最小监控字段；修正 active marker map 的清空 reducer，确保 write 后旧 marker 不能复用；`source_pool` 使用有序去重 reducer，承载所有已召回 chunk；旧 `sub_queries` / `mastered_info` 不再作为新流程 source of truth |
| `src/knowflow/agentic_rag/middleware.py` | 保留 `@dynamic_prompt` 注入 Knowledge Memory；新增 `@after_model` invalid tool-call guard；新增 `@after_agent` final XML guard，对不合法终端 XML 插入短 HumanMessage 并一次 `jump_to="model"` 重试 |
| `src/knowflow/agentic_rag/tools.py` | 新增 `upsert_answer_slots`、`read_slot_memory`；把 `search_knowledge_base` 改为接收 `slot_ids` 并从 state 读取 `slot_question`，并把每轮返回的全部去重 chunk 写入 `source_pool`；把 `write_answer(indexes, ...)` 替换为 `write_slot_answers(slot_ids, statuses, answers, markers=None)`；write 返回短确认并清理 raw search ToolMessage；docstring 写清 runtime 注入、answer JSON 安全约束和 marker 可选；工具函数体不因已解析成功的 answer 标点拒绝写入 |
| `src/knowflow/agentic_rag/service.py` | 注册新的 slot tools 和两个 middleware；声明 `AgenticRAGContext` / `context_schema`，让 middleware 读取 `runtime.context` 时不触发 context 序列化告警；初始化 slot state 和最小监控字段；final 后检查 pending required slot、`final_memory_read` 和 sources 来源；在健康 final memory 后以同一模型执行无历史的 clean final synthesis；early final 时不沉淀 Knowledge Memory，并把缺口写入 `unanswerable` |
| `src/knowflow/agentic_rag/prompts.py` | 更新 `exit_prompt`：出现后禁止 search，只允许读取或使用 final slot memory；移除或替换旧 `format_draft_memory` 的使用路径，提供 slot memory XML helper 给 `read_slot_memory` 复用；定义 clean final synthesis 的静态 prompt 与仅含原问题、final slot memory 的动态输入 |
| `configs/prompts/agentic_system.md` | 改为槽位状态机 few-shot：question understanding、slot planning、slot-only search、slot write/read、`exit_prompt` 终止规则、XML 标签定义；不在 prompt 中重复 tool contract |
| `configs/prompts/rewrite_bm25.md` | 从纯规则改为 few-shot BM25 查询重写 prompt |
| `src/knowflow/evaluation/experiment.py` | 修正 agentic adapter：`answer` 合并 `answerable` 和非空 `unanswerable`，`sources` 来自系统自动注入的全量 `source_pool`，继续输出 `cache_hit_rate`；不新增 slot 诊断指标 |
| `tests/unit/agentic_rag/test_models.py` | 覆盖 slot state、marker map 清空、final_memory_read、最小监控字段默认值 |
| `tests/unit/agentic_rag/test_tools.py` | 覆盖 slot 规划、slot-only search、candidate_slots XML、slot batch write、read_slot_memory、write 拒绝路径 |
| `tests/unit/agentic_rag/test_service.py` | 覆盖工具注册、early final 守卫、Knowledge Memory 沉淀保护、sources 只来自系统维护的 `source_pool` |
| `tests/unit/agentic_rag/test_prompts.py` | 覆盖 agentic system prompt 顶层结构、question understanding、few-shot、`exit_prompt`、XML 标签说明 |
| `tests/unit/evaluation/` | 覆盖 agentic adapter 合并 answerable/unanswerable，且不要求后置指标字段 |
| `tests/integration/test_agentic_rag.py` | 增加两条失败样本回归和 early final 回归 |

保持不变：

| 文件或模块 | 原因 |
|---|---|
| `src/knowflow/retrieval/` | 检索能力已能覆盖失败样本，问题在 agent workflow |
| `src/knowflow/runtime/` | Runtime RAG 是对照管线，不参与本次修复 |
| `src/knowflow/indexing/` | chunk 与索引结构无需调整 |
| `src/knowflow/evaluation/models.py` | 现有 `AgenticTaskOutput.answer/sources/cache_hit_rate` 足够承载本期评估输出，不为后置诊断指标扩展模型 |
| Knowledge Memory 默认配置 | 当前评估中已关闭，不作为本次修复核心 |

## 12. 验证计划

单元测试：

1. `upsert_answer_slots` 拒绝长度不一致、重复 slot_id、非法 slot_id。
2. `search_knowledge_base` 拒绝不存在 slot_id。
3. `search_knowledge_base` 返回扁平去重 XML，并在 chunk 中写入 `candidate_slots`。
4. `write_slot_answers` 拒绝未知 slot、未知 marker 和长度不一致，允许 answered 不带 marker。
5. `write_slot_answers` 成功后不返回完整草稿记忆，并清理 raw search ToolMessage。
6. `read_slot_memory(status/full/final)` 返回不同粒度内容，并在 final 模式设置状态。
7. marker 生成不跨轮冲突，清空 active marker map 后旧 marker 不可再写入。
8. BM25 rewrite prompt 示例覆盖关键槽位约束，且输出不包含解释性文本。
9. 需要读写 state 的 tools 在 Python 签名中接收 `runtime`，但 agent-facing 参数和 prompt 示例不暴露 `runtime`。
10. 每个 tool docstring 明确 agent-facing args、runtime 注入、state 副作用、返回格式、失败处理和禁止事项。
11. `candidate_slots` 使用 `<slot id="..." question="..." />` 属性式格式，不使用嵌套 `<slot_question>` 子标签。
12. `configs/prompts/agentic_system.md` 明确定义 `<search_results>`、`<candidate_slots>`、`<slot_memory>` 的语义。
13. Agentic system prompt 包含指定顶层结构：Role、Hard Boundaries、Workflow State Machine、Question Understanding Rules、Slot Planning Rules、Search Rules、Write Slot Memory Rules、Read Memory And Final Rules、XML Tags、Few-shot Examples、Final Answer Format。
14. Agentic system prompt 使用 3 个完整 few-shot 覆盖多约束拆槽位、相邻政策排除、回答焦点锚定和 required slot 未完成不得 final，写入细节使用 micro-example。
15. Agentic system prompt 明确 simple fact slot 写入尺度为 180-300 字。
16. Agentic system prompt 明确 `exit_prompt` 终止规则：禁止继续 search，只能基于 final slot memory 回答。
17. 文档明确检索入口只有 slot；无法拆解的问题必须建成一个 required slot。
18. Agentic system prompt 明确 final answer 必须回到用户原始问题整合表达，不暴露 slot 结构。
19. Agentic system prompt 明确 final answer 采用短、准、少发挥风格，不主动计算或补充证据外建议。
20. Agentic system prompt 和 `write_slot_answers` docstring 明确 answer 标点限制，避免复杂转义字符导致 tool args JSON 解析失败。
21. `guard_invalid_tool_calls` 对已注册 tool 的 `invalid_tool_calls` 返回短错误 ToolMessage 和 `jump_to="model"`，未知 tool 不触发循环。
22. Agentic system prompt 明确多任务、流程边界、审批确认、安全复核或审计记录问题必须规划 required coordination slot，且该规则不改变 tool contract。
23. Agentic system prompt 明确 fact slot 原子性、coordination slot 不承载具体制度事实，以及 `candidate_slots` 只是召回来源提示。
24. `write_slot_answers` docstring 明确 marker 是可选调试线索，source_pool 由 search 自动沉淀，answer 必须由已召回 chunk 原文直接支持。
25. Agentic system prompt 明确 `upsert_answer_slots` 前必须完成问题理解补全，展开指代、识别回答焦点主体，并保证每个显式任务实体被焦点锚定后的 required slot 覆盖。

集成测试：

1. “连续 4 小时无法联系”样本：召回正确证据后，不得引入突然离职、权限回收等无关流程。
2. “L3 上海出差住宿超标”样本：必须覆盖住宿标准、超标处理、本人不可审批三个 required slots。
3. 构造无关召回样本：相邻政策被召回但不能写入无对应 slot 的 final answer。
4. 构造 early final 样本：pending required slot 存在时，服务层不得沉淀 Knowledge Memory，并将缺口写入 `unanswerable`。
5. 构造非法终端 XML 样本：`@after_agent` 应在不检索、不调用工具的前提下要求模型重写一次。
6. 构造健康 final slot memory：clean final 调用只能接收原问题和 final slot memory，不得收到 raw chunk 或 Agent 历史；required slot pending 时不得调用。

评估验证：

- 使用同一评估集对比 Runtime RAG 基线、修复前 Agentic RAG、修复后 Agentic RAG。
- 验证修复后 Agentic RAG 的 `reference_claim_recall`、`faithfulness`、`non_llm_context_recall`、`cache_hit_rate` 高于对应基线；`reference_fact_f2` 仅用于观察严格对齐风险；若某项没有 Runtime RAG 对应字段，则至少不得低于修复前 Agentic RAG。
- 不把 slot coverage 等后置指标作为本期验收项。

## 13. 设计取舍

选择槽位驱动，而不是继续强化 prompt：

- prompt-only 改动快，但无法阻止不存在 index、提前 final 和证据错配。
- slot_id + tool 校验能把自由推理约束成可观测、可测试的状态机。

保留 batch write，而不是单槽位 write：

- 单槽位 write 更简单，但每次 write 如果返回草稿，会造成上下文膨胀。
- batch write 配合独立 `read_slot_memory`，能减少 tool message 噪声。

保留扁平 XML，而不是按 slot 分组返回：

- 当前扁平 XML 已经能全局去重。
- 按 slot 分组会重复 chunk，增加上下文压力。
- `candidate_slots` 能保留 slot 可解释性，同时不重复原文。

把 slot memory answer 写厚一点：

- raw search result 会被清理。
- final answer 只能依赖 slot memory。
- 因此 slot memory card 必须保留足够事实，而不是一句短摘要。
