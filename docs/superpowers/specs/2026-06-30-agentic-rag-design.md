# Agentic RAG 流水线优化设计

Status: Accepted
Last Updated: 2026-07-03
Owner: KnowFlow

## 1. 背景与动机

### 当前问题

当前 RAG 流水线为一次性检索-生成模式：

```
Question → [可选:Query Rewriting] → Retrieval(4种策略) → Top-N Context → LLM判断 → Answer
```

在以下场景效果不佳：
- 用户问题包含多个子问题时，单次检索难以覆盖全部证据
- 跨 chunk 的信息整合能力不足
- 系统缺乏可解释的推理链，亮点不足

### 优化目标

将流水线从"一次性检索-生成"升级为"Agentic 证据驱动的迭代研究"模式，让 LLM 像人类研究员一样：自主拆解问题 → 检索证据 → 记录发现 → 发现缺口 → 补充检索 → 最终回答。

## 2. 核心设计

### 流水线变换

```
旧: Question → Retrieval → Top-N → LLM判断 → Answer

新: Question → Agentic Loop:
       ├─ LLM 假设性自问，拆解子问题
       ├─ search_knowledge_base: 并发检索原始 chunk（不经过 LLM 生成）
       ├─ write_answer: LLM 分析 chunk 后逐个记录掌握情况
       ├─ LLM 查看草稿记忆中的缺口
       │   ├─ 缺口可拆解 → 继续循环（已查问题自动去重）
       │   ├─ 缺口不可拆解 → 标注"无法回答"
       │   └─ 全部子问题已有结果（明确有证据或无证据）→ 生成最终回答
       ├─ 达到 max_rounds 时 @dynamic_prompt 拼接结束提示，要求 Agent 优雅退出
       └─ 输出 FinalAnswer（answerable + unanswerable + sources）
```

### 模块结构

```
src/knowflow/agentic_rag/
├── __init__.py
├── service.py          # AgenticRAGService — create_agent 封装
├── tools.py            # search_knowledge_base + write_answer
├── middleware.py        # @dynamic_prompt 草稿记忆 + Knowledge Memory 注入
├── models.py            # KnowFlowAgentState, FinalAnswer
├── knowledge_memory.py  # KnowledgeMemoryService — 长期知识记忆
└── prompts.py           # 静态 system prompt 模板
```

### 与现有模块的关系

```text
Ask API → AgenticRAGService (新增)
              ├── create_agent (LangChain 1.0)
              ├── @dynamic_prompt middleware (新增)
              │     ├── 草稿记忆注入
              │     └── Knowledge Memory 注入
              ├── search_knowledge_base tool (新增)
              │     └── RetrievalService.retrieve_async() (不变)
              ├── write_answer tool (新增)
              └── KnowledgeMemoryService (新增)
                    └── 独立 Chroma collection: knowflow_knowledge_memory

RuntimeRAGService (不变，继续服务 Evaluation pipeline)
```

## 3. 技术栈

| 组件 | 技术 | 说明 |
|---|---|---|
| Agent 编排 | `langchain.agents.create_agent` | LangChain 1.0 统一入口，内置基于 LangGraph 的 agentic loop |
| 动态提示词 | `@dynamic_prompt` middleware | `before_model` 钩子，每轮调用前动态拼接草稿记忆 + 知识记忆 |
| 状态管理 | 自定义 `AgentState` | `state_schema=KnowFlowAgentState`，`sub_queries` + `mastered_info` |
| Tool 状态更新 | `runtime.state` 直接修改 | 工具直接操作 `runtime.state`（mutable dict），返回字符串作为 ToolMessage |
| 结构化输出 | `response_format=FinalAnswer` | Pydantic 约束 LLM 最终输出 |
| 并发检索 | `asyncio.gather` | 多个子问题并发调用 `RetrievalService.retrieve_async()` |
| 去重 | 轻量 LLM 语义判断（`SUNFEI_MODEL="lite"`） | 与 `sub_queries` 中已有子问题语义相同则跳过 |
| 知识记忆 | 独立 Chroma collection | 向量相似度查询（仅 embedding 匹配，不经过 RRF/重排） |
| 级联删除 | `chunk_ids` 回溯 | 知识库更新时按 chunk_id 级联失效记忆 |

## 4. 数据模型

### KnowFlowAgentState（内部状态）

```python
from langchain.agents import AgentState

# AgentState is a TypedDict in LangChain 1.x, not a Pydantic BaseModel.
# Fields use plain type annotations; defaults are supplied at call sites.
class KnowFlowAgentState(AgentState):
    sub_queries: list[str]              # 累积所有子问题
    mastered_info: list[str]            # 累积掌握信息（下标与 sub_queries 一一对应）
    source_pool: list[str]              # 累积已引用的 chunk_id（供 Knowledge Memory 沉淀）
    marker_to_chunk_id: dict[str, str]  # 当前轮 marker → chunk_id 映射（每轮清空）
    remaining_searches: int             # 剩余允许的检索次数（从 config.max_rounds 初始化，工具中递减）
```

- `sub_queries[i]` ↔ `mastered_info[i]` 通过下标映射
- 初始值为空列表；`remaining_searches` 由 `AgenticRAGService` 从 `config.max_rounds` 初始化
- 新子问题追加时，`mastered_info` 对应位置填入 `"[待查证]"` 占位
- `write_answer` 用实际内容替换占位符，同步将 markers 解析后的 chunk_id 写入 `source_pool`
- `marker_to_chunk_id` 由 `search_knowledge_base` 装载，`write_answer` 消费后清空
- `remaining_searches` 由 `search_knowledge_base` 每调用一次递减 1，降至 0 时 `@dynamic_prompt` 注入退出提示

### FinalAnswer（LLM 输出）

```python
from pydantic import BaseModel, Field

class FinalAnswer(BaseModel):
    answerable: str = Field(
        description="基于已掌握证据可以直接回答的部分。若完全无法回答，写'当前知识库无法回答此问题'"
    )
    unanswerable: str | None = Field(
        default=None,
        description="无法回答的部分及原因。若所有子问题均可回答，填 None"
    )
    sources: list[str] = Field(
        default_factory=list,
        description="证据来源列表，每项格式：'[文档标题] 原文引用内容'"
    )
```

## 5. 中间件

Agent 使用两个中间件，按顺序注册：

### 5.1 @dynamic_prompt — 草稿记忆 + Knowledge Memory + 终止提示

```python
from langchain.agents.middleware import dynamic_prompt

def build_system_prompt(base_prompt: str, state: dict, context: dict) -> str:
    """核心逻辑 — 可直接单测，不依赖 middleware 框架。"""
    result = base_prompt

    # 拼接草稿记忆
    draft = format_draft_memory(
        state.get("sub_queries", []),
        state.get("mastered_info", []),
    )
    if draft:
        result += "\n\n" + draft

    # Knowledge Memory — AgenticRAGService 预先查询并注入 context
    memories = context.get("knowledge_memories")
    if memories:
        result += "\n\n" + format_memories_xml(memories)

    # 终止提示 — 由 state.remaining_searches 控制（工具中递减）
    if state.get("remaining_searches", 0) <= 0:
        result += _EXIT_PROMPT

    return result


@dynamic_prompt
def inject_draft_memory(request):
    """Middleware — @dynamic_prompt 返回 AgentMiddleware 实例（非可调用函数）。"""
    return build_system_prompt(
        base_prompt=request.system_prompt,
        state=request.state,
        context=request.runtime.context,
    )

_EXIT_PROMPT = """

---

## ⚠️ 检索轮数已达上限

你已用完配置允许的最大检索轮数。请**立即**基于当前草稿记忆中的掌握信息，
生成 FinalAnswer 并结束。**不得再调用任何 tool**。未解决的待查证项在 unanswerable 中如实告知用户。"""
```

每次 LLM 调用前触发，`request.system_prompt` 获取静态 prompt 后按顺序拼接：草稿记忆 → Knowledge Memory → 终止提示（如触发）。

退出条件从 `rounds >= max_rounds` 改为 `state.remaining_searches <= 0`：`search_knowledge_base` 每次调用递减该值，空轮时仍会消耗计次但 LLM 无需感知回合计数。

`request.runtime.context` 中的 `question`、`knowledge_memories` 由 `AgenticRAGService.ask()` 注入。

### 5.2 草稿记忆格式

```markdown
## 草稿记忆

| # | 子问题 | 掌握情况 |
|---|--------|---------|
| 0 | 差旅报销金额上限是多少？ | 国内差旅住宿上限500元/晚，一线城市700元/晚。[待查证：交通费报销标准] |
| 1 | 超出上限需要谁审批？ | 无法回答此问题：知识库中未找到审批人相关信息，无法进一步拆分 |
| 2 | 超额审批流程 | 超额需部门总监审批，超过2倍需副总审批 |
```

### Knowledge Memory 注入格式

```xml
<knowledge_memories>
  <memory similarity="0.94">
    <question>公司差旅报销上限是多少？超出谁来批？</question>
    <answerable>根据公司差旅制度，住宿标准为...</answerable>
    <unanswerable>None</unanswerable>
    <sources>[差旅报销制度 v1] 第3.2条: ...</sources>
  </memory>
</knowledge_memories>
```

## 6. Tools

### search_knowledge_base

- **参数**: `sub_queries: list[str]`
- **内部流程**:
  1. 从 `KnowFlowAgentState` 读取当前 `sub_queries`，计算起始偏移
  2. 去重：用轻量 LLM（`SUNFEI_MODEL="lite"`）对每个新子问题与 `sub_queries` 中已有子问题做语义比较，语义相同的跳过，重复项单独告知 LLM
  3. 追加新子问题到 `sub_queries`，对应 `mastered_info` 写入 `"[待查证]"` 占位
  4. `asyncio.gather` 并发调用 `RetrievalService.retrieve_async()`，不经过 LLM 生成
  5. 为每个 chunk 分配 marker（如 `[c0]`、`[c1]`），写入 `marker_to_chunk_id` 映射
  6. 返回结构化原始 chunk（每个 chunk 带 marker 标记），同时 `remaining_searches` 递减 1
  7. 直接修改 `runtime.state`（TypedDict），返回 XML 字符串作为 `ToolMessage.content`

- **返回格式**: 按子问题分组的 XML，每个 chunk 带 `marker` 属性。重复项在 `duplicates_skipped` 区块提示。

```xml
<search_results>
  <sub_query index="0" query="差旅报销金额上限是多少？">
    <chunks_retrieved>2</chunks_retrieved>
    <chunk marker="[c0]" doc_id="a1b2" title="差旅报销制度" score="0.92">
      第3.2条：国内差旅住宿费上限为500元/晚...
    </chunk>
    <chunk marker="[c1]" doc_id="a1b2" title="差旅报销制度" score="0.87">
      一线城市（北上广深）住宿标准上浮至700元/晚...
    </chunk>
  </sub_query>
</search_results>
```

Agent 通过 marker 引用 chunk，系统层通过 `marker_to_chunk_id` 映射到真实 chunk_id。Agent 无法直接接触 chunk_id。

### write_answer

- **参数**: `indexes: list[int]`, `answers: list[str]`, `markers: list[list[str]]`
- `indexes[i]` ↔ `answers[i]` ↔ `markers[i]` 三维对应
- **职责**: 批量写入掌握情况 + 解析 marker 写入 source_pool
- **写入规则**:
  - chunk 足够 → 写出完整答案
  - 部分信息 → 写已知部分，末尾用 `[待查证: XXX]` 标注具体缺口
  - 无信息且无法拆分 → 写 `"无法回答此问题：<原因>"`
- **内部**:
  1. 根据 `markers` 查询 `marker_to_chunk_id` 映射，解析为 chunk_id
  2. 将 chunk_id 去重后追加到 `source_pool`
  3. 清空 `marker_to_chunk_id`（为下轮检索准备干净的标记空间）
  4. 清空所有 `search_knowledge_base` 的 `ToolMessage.content`：使用 `RemoveMessage` 删除旧消息 + 重新插入 `ToolMessage(content="[已记录到草稿记忆]")`，保留 tool_call_id 配对不破坏
  5. 直接修改 `runtime.state` 写入上述变更，返回确认字符串

### Marker 容错

- Agent 漏传 marker → 该 answer 不贡献 chunk_id，沉淀判断时按实际 source_pool 数量
- Agent 传了不存在的 marker → tool 过滤，不存在的静默忽略
- Agent 所有 answer 都无 marker → source_pool 为空，该次回答不满足 ≥2 chunk 的沉淀条件

## 7. 三条核心规则

### 规则 1：部分证据写入 + 缺口标注

LLM 在 `write_answer` 中自然语言标注缺口：

```
write_answer(
    indexes=[0],
    answers=["住宿500元/晚，一线城市700元/晚。[待查证：交通费报销标准是否与住宿标准一致]"],
    markers=[["[c0]", "[c1]"]]
)
```

### 规则 2：重复检索拦截

`search_knowledge_base` 内部用轻量 LLM 做语义去重，与 `sub_queries` 中已有子问题语义相同的拒绝检索。返回结果中通过 `duplicates_skipped` 区块提示 LLM 检查已有记录或拆分问题。

### 规则 3：无法拆解时标注

当问题已检索过、chunk 无法回答、也无法进一步拆分时，LLM 写入：

```
write_answer(
    indexes=[1],
    answers=["无法回答此问题：知识库中未找到审批人相关信息，该问题无法进一步拆分"],
    markers=[[]]     # 无 chunk 可引用
)
```

## 8. 静态 System Prompt

```markdown
# Role
你是 KnowFlow 企业知识库的智能研究助手。你的任务是通过假设性自问、
检索证据、记录发现、迭代补全缺口，最终基于掌握的证据如实回答用户问题。

# Evidence Boundary
- 你只能依据检索到的 chunk 内容进行判断和回答
- 不得使用外部知识、常识补全、未经检索支持的推测
- 不得将检索结果中没有明确给出的信息写入回答

# Workflow
1. 拆解用户问题为子问题列表：要完整回答，我需要知道哪些信息？
2. 调用 search_knowledge_base 检索
3. 逐个分析检索结果，调用 write_answer 记录掌握情况
4. 查看草稿记忆中的缺口：
   a. 可拆解为新子问题 → 回到步骤2
   b. 无法拆解 → write_answer 标注"无法回答此问题：<原因>"
   c. 全部子问题已有结果（明确有证据或无证据）→ 进入步骤5
5. 生成最终回答

# XML 标签说明

## search_knowledge_base 返回格式
```xml
<search_results>
  <sub_query index="0" query="子问题文本">
    <chunks_retrieved>N</chunks_retrieved>
    <chunk marker="[c0]" doc_id="..." title="文档标题" score="0.92">chunk 原始内容</chunk>
    <chunk marker="[c1]" doc_id="..." title="文档标题" score="0.87">chunk 原始内容</chunk>
  </sub_query>
  <duplicates_skipped>
    <query>重复的子问题文本</query>
    <hint>该问题已检索过，请检查草稿记忆或拆分为更细的子问题</hint>
  </duplicates_skipped>
</search_results>
```

- `marker` 是 chunk 的唯一标记，用于在 write_answer 中引用
- `duplicates_skipped` 仅在存在重复子问题时出现

## knowledge_memories 格式（由系统自动注入）
```xml
<knowledge_memories>
  <memory similarity="0.94">
    <question>历史用户问题</question>
    <answerable>历史回答内容</answerable>
    <unanswerable>None</unanswerable>
    <sources>证据来源</sources>
  </memory>
</knowledge_memories>
```

- 仅当历史相似问题命中时注入，无命中则不出现
- 内容为历史沉淀记录的原文，非当前检索结果

# 强制记录规则
- **禁止在子问题 Q&A 未完成时直接生成最终回答**
- 草稿记忆中存在 `[待查证]` 占位符时，必须继续检索或标注无法回答
- 必须确保所有子问题都通过 write_answer 记录后，才能输出 FinalAnswer

# 部分回答规则
- 即使用户问题无法完整回答，也必须告知当前掌握的证据
- 能回答的部分给出明确答案，不能回答的部分如实说明无证据
- 若存在知识库可能支持的相似问题，可在末尾提及供用户参考

# 终止规则
- 当 system prompt 中出现"检索轮数已达上限"提示时，必须立即基于当前掌握的信息生成最终回答，不得再进行检索或写入操作
- 收到该提示后，即使存在未解决的待查证项也应优雅退出，如实告知用户当前掌握情况和无法回答的部分
```

## 9. create_agent 组装

```python
from langchain.agents import create_agent

self._agent = create_agent(
    model=llm,                           # ChatOpenAI 实例
    tools=[search_knowledge_base, write_answer],
    system_prompt=STATIC_PROMPT,         # 从 configs/prompts/agentic_system.md 加载
    state_schema=KnowFlowAgentState,     # TypedDict，继承 AgentState
    middleware=[inject_draft_memory],    # @dynamic_prompt 返回的 AgentMiddleware 实例
    response_format=FinalAnswer,         # Pydantic BaseModel 约束结构化输出
)
```

`search_knowledge_base` 和 `write_answer` 均为工厂函数返回的闭包，已在构造时注入了 `retrieval_service`、`dedup_llm` 等依赖。

## 10. 完整调用示例

```
用户: "公司差旅报销上限是多少？超出谁来批？"

Round 1:
  LLM → search_knowledge_base(["差旅报销金额上限", "超出差旅上限审批人"])
  Tool → state: sub_queries=添加2项, mastered_info=添加2个[待查证]
  Tool → 并发检索原始 chunk，返回结构化结果
  LLM → write_answer(
           indexes=[0, 1],
           answers=["住宿500元/晚，一线700元。[待查证：交通费报销标准]", "部门总监审批，超过2倍需副总审批。"],
           markers=[["[c0]", "[c1]"], ["[c1]"]]
         )
  Tool → marker 解析 → source_pool: ["id_abc", "id_def"]
  Tool → 清空 marker_to_chunk_id

Round 2:
  @dynamic_prompt → 注入草稿记忆（含已掌握的答案，上一轮 write_answer 已清空 chunk 内容）
  LLM → search_knowledge_base(["差旅交通费报销标准"])
  Tool → state: sub_queries=追加1项, mastered_info=追加[待查证]
  Tool → marker_to_chunk_id: ["[c0]"→id_ghi]（新标记空间）
  Tool → 去重通过，检索，返回 chunk
  LLM → write_answer(
           indexes=[0],
           answers=["住宿500元/晚，一线700元；交通费实报实销，高铁二等座。"],
           markers=[["[c0]"]]
         )
  Tool → marker 解析 → source_pool: ["id_abc", "id_def", "id_ghi"]
  LLM → 全部完成 →

输出:
  FinalAnswer(
    answerable="根据公司差旅制度，住宿标准为...交通费实报实销..."
    unanswerable=None
    sources=["[差旅报销制度 v1] 第3.2条...", "[差旅报销制度 v1] 第4.1条..."]
  )

沉淀: len(sources)=2 >= 2 → 写入 Knowledge Memory
```

## 11. Knowledge Memory（长期知识记忆）

以用户一次完整提问为单位，将跨 chunk 推理结果沉淀为长期知识记忆，供后续提问复用。

### 沉淀条件

- 该次回答引用了 **≥ 2 个 chunk**，过滤单 chunk 即可回答的简单问题
- 由 `AgenticRAGService` 在 Agent 返回后判断：`len(state.source_pool) >= 2`

### 存储结构

```
独立 Chroma collection: knowflow_knowledge_memory
  与主检索索引隔离，仅用于长期知识记忆的向量匹配

每条记忆:
  id: 唯一标识
  document: 原始用户问题（作为 embedding 输入）
  embedding: 问题文本的向量
  metadata:
    answerable: str       # 可直接回答的部分
    unanswerable: str | None
    sources: list[str]    # 证据来源（FinalAnswer.sources，已剥离 marker）
    chunk_ids: list[str]  # 从 state.source_pool 读取（用于级联删除）
    created_at: datetime
```

### 记忆查询与注入

每次新提问时，`@dynamic_prompt` 查询 Knowledge Memory：

1. 用户问题做 embedding → 在 `knowflow_knowledge_memory` 中做向量相似度查询（仅向量匹配，不经过 RRF/重排），取 top-3
2. 命中（超过 `similarity_threshold`）→ 用 XML 标签包裹，拼接入 system prompt

查询逻辑封装在 `KnowledgeMemoryService` 中，`@dynamic_prompt` 通过 `request.runtime.context` 访问。

### 级联删除

级联删除作为 re-index 流程的内置步骤，与索引重建一起作为原子操作完成：

1. `IndexingService` 执行 re-index，产出 `affected_chunk_ids`（被替换/删除的 chunk 列表）
2. 查询 `knowflow_knowledge_memory` 中 `metadata.chunk_ids` 包含任一 `affected_chunk_ids` 的记忆
3. 删除对应记忆
4. re-index + 记忆清理全部完成后，才将新索引标记为生效，避免查询命中已失效的记忆

## 12. 配置

### YAML 配置

```yaml
# configs/config.yaml 新增
agentic_rag:
  enabled: true
  max_rounds: 3
  model:
    provider: openai
    model: claude-sonnet-4-6
  knowledge_memory:
    enabled: true
    similarity_threshold: 0.85   # 向量相似度阈值
    memory_top_k: 3              # 每次查询最多注入的记忆条数
    min_chunk_count: 2           # 最少引用 chunk 数才沉淀
```

### Python 配置类

```python
class KnowledgeMemoryConfig(ConfigModel):
    enabled: bool = True
    similarity_threshold: float = Field(default=0.85, gt=0.0, le=1.0)
    memory_top_k: int = Field(default=3, ge=1, le=10)
    min_chunk_count: int = Field(default=2, ge=1)


class AgenticModelConfig(ConfigModel):
    """轻量模型配置 — 仅 provider + model，不需要 prompt_id / context_window。"""
    provider: str
    model: str


class AgenticRAGConfig(ConfigModel):
    enabled: bool = True
    max_rounds: int = Field(default=3, ge=1, le=10)
    model: AgenticModelConfig
    knowledge_memory: KnowledgeMemoryConfig = Field(default_factory=KnowledgeMemoryConfig)
```

> 使用 `AgenticModelConfig` 而非现有 `LLMConfig`：`LLMConfig` 要求 `prompt_id` 和 `context_window`，但 agentic RAG 的 system prompt 由 `@dynamic_prompt` 动态生成，无需模板 ID。

## 13. 验证计划

1. **单轮简单问题**: 拆解 1-2 个子问题，一轮完成，验证 FinalAnswer 正确
2. **多轮复杂问题**: 验证缺口检测 → 补充检索 → write_answer 循环
3. **去重拦截**: 相同子问题二次检索被拒绝
4. **完全无证据**: 知识库无相关内容时，unanswerable 正确填充
5. **部分可回答**: 混合场景（如"我是谁？他又是谁？"），answerable 回答知道的，unanswerable 标注无证据的
6. **与现有系统兼容**: Evaluation pipeline 仍使用 RuntimeRAGService，不受影响
7. **Knowledge Memory 沉淀**: ≥2 个 chunk 的回答正确写入，单 chunk 回答正确跳过
8. **Knowledge Memory 复用**: 相似问题命中缓存，@dynamic_prompt 正确注入记忆 XML
9. **级联删除**: 知识库更新后，受影响 chunk 的记忆被级联删除

## 14. 文件变更清单

### 新增文件
- `src/knowflow/agentic_rag/__init__.py`
- `src/knowflow/agentic_rag/service.py`
- `src/knowflow/agentic_rag/tools.py`
- `src/knowflow/agentic_rag/middleware.py`
- `src/knowflow/agentic_rag/models.py`
- `src/knowflow/agentic_rag/prompts.py`
- `src/knowflow/agentic_rag/knowledge_memory.py`
- `configs/prompts/agentic_system.md`

### 修改文件
- `src/knowflow/config.py` — 新增 `AgenticRAGConfig`、`KnowledgeMemoryConfig`
- `configs/config.yaml` — 新增 `agentic_rag` 配置项
- `docs/ARCHITECTURE.md` — 更新架构图

### 不变文件
- `src/knowflow/runtime/` — 全部不变
- `src/knowflow/retrieval/` — 全部不变
- `src/knowflow/evaluation/` — 全部不变
- `src/knowflow/ask/` — 适配（后续实现规划阶段确定）
