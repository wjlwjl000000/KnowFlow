# 数据结构

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 v1 核心数据结构。

## 当前决策

## 后端数据模型与校验

v1 后端跨模块传递、API 输入输出和持久化对象必须使用 Pydantic model 校验，不应在模块边界传递裸 `dict`。

必须建模的对象：

- `DocumentMetadata`
- `Chunk`
- `RetrievalQuery`
- `RetrievalCandidate`
- `AuthorityRankingItem`
- `SelectedChunk`
- `AccessFilterTrace`
- `ContextBuildingTrace`
- `GenerationAttempt`
- `GenerationTrace`
- `TraceStageStatuses`
- `Trace`
- `AskRunResponse`
- `TraceResponse`
- `Citation`
- `LLMAnswerOutput`
- `AnswerOutput`
- `GoldenCase`
- `EvaluationRun`
- `EvaluationRunMetrics`
- `EvaluationCaseResult`
- `RunPreset`
- `FallbackPolicy`
- `PromptRegistryEntry`
- `PromptRegistry`
- `RagasConfig`
- `ObservabilityConfig`
- `TokenUsage`
- `ErrorInfo`
- `ExternalObservabilityRef`

不要求建模的对象：

- 模块内部临时变量。
- 只在单个函数内部使用的中间结构。
- 前端现场计算的视图状态，例如 display score、Pareto frontier 和指标权重。

核心校验规则：

- `authority_level` 必须限定为 `official_policy`、`process_guide`、`api_reference`、`faq`。
- `response_type` 必须限定为 `grounded_answer`、`partial_evidence`、`no_evidence`、`cannot_execute`。
- `retriever_type` 必须限定为 `keyword`、`vector`、`hybrid`。
- `access_roles` 不能为空。
- v1 允许的角色为 `employee`、`manager`、`hr`、`finance`、`it_admin`、`security`、`developer`、`agent_runtime` 和 `admin`。
- `user_role` 和每个 `access_roles` 值都必须属于 [配置管理](08_configuration_management.md) 中定义的角色注册表。
- 分数字段必须在 `0.0 - 1.0` 范围内，包括 `keyword_score`、`vector_score`、`retrieval_score`、`authority_level_score`、`version_status_score`、`authority_score`、`final_score` 和 Ragas case score。
- `keyword_weight + vector_weight` 应等于 `1.0`。
- `retrieval_weight + authority_weight` 应等于 `1.0`。
- `authority_level_weight + version_weight` 应等于 `1.0`。
- `top_k` 必须是正整数。
- `prompt_id` 必须非空。
- `EvaluationRun.config` 必须保存当次实际使用的 `RunPreset` 快照、请求实际选择的 Ragas metrics，以及 resolved evaluator model / embedding 配置。
- `EvaluationCaseResult.trace_id` 默认必须引用一个已持久化 Trace；仅当该 case 因 Trace 创建或持久化失败而记录为 `failed` 时可以为 `null`。

跨对象校验规则：

- `prompt_id` 是否存在于 Prompt 模板注册表，由配置加载流程校验。
- `supersedes` / `superseded_by` 是否双向一致，由 Document Loader 校验。
- `expected_doc_ids` 和 `expected_chunks_content` 是否能在源文档中找到，由 golden dataset 加载或评估准备流程校验。
- 这些跨对象校验不应塞进单个 Pydantic model 的字段校验中。

## 检索与 Trace 子模型

### RetrievalQuery

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `type` | `Literal["original"]` | 是 | v1 只允许 `original`；rewrite 类查询是后续版本能力。 |
| `text` | `str` | 是 | 实际进入检索的查询文本。 |

### RetrievalCandidate

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `chunk_id` | `str` | 是 | 候选 chunk ID。 |
| `doc_id` | `str` | 是 | 文档 ID。 |
| `title` | `str` | 是 | 文档标题。 |
| `section_path` | `str` | 是 | 引用章节路径。 |
| `content` | `str` | 是 | 候选 chunk 完整内容，用于 Trace 展示和可选 Ragas `retrieved_contexts`；不作为 Ragas `contexts` 的来源。 |
| `keyword_score` | `float` | 是 | 取值范围为 `0.0 - 1.0`。 |
| `vector_score` | `float` | 是 | 取值范围为 `0.0 - 1.0`。 |
| `retrieval_score` | `float` | 是 | 取值范围为 `0.0 - 1.0`。 |

### AuthorityRankingItem

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `chunk_id` | `str` | 是 | 候选 chunk ID。 |
| `doc_id` | `str` | 是 | 文档 ID。 |
| `authority_level` | `Literal["official_policy", "process_guide", "api_reference", "faq"]` | 是 | 文档权威级别。 |
| `authority_level_score` | `float` | 是 | 取值范围为 `0.0 - 1.0`。 |
| `version_status_score` | `float` | 是 | 取值范围为 `0.0 - 1.0`。 |
| `authority_score` | `float` | 是 | 取值范围为 `0.0 - 1.0`。 |
| `final_score` | `float` | 是 | 最终排序分，取值范围为 `0.0 - 1.0`。 |

### SelectedChunk

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `chunk_id` | `str` | 是 | 进入 prompt 的 chunk ID。 |
| `doc_id` | `str` | 是 | 文档 ID。 |
| `title` | `str` | 是 | 文档标题。 |
| `section_path` | `str` | 是 | 引用章节路径。 |
| `content` | `str` | 是 | 完整选中内容，用于 prompt 和 Ragas `contexts`。 |
| `final_score` | `float` | 是 | 权威排序后的最终分。 |

### AccessFilterTrace

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `user_role` | `str` | 是 | 本次请求使用的角色。 |
| `access_filter_applied` | `bool` | 是 | 是否执行角色过滤。 |
| `filter_mode` | `Literal["pre_retrieval"]` | 是 | v1 权限过滤必须在关键词和向量检索前生效。 |
| `filtered_out_count` | `int \| null` | 是 | 被过滤候选数量。v1 使用检索前置过滤时不额外查询权限外 chunk，因此通常为 `null`。 |

### ContextBuildingTrace

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `selected_chunks` | `list[SelectedChunk]` | 是 | 最终进入 prompt 的 chunk。 |
| `prompt_context_preview` | `str` | 是 | 给 Trace UI 展示的 prompt context 摘要。 |
| `context_token_count` | `int` | 是 | 上下文 token 数估计或实际值。 |

### GenerationAttempt

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `model` | `str` | 是 | 使用的 LLM model。 |
| `attempt_type` | `Literal["primary", "primary_repair", "fallback", "fallback_repair"]` | 是 | 调用类别。 |
| `status` | `Literal["succeeded", "failed"]` | 是 | 调用结果。 |
| `error` | `ErrorInfo \| null` | 是 | 失败时的脱敏错误摘要。 |

### GenerationTrace

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `llm_model` | `str` | 是 | 主模型名称。 |
| `fallback_used` | `bool` | 是 | 是否使用备用模型。 |
| `fallback_llm_model` | `str \| null` | 是 | 备用模型名称。 |
| `fallback_reason` | `str \| null` | 是 | 触发 fallback 的原因。 |
| `attempts` | `list[GenerationAttempt]` | 是 | 主模型、修复调用和 fallback 调用记录。 |
| `response_type` | `str \| null` | 是 | 成功时的回答类型；失败时可为 `null`。 |
| `answer` | `str \| null` | 是 | 成功时的回答正文；失败时可为 `null`。 |
| `citations` | `list[Citation]` | 是 | 成功时的引用列表。 |
| `related_chunks` | `list[Citation]` | 是 | `partial_evidence` 的相关资料。 |

## 文档与 Chunk

### DocumentMetadata

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `doc_id` | `str` | 是 | 文档唯一 ID。 |
| `title` | `str` | 是 | 文档标题。 |
| `source_path` | `str` | 是 | 相对于 `novatech_enterprise_docs/` 的源文件路径。 |
| `authority_level` | `Literal["official_policy", "process_guide", "api_reference", "faq"]` | 是 | 文档权威级别。 |
| `version` | `str \| null` | 是 | 文档版本；无版本时为 `null`。 |
| `effective_date` | `date \| null` | 是 | 文档生效日期；无明确日期时为 `null`。 |
| `access_roles` | `list[str]` | 是 | 可访问角色，不能为空，且每个值必须属于角色注册表。 |
| `tags` | `list[str]` | 否 | 文档标签，仅用于展示或人工理解，不用于推断替代关系。 |
| `supersedes` | `str \| null` | 是 | 当前文档替代的旧文档 `doc_id`。 |
| `superseded_by` | `str \| null` | 是 | 当前文档被哪个新文档替代。 |

### Chunk

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `chunk_id` | `str` | 是 | chunk 唯一 ID。 |
| `doc_id` | `str` | 是 | 所属文档 ID。 |
| `title` | `str` | 是 | 所属文档标题。 |
| `section_path` | `str` | 是 | 源文档章节路径，用于引用和 Trace。 |
| `content` | `str` | 是 | chunk 完整正文。 |
| `authority_level` | `Literal["official_policy", "process_guide", "api_reference", "faq"]` | 是 | 从 `DocumentMetadata` 继承的文档权威级别。 |
| `version` | `str \| null` | 是 | 从 `DocumentMetadata` 继承的文档版本。 |
| `effective_date` | `date \| null` | 是 | 从 `DocumentMetadata` 继承的生效日期。 |
| `access_roles` | `list[str]` | 是 | 从 `DocumentMetadata` 继承的可访问角色，不能为空。 |
| `supersedes` | `str \| null` | 是 | 从 `DocumentMetadata` 继承的替代关系。 |
| `superseded_by` | `str \| null` | 是 | 从 `DocumentMetadata` 继承的被替代关系。 |

示例：

```json
{
  "chunk_id": "travel_reimbursement_policy_v2__sec_3",
  "doc_id": "travel_reimbursement_policy_v2",
  "title": "星环科技差旅与报销制度",
  "section_path": "3. 住宿、餐补与交通标准",
  "content": "...",
  "authority_level": "official_policy",
  "version": "v2.0",
  "effective_date": "2026-01-01",
  "access_roles": ["employee", "manager", "finance"],
  "supersedes": "travel_reimbursement_policy_v1",
  "superseded_by": null
}
```

## 文档版本关系

v1 使用人工维护的双向版本关系字段：

- `supersedes`：当前文档替代的旧文档 `doc_id`。
- `superseded_by`：当前文档被哪个新文档替代。

示例：

```json
[
  {
    "doc_id": "travel_reimbursement_policy_v1",
    "version": "v1.0",
    "effective_date": "2025-07-01",
    "supersedes": null,
    "superseded_by": "travel_reimbursement_policy_v2"
  },
  {
    "doc_id": "travel_reimbursement_policy_v2",
    "version": "v2.0",
    "effective_date": "2026-01-01",
    "supersedes": "travel_reimbursement_policy_v1",
    "superseded_by": null
  }
]
```

规则：

- 替代关系必须由人工在 `metadata/documents.json` 中显式声明。
- 系统不得仅根据 `title`、`version`、`effective_date` 或 `tags` 自动推断替代关系。
- `version` 和 `effective_date` 只参与版本状态打分，不创建替代关系。
- 如果没有显式替代关系，即使两份文档标题相同且版本号不同，也按普通有效文档处理。
- v1 只支持一对一替代关系。没有替代关系时，字段值为 `null` 或省略。
- Document Loader 必须校验双向一致性：如果 A.`supersedes` = B，则 B.`superseded_by` 必须是 A；如果 B.`superseded_by` = A，则 A.`supersedes` 必须是 B。
- 如果双向关系不一致，加载应失败，不应自动补齐、猜测或静默修复。

切分规则：

- 普通制度文档：优先按 `##` 二级标题切分。
- 过长章节：必要时按 `###` 或自然块继续拆分。
- FAQ 文档：每个 `### Qx` 单独作为一个 chunk。
- API/工具文档：每个工具定义单独作为一个 chunk。
- 保持引用边界清晰，避免过度合并。

## 答案输出

LLM 输出模型：

```python
class Citation(BaseModel):
    doc_id: str
    title: str
    section_path: str
    quote: str


class LLMAnswerOutput(BaseModel):
    response_type: Literal[
        "grounded_answer",
        "partial_evidence",
        "no_evidence",
        "cannot_execute",
    ]
    answer: str
    citations: list[Citation] = []
    related_chunks: list[Citation] = []


class AnswerOutput(LLMAnswerOutput):
    trace_id: str
```

`trace_id` 由服务层在 API 请求校验成功后、Ask 链路开始前生成。`AnswerOutput` 在 Trace 进入 `completed` 后由 `generation` 结果和 `trace_id` 组成。

## Trace

### TraceStageStatuses

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `retrieval` | `Literal["not_started", "running", "completed", "failed"]` | 是 | 检索阶段状态。 |
| `authority_ranking` | `Literal["not_started", "running", "completed", "failed"]` | 是 | 权威排序阶段状态。 |
| `context_building` | `Literal["not_started", "running", "completed", "failed"]` | 是 | 上下文构建阶段状态。 |
| `generation` | `Literal["not_started", "running", "completed", "failed"]` | 是 | 回答生成阶段状态。 |

```json
{
  "trace_id": "...",
  "status": "completed",
  "stage_statuses": {
    "retrieval": "completed",
    "authority_ranking": "completed",
    "context_building": "completed",
    "generation": "completed"
  },
  "failed_stage": null,
  "error": null,
  "question": "...",
  "user_role": "employee",
  "retrieval": {
    "queries": [
      {
        "type": "original",
        "text": "..."
      }
    ],
    "access_filter": {
      "user_role": "employee",
      "access_filter_applied": true,
      "filter_mode": "pre_retrieval",
      "filtered_out_count": null
    },
    "candidates": []
  },
  "authority_ranking": [],
  "context_building": {
    "selected_chunks": [],
    "prompt_context_preview": "...",
    "context_token_count": 0
  },
  "generation": {
    "llm_model": "primary_llm",
    "fallback_used": false,
    "fallback_llm_model": null,
    "fallback_reason": null,
    "attempts": [],
    "response_type": "...",
    "answer": "...",
    "citations": [],
    "related_chunks": []
  },
  "external_observability": null
}
```

Trace 只记录执行过程，不记录评估分数。

`external_observability` 是可选调试引用，用于关联 Phoenix / OpenInference 等外部观测系统。它不是 KnowFlow Trace 的替代来源，也不参与 Ask、Evaluate、Ragas 或前端 display score 计算。

### ExternalObservabilityRef

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `provider` | `Literal["phoenix"]` | 是 | 外部观测提供方。v1 只允许 Phoenix。 |
| `project_name` | `str` | 是 | 外部观测项目名称。 |
| `trace_url` | `str \| null` | 是 | 可选外部 trace 链接。生成失败或未配置时为 `null`。 |
| `export_status` | `Literal["disabled", "exported", "failed"]` | 是 | 外部观测导出状态。 |

失败 Trace 使用同一结构，但 `status` 为 `failed`，并记录 `failed_stage` 和 `error` 摘要。

Trace 生命周期：

- 服务层在 API 请求校验成功后、Ask 链路开始前创建并持久化 `trace_id`，初始 `Trace.status = "running"`。
- 每个 pipeline 阶段开始时将对应 `stage_statuses` 字段标记为 `running`，完成后标记为 `completed`，并追加对应 Trace 片段。
- 阶段失败时记录 `Trace.status = "failed"`、对应阶段 `stage_statuses = "failed"`、`failed_stage` 和脱敏后的 `error`。
- 全部阶段完成且 structured output 校验通过后，记录 `Trace.status = "completed"`。
- 如果请求校验在 `trace_id` 创建前失败，API 返回 `trace_id = null` 的错误响应。
- 如果 Trace 持久化本身失败，API 返回 `persistence_error`；如果失败 Trace 未能持久写入，响应中的 `trace_id` 可以为 `null`。
- 如果外部观测导出失败，只更新 `external_observability.export_status = "failed"` 或记录脱敏日志，不得改变 KnowFlow Trace 的成功/失败语义。

### AskRunResponse

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `trace_id` | `str` | 是 | 已创建并持久化的 Trace ID。 |
| `status` | `Literal["running"]` | 是 | Ask 链路已被接受并开始异步执行。 |

### TraceResponse

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `trace` | `Trace` | 是 | 当前 Trace 状态和已完成阶段数据。 |
| `answer_output` | `AnswerOutput \| null` | 是 | `trace.status = "completed"` 时必须非空；`running` 或 `failed` 时为 `null`。 |

### ErrorInfo

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `type` | `Literal["config_error", "data_error", "validation_error", "dependency_error", "retrieval_error", "persistence_error", "permission_error", "observability_error", "unknown_error"]` | 是 | 错误类型，枚举与 [错误处理](12_error_handling.md) 保持一致。 |
| `message` | `str` | 是 | 可展示的脱敏错误摘要，不包含密钥、token、完整请求体或敏感响应。 |
| `retryable` | `bool` | 是 | 调用方是否可以稍后重试。 |

示例：

```json
{
  "type": "dependency_error",
  "message": "LLM request timed out",
  "retryable": true
}
```

错误类型和处理规则见 [错误处理](12_error_handling.md)。

## 黄金数据集样本

Golden case 用于同时验证检索、回答类型和 Ragas 评估输入。

字段约定：

- `question`：用户问题。
- `user_role`：执行该 case 时使用的角色，用于权限过滤。
- `expected_doc_ids`：期望最终答案主要依据的文档。
- `expected_chunks_content`：期望被检索或选入上下文的关键证据片段，用于验证检索和上下文构建。
- `expected_response_type`：期望的回答类型，必须是 `LLMAnswerOutput.response_type` 中的一种。
- `reference`：参考答案，用于映射到 Ragas 的 `reference` 字段。它应直接回答 `question`，不是测试说明。
- `notes`：测试意图、边界条件或人工说明，不参与 Ragas `reference`。

`reference` 要求：

- 对 `grounded_answer`，必须包含回答问题所需的关键事实、数值、条件和限制。
- 对 `cannot_execute`，应说明为什么不能执行，以及允许的替代动作。
- 对 `partial_evidence`，应说明没有找到精准依据，并概括相关证据能支持到什么程度。
- 对 `no_evidence`，应说明当前知识库无匹配依据。

```json
{
  "id": "travel_001",
  "question": "我去上海出差，住宿标准是多少？",
  "user_role": "employee",
  "expected_doc_ids": ["travel_reimbursement_policy_v2"],
  "expected_chunks_content": [
    {
      "doc_id": "travel_reimbursement_policy_v2",
      "content": "..."
    }
  ],
  "expected_response_type": "grounded_answer",
  "reference": "上海属于一线城市。按照新版差旅报销制度 v2.0，一线城市住宿标准为每晚 650 元，餐补标准为每天 120 元，市内交通实报实销；单日交通费用超过 200 元需说明。",
  "notes": "测试新版差旅制度优先于旧版和 FAQ。"
}
```

## 运行配置与评估模型

### FallbackPolicy

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `enabled` | `bool` | 是 | 是否允许 generation 阶段使用备用模型。 |
| `trigger_on` | `list[Literal["timeout", "rate_limit", "server_error", "structured_output_failure"]]` | 是 | 允许触发模型 fallback 的原因。 |
| `max_fallback_attempts` | `int` | 是 | 备用模型回答尝试次数，必须为非负整数，不统计 structured output 修复调用。 |

### RunPreset

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `chunk_strategy` | `str` | 是 | chunk 策略 ID，例如 `markdown_heading_v1`。 |
| `retriever_type` | `Literal["keyword", "vector", "hybrid"]` | 是 | 检索模式。 |
| `top_k` | `int` | 是 | 候选和上下文选择数量上限，必须为正整数。 |
| `embedding_model` | `str` | 是 | embedding 模型名称，必须非空。 |
| `vector_weight` | `float` | 是 | 向量检索权重，取值范围 `0.0 - 1.0`。 |
| `keyword_weight` | `float` | 是 | 关键词检索权重，取值范围 `0.0 - 1.0`。 |
| `retrieval_weight` | `float` | 是 | 相关性权重，取值范围 `0.0 - 1.0`。 |
| `authority_weight` | `float` | 是 | 权威性权重，取值范围 `0.0 - 1.0`。 |
| `authority_level_weight` | `float` | 是 | 权威级别子权重，取值范围 `0.0 - 1.0`。 |
| `version_weight` | `float` | 是 | 版本状态子权重，取值范围 `0.0 - 1.0`。 |
| `llm_model` | `str` | 是 | 主 LLM 模型名称，必须非空。 |
| `fallback_llm_model` | `str \| null` | 是 | 备用 LLM 模型名称；启用 fallback 时必须非空。 |
| `fallback_policy` | `FallbackPolicy` | 是 | generation 阶段模型 fallback 策略。 |
| `prompt_id` | `str` | 是 | Prompt 模板注册表中的模板 ID，必须非空。 |

`RunPreset` 权重校验规则见本节“核心校验规则”和 [配置管理](08_configuration_management.md)。

### PromptRegistryEntry

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `type` | `Literal["answer"]` | 是 | Prompt 服务的链路环节；v1 至少包含 `answer`。 |
| `version` | `str` | 是 | 模板自身版本。 |
| `file` | `str` | 是 | 相对于 `configs/prompts/` 的 Markdown 模板文件路径。 |

### PromptRegistry

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `prompts` | `dict[str, PromptRegistryEntry]` | 是 | 以 `prompt_id` 为 key 的 Prompt 模板注册表。 |

### RagasConfig

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `metrics` | `list[Literal["faithfulness", "answer_relevancy", "context_precision", "context_recall"]]` | 是 | 默认启用的 Ragas metrics，不能为空。 |
| `evaluator_llm_model` | `str \| null` | 否 | 可选 evaluator LLM；为 `null` 或缺省时继承 `RunPreset.llm_model`。 |
| `evaluator_embedding_model` | `str \| null` | 否 | 可选 evaluator embedding；为 `null` 或缺省时继承 `RunPreset.embedding_model`。 |

指标展示权重不是 `RagasConfig` 字段，属于前端视图状态。

### TokenUsage

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `retrieval_tokens` | `int` | 是 | 检索阶段 token 数；无 token 调用时为 `0`。 |
| `embedding_tokens` | `int` | 是 | embedding 调用 token 数。 |
| `answer_prompt_tokens` | `int` | 是 | 回答生成 prompt token 数。 |
| `answer_completion_tokens` | `int` | 是 | 回答生成 completion token 数。 |
| `evaluation_prompt_tokens` | `int` | 是 | Ragas 评估 prompt token 数。 |
| `evaluation_completion_tokens` | `int` | 是 | Ragas 评估 completion token 数。 |
| `total_tokens` | `int` | 是 | 总 token 数，应等于以上字段之和。 |

### EvaluationRun

`EvaluationRun.config` 是评估运行的可复现配置快照。它保存：

- 当次实际使用的 `RunPreset` 字段。
- 请求实际选择的 `ragas_metrics`。
- resolved `evaluator_llm_model` 和 `evaluator_embedding_model`。如果 `RagasConfig` 未单独配置 evaluator，则保存从 `RunPreset` 继承后的实际模型名。

### EvaluationRunMetrics

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `total_cases` | `int` | 是 | 当前 run 的总 case 数。 |
| `completed_cases` | `int` | 是 | 已完成且成功计算结果的 case 数。 |
| `failed_cases` | `int` | 是 | 执行失败的 case 数。 |
| `ragas` | `dict[str, float] \| null` | 是 | completed 或 partial_failed run 的聚合 Ragas 原始指标；尚未可计算或 run 级 failed 时为 `null`。 |
| `avg_token_usage` | `TokenUsage \| null` | 是 | 成功 case 的平均 token usage；尚未可计算时为 `null`。 |
| `fallback_used_cases` | `int` | 是 | 使用模型 fallback 的 case 数。 |
| `error_type_counts` | `dict[str, int]` | 是 | 失败 case 按 `ErrorInfo.type` 聚合的数量；无失败时为空对象。 |

```json
{
  "run_id": "run_001",
  "name": "hybrid_top5_prompt_v1",
  "created_at": "2026-05-21T10:30:00+08:00",
  "dataset_id": "novatech_v1",
  "config_preset_id": "hybrid_top5_balanced",
  "config": {
    "chunk_strategy": "markdown_heading_v1",
    "retriever_type": "hybrid",
    "top_k": 5,
    "embedding_model": "text-embedding-xxx",
    "llm_model": "primary_llm",
    "fallback_llm_model": "stronger_backup_llm",
    "fallback_policy": {
      "enabled": true,
      "trigger_on": [
        "timeout",
        "rate_limit",
        "server_error",
        "structured_output_failure"
      ],
      "max_fallback_attempts": 1
    },
    "prompt_id": "answer_v1",
    "ragas_metrics": [
      "faithfulness",
      "answer_relevancy",
      "context_precision",
      "context_recall"
    ],
    "evaluator_llm_model": "primary_llm",
    "evaluator_embedding_model": "text-embedding-xxx",
    "vector_weight": 0.5,
    "keyword_weight": 0.5,
    "retrieval_weight": 0.7,
    "authority_weight": 0.3,
    "authority_level_weight": 0.5,
    "version_weight": 0.5
  },
  "metrics": {
    "total_cases": 50,
    "completed_cases": 48,
    "failed_cases": 2,
    "ragas": {
      "faithfulness": 0.88,
      "answer_relevancy": 0.84,
      "context_precision": 0.81,
      "context_recall": 0.86
    },
    "avg_token_usage": {
      "retrieval_tokens": 0,
      "embedding_tokens": 18,
      "answer_prompt_tokens": 1200,
      "answer_completion_tokens": 260,
      "evaluation_prompt_tokens": 1600,
      "evaluation_completion_tokens": 180,
      "total_tokens": 3258
    },
    "fallback_used_cases": 2,
    "error_type_counts": {
      "dependency_error": 2
    }
  },
  "status": "partial_failed",
  "error": null
}
```

`EvaluationRun.status` 可取：

```text
running
completed
partial_failed
failed
```

`EvaluationRun.error` 类型为 `ErrorInfo | null`。当 run 因配置、数据加载、连续外部依赖失败、进程重启遗留 running run 或无法写入 EvaluationCaseResult 等 run 级问题进入 `failed` 时，`error` 必须非空。`running`、`completed` 和 `partial_failed` 通常为 `null`；单 case 失败记录在 `EvaluationCaseResult.error` 和 `EvaluationRun.metrics.error_type_counts` 中。

加权 Ragas 分数、Performance Score 和 Pareto 状态不持久化，由前端根据原始指标和当前权重实时计算。

## EvaluationCaseResult

字段约定：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `run_id` | `str` | 是 | 所属 EvaluationRun ID。 |
| `case_id` | `str` | 是 | Golden case ID。 |
| `trace_id` | `str \| null` | 是 | 正常 completed case 和已写入失败 Trace 的 failed case 必须非空；Trace 创建或持久化失败时为 `null`。 |
| `status` | `Literal["completed", "failed"]` | 是 | 单条 case 执行状态。 |
| `error` | `ErrorInfo \| null` | 是 | 失败时的错误摘要；成功时为 `null`。 |
| `ragas_scores` | `dict[str, float] \| null` | 是 | 成功运行 Ragas 时的原始分数；失败 case 可为 `null`。 |
| `token_usage` | `TokenUsage \| null` | 是 | 单 case token 用量；未执行到可统计阶段时可为 `null`。 |

```json
{
  "run_id": "run_001",
  "case_id": "travel_001",
  "trace_id": "trace_001",
  "status": "completed",
  "error": null,
  "ragas_scores": {
    "faithfulness": 0.9,
    "answer_relevancy": 0.86,
    "context_precision": 0.8,
    "context_recall": 0.88
  },
  "token_usage": {
    "retrieval_tokens": 0,
    "embedding_tokens": 18,
    "answer_prompt_tokens": 1150,
    "answer_completion_tokens": 240,
    "evaluation_prompt_tokens": 1500,
    "evaluation_completion_tokens": 170,
    "total_tokens": 3078
  }
}
```

失败 case 可不包含 Ragas 分数，但必须记录 `status` 和 `error`。如果失败原因为 Trace 创建或持久化失败，`trace_id = null`，`error.type = "persistence_error"`，且不得运行 Ragas。

关系：

```text
1 个 EvaluationRun -> N 个 EvaluationCaseResult -> 每个可追踪 EvaluationCaseResult 对应 1 个 Trace
```

## ObservabilityConfig

`ObservabilityConfig` 用于校验 `configs/observability.yaml`。

字段约定：

- `phoenix.enabled`：是否启用 Phoenix / OpenInference 外部观测导出。
- `phoenix.project_name`：外部观测项目名称。启用时必填。
- `phoenix.endpoint`：Phoenix endpoint。启用时必填。

校验规则：

- `phoenix.enabled = false` 时，不要求连接 Phoenix，也不要求前端展示任何 Phoenix 入口。
- `phoenix.enabled = true` 时，`project_name` 和 `endpoint` 必须非空。
- `ObservabilityConfig` 不包含 token、API key 或私有凭据字段。
- `ObservabilityConfig` 不改变 KnowFlow Trace、EvaluationRun 或 EvaluationCaseResult 的本地持久化要求。

## 开放问题

- v1 数据结构暂无开放问题。持久化后端见 [技术选型](13_technical_stack.md)。

## 变更记录

- 2026-05-22: 增加 `ObservabilityConfig` 和可选 `ExternalObservabilityRef`，明确 Phoenix / OpenInference 只作为外部观测引用，不替代 KnowFlow Trace。
- 2026-05-22: 将 v1 角色集合与角色注册表对齐，新增 `hr`、`it_admin`、`developer`、`agent_runtime` 并移除泛化的 `it`。
- 2026-05-22: 根据技术选型关闭持久化后端开放问题。
- 2026-05-22: 明确权限过滤为检索前置过滤，`AccessFilterTrace.filtered_out_count` 在不查询权限外 chunk 时可为 `null`。
- 2026-05-22: 补齐检索、上下文、生成和 Trace 子模型字段，明确 v1 角色集合与 Trace 生命周期。
- 2026-05-22: 增加 generation 阶段模型 fallback 记录字段和 EvaluationRun fallback 配置快照。
- 2026-05-22: 增加 `ErrorInfo`、Trace 失败字段、EvaluationRun / EvaluationCaseResult 失败状态约定。
- 2026-05-22: 增加后端 Pydantic 数据模型边界和核心校验规则。
- 2026-05-22: EvaluationRun.config 将 `prompt_version` 改为显式 `prompt_id`。
- 2026-05-22: 明确 golden case 字段语义，并将 `reference` 定义为直接回答问题的参考答案。
- 2026-05-22: 增加 `supersedes` / `superseded_by` 双向版本关系字段约定和一致性校验规则。
- 2026-05-22: EvaluationRun.config 增加权威得分小项权重字段。
- 2026-05-22: EvaluationRun.config 增加权威排序权重字段。
- 2026-05-21: 初始化并确认数据结构。
