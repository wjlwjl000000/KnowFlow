# 12 Data Contracts

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 职责

Data Contracts 是 KnowFlow v1 的横切规范，定义系统自有数据在读取、写入与跨模块传递时的 Pydantic 校验边界。

原则：

- KnowFlow 拥有、持久化或跨模块传递的数据必须以 Pydantic model 校验。
- 数据在进入系统边界时校验，在输出给其他模块或外部适配层前再次以对应 contract 表达。
- Pydantic 负责字段结构、类型、枚举、格式和 KnowFlow 输出一致性校验。
- LLM 字段填写业务规则仍由 prompt 告知模型，并由 Runtime validation 校验；`Field.description` 不替代业务规则。

## 不重复建模的第三方实体

以下实体由依赖库拥有，v1 不建立镜像 schema：

```text
LlamaIndex TextNode / NodeWithScore 内部对象
Chroma 原生存储对象
bm25s.BM25 内部索引对象
Phoenix Trace / Span / Dataset / Experiment 内置实体
Ragas 内部 metric / testset 对象
```

当第三方实体进入 KnowFlow 模块交接边界时，仅提取系统依赖的字段并转换为本规范中的 contract。例如 Retrieval 将 LlamaIndex 返回节点转换为 `CandidateNode` 后再交给 Runtime RAG。

## 模型归属

```text
src/knowflow/
  config.py                         RuntimeConfig
  contracts/
    retrieval.py                    NodeMetadata, CandidateNode
    runtime.py                      Citation, RuntimeResult
    errors.py                       ErrorPayload
  knowledge_base/
    models.py                       DocumentMetadata, RegisteredDocument
  runtime/
    models.py                       LLMAnswerDecision
  ask/
    models.py                       AskRequest, AskAccepted, SSE events, AskRequestRecord
  evaluation/
    models.py                       RagasDatasetRow, ExperimentTaskOutput
```

共享 contract 只放置被多个模块消费的 KnowFlow 数据。模块内部模型保留在所属模块目录。

## 配置与文档资产

### `RuntimeConfig`

校验时机：加载 `configs/config.yaml` 时。

关键规则：

- `retriever.strategy` 只能是 `vector`、`bm25`、`hybrid_rrf`、`hybrid_weighted`。
- `retriever.top_k > 0`，`context.top_n > 0`。
- `1 <= response.partial_evidence_top_n <= context.top_n`。
- 仅当策略为 `hybrid_weighted` 时读取并校验 `dense_weight` 与 `sparse_weight`：两者均须满足 `0 <= weight <= 1`，且两者之和必须等于 `1.0`（允许浮点表示产生的极小误差）。
- `hybrid_rrf` 可携带权重字段，但运行时不读取这些字段。
- 配置结构不接受 API key、token 或 secret 字段。

### `DocumentMetadata` 与 `RegisteredDocument`

校验时机：读取或写入 `knowledge_base/documents.json`，以及将 registry key 合并为文档对象时。

```python
class DocumentMetadata(BaseModel):
    doc_id: str
    title: str
    status: Literal["active", "inactive"]
    doc_type: Literal["policy", "process", "faq", "api_reference", "other"]
    version: str
    updated_at: date


class RegisteredDocument(DocumentMetadata):
    source_path: str
```

关键规则：

- `doc_id` 符合 8 位十六进制格式，并由 registry service 检查全局唯一性。
- `source_path` 来自 registry key，并由 registry service 检查唯一性和文件存在性。
- `title`、`version` 与 `source_path` 不为空。

## Retrieval Contracts

### `NodeMetadata`

校验时机：Indexing 向 LlamaIndex node 写入 metadata 前，以及 Retrieval 从第三方 node 提取候选数据时。

```python
class NodeMetadata(BaseModel):
    doc_id: str
    title: str
    source_path: str
    status: Literal["active", "inactive"]
    doc_type: Literal["policy", "process", "faq", "api_reference", "other"]
    version: str
    updated_at: date
```

### `CandidateNode`

校验时机：Retrieval 输出给 Runtime RAG 前。

```python
class CandidateNode(BaseModel):
    content: str
    metadata: NodeMetadata
    score: float | None
```

关键规则：

- `content` 不为空。
- `score` 可为空；若存在，必须为有限数值。
- 默认检索结果中 `metadata.status` 必须为 `active`；该规则由 Retrieval service 在构造结果列表时校验。

## Runtime Contracts

### `LLMAnswerDecision`

校验时机：LangChain structured output 返回 Runtime RAG 时。

该模型沿用 [06 Runtime RAG](06_runtime_rag.md) 中定义：

```python
class LLMAnswerDecision(BaseModel):
    response_type: Literal["grounded_answer", "partial_evidence"]
    answer: str = ""
    used_context_indices: list[int] = Field(default_factory=list)
```

Pydantic 校验字段结构和 response type 枚举。Runtime validation 另外校验：

- `grounded_answer`：`answer` 非空，`used_context_indices` 非空且不越界。
- `partial_evidence`：`answer == ""` 且 `used_context_indices == []`。

### `Citation`

校验时机：后端根据 selected context 生成 citation 时。

```python
class Citation(BaseModel):
    doc_id: str
    title: str
    version: str
    quote: str
```

关键规则：所有字段不为空，`quote` 必须来自对应 selected context content。

### `RuntimeResult`

校验时机：Runtime RAG 返回 Ask API 或 Phoenix experiment task 前。

```python
class RuntimeResult(BaseModel):
    response_type: Literal["grounded_answer", "partial_evidence", "no_evidence"]
    answer: str
    citations: list[Citation]
    selected_context: list[CandidateNode]
    total_tokens: int
    latency_ms: int
```

通过 Pydantic `model_validator` 校验输出一致性：

- `no_evidence`：`selected_context == []` 且 `citations == []`。
- `partial_evidence`：`answer` 包含固定前缀；`citations` 非空、按顺序对应 `selected_context` 的一个前缀，且每条 citation `quote` 出现在 `answer` 中。`display_context` 的前 N 条数量选择由 Runtime service 根据配置执行。
- `grounded_answer`：`answer` 非空、`citations` 非空，且每条 citation 能对应到 `selected_context` 中的来源节点。
- `total_tokens >= 0`，`latency_ms >= 0`。

## Ask API Contracts

校验时机：HTTP 请求进入 API、响应或 SSE event 发出前、SQLite record 读写时。

```text
AskRequest
  question

AskAccepted
  request_id
  request_status = running

AskStatusEvent
  request_id
  request_status = running
  stage

AskTraceEvent
  request_id
  phoenix_trace_id
  phoenix_trace_url

AskResultEvent
  request_id
  request_status = completed
  RuntimeResult fields

AskErrorEvent
  request_id
  request_status = failed
  stage
  error_type
  message
  retryable

AskRequestRecord
  request_id
  request_status
  stage
  trace_ref_json
  answer_json
  error_json
  created_at
  updated_at
```

关键规则：

- `AskRequest.question` 不为空。
- `request_status` 只能为 `running`、`completed`、`failed`。
- `stage` 只能为 `queued`、`retrieving`、`selecting_context`、`building_prompt`、`generating`。
- `AskStatusEvent` 必须为 `request_status = running` 且包含 `stage`。
- `AskResultEvent` 必须为 `request_status = completed`。
- `AskErrorEvent` 必须为 `request_status = failed`，并保留失败阶段。

## Evaluation Contracts

### `RagasDatasetRow`

校验时机：从 CSV 读取数据并导入 Phoenix dataset 前。

固定字段：

```text
user_input
reference_contexts
reference
persona_name
query_style
query_length
synthesizer_name
test_category
source
```

关键规则：

- `user_input`、`reference` 不为空。
- `reference_contexts` 可解析为上下文列表。
- 导入去重键为 `user_input`。

### `ExperimentTaskOutput`

校验时机：Runtime RAG 结果转换为 Phoenix `run_experiment` task output 前。

```python
class ExperimentTaskOutput(BaseModel):
    answer: str
    response_type: Literal["grounded_answer", "partial_evidence", "no_evidence"]
    citations: list[Citation]
    selected_context: list[CandidateNode]
```

该模型来源于已校验的 `RuntimeResult`，不重复定义 Phoenix result schema。

## 错误契约

### `ErrorPayload`

校验时机：错误信息输出给 Ask API 或前端之前。

```python
class ErrorPayload(BaseModel):
    error_type: Literal[
        "config_error",
        "index_not_ready",
        "retrieval_error",
        "context_too_long",
        "llm_error",
        "llm_output_invalid",
        "phoenix_error",
        "dataset_error",
        "ragas_error",
        "unknown_error",
    ]
    message: str
    retryable: bool
```

`AskErrorEvent` 组合 `ErrorPayload` 与请求状态字段；`message` 必须是适合返回前端的脱敏内容。

## 边界

- Pydantic models 不取代业务模块职责；它们只固定数据契约和验证时机。
- 不将 Phoenix trace/span 数据复制为本地 schema。
- 不为了模型统一而包装第三方库全部内部对象。
