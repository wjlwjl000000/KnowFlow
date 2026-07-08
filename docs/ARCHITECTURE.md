# KnowFlow v1 Architecture

Status: Accepted
Last Updated: 2026-07-03
Owner: KnowFlow

## 目的

本文定义 KnowFlow v1 的系统架构、模块划分、依赖方向和关键数据流。更细的模块约束见 [specs](specs/00_index.md)。

## 架构原则

- 白盒优先：RAG 调用过程必须可拆解、可追踪、可评估。
- 单一 Runtime RAG：Ask 和 Phoenix Experiment task 必须复用同一套 RAG 行为。
- 配置驱动：运行行为由 `configs/config.yaml` 控制，不引入多个 pipeline registry。
- Phoenix 优先：Trace、Dataset、Experiment、Evaluator result 交给 Phoenix。
- 本地最小化：KnowFlow 本地只保存知识库资产、索引和 Ask request 最小状态。
- 边界清晰：Retriever 不生成答案，Ask API 不直接操作 Retriever，Phoenix Integration 不承载业务逻辑。
- Contract validation：KnowFlow 自有、持久化或跨模块传递的数据使用 Pydantic 校验；第三方内部实体不重复建模。

## 总体数据流

### Indexing Pipeline

```text
Knowledge Base
  -> Loader
  -> LlamaIndex NodeParser / Chunker
  -> Embedding
  -> Dense Vector Index: Chroma
  -> Sparse Lexical Retriever: BM25
```

### Runtime Pipeline

```text
Question
  -> Retriever Strategy
  -> Candidate Nodes
  -> Top-N Context Selection
  -> Context Builder
  -> LLM structured output
  -> Backend Answer / Citations Assembly
  -> Phoenix Trace
```

### Evaluation Pipeline

```text
knowledge_base/ragas_dataset.csv
  -> Phoenix Dataset
  -> Phoenix run_experiment
  -> Runtime RAG task
  -> Ragas evaluators
  -> Phoenix Experiment result
```

## 模块划分

v1 按 9 个业务模块和 2 个横切规范组织：

1. Config
2. Knowledge Base
3. Indexing
4. Retrieval
5. Runtime RAG
6. Ask API
7. Phoenix Integration
8. Evaluation
9. Frontend
10. Storage and Errors
11. Data Contracts

`Storage and Errors` 与 `Data Contracts` 不是独立业务模块，分别定义本地存储/错误约束，以及跨模块数据模型/校验边界。

## 依赖方向

允许的主要依赖：

```text
Frontend -> Ask API -> Runtime RAG -> Retrieval -> Index Storage
                |           |
                |           v
                |      Agentic RAG -----> Retrieval
                |           |
                v           v
           Phoenix Integration

Evaluation -> Runtime RAG
Evaluation -> Phoenix Integration

Indexing -> Knowledge Base
Indexing -> Index Storage

Runtime RAG -> Config
Indexing -> Config
Evaluation -> Config
Ask API -> Config
Agentic RAG -> Config
```

禁止的反向依赖：

```text
Retrieval -> Runtime RAG
Indexing -> Ask API
Knowledge Base -> Indexing
Phoenix Integration -> Runtime RAG
Frontend -> Phoenix SDK
Evaluation -> Ask API
```

## 模块职责

### Config

读取和校验 `configs/config.yaml`、prompt registry 和 prompt 模板，输出 `RuntimeConfig`。

Config 不执行索引、检索、LLM 调用或 Phoenix 调用。

### Knowledge Base

管理 `knowledge_base/`、`documents.json` 和源文档资产。

Knowledge Base 输出文档元数据和文档路径，不输出 LlamaIndex nodes。

### Indexing

把文档资产构建为 Chroma dense vector index 和 BM25 sparse lexical retriever。

Indexing 以 document 为更新单元，通过 `doc_id` 替换对应 chunks/nodes。

### Retrieval

基于配置执行 `vector`、`bm25`、`hybrid_rrf`、`hybrid_weighted` 策略，返回 candidate nodes。

Hybrid strategy 使用 LlamaIndex `QueryFusionRetriever`：`hybrid_rrf` 采用 reciprocal rank fusion，`hybrid_weighted` 采用 relative score fusion 和配置权重；不自建 merge 算法。

Retrieval 不判断 response type，不构造 prompt，不调用 LLM，不生成 citations。

### Runtime RAG

Runtime RAG 是唯一 RAG 行为入口，负责编排检索、Top-N context selection、prompt 构造、LLM structured output、业务校验、answer/citation 组装和 token/latency 汇总。

### Ask API

Ask API 是 HTTP 适配层，提供：

- `POST /api/ask`
- `GET /api/ask/{request_id}/events`

它负责 request 状态、SSE、SQLite 最小状态，支持双模式分发：

- `runtime_rag`：委托给 RuntimeRAGService
- `agentic_rag`：委托给 AgenticRAGService

Ask API 不直接实现 RAG 细节。

### Phoenix Integration

Phoenix Integration 是薄封装，负责：

- 初始化 Phoenix。
- 接入 OpenInference instrumentation。
- 构造 Phoenix trace URL。
- 导入 Phoenix dataset。
- 调用 Phoenix `run_experiment`。

它不定义本地 Trace schema，也不承载 RAG 业务逻辑。

### Evaluation

Evaluation 负责 Ragas CSV 生成、Phoenix dataset 导入、Ragas evaluator 定义和 Phoenix experiment task 适配。

Evaluation 不自建 UI，不保存 evaluation result。

### Frontend

Frontend v1 只实现 Ask 页面 MVP 和 Phoenix 外链入口。

它不嵌入 Phoenix，不实现 Trace viewer，不实现 Evaluation dashboard。

## 模块技术栈

| 部分 | 技术选型 | 说明 |
|---|---|---|
| Backend API | FastAPI | Ask API、SSE 和后续管理入口。 |
| Frontend | Vue 3 + TypeScript | Ask 页面 MVP。 |
| Config | YAML + Pydantic | `RuntimeConfig` 读取与校验。 |
| Document Registry | JSON | `knowledge_base/documents.json`，以 source path 为 key。 |
| Document Loading | LlamaIndex Reader | v1 先支持 Markdown。 |
| Chunking | LlamaIndex NodeParser | 例如 `SentenceSplitter`。 |
| Dense Retrieval | Chroma + LlamaIndex `VectorStoreIndex` | 向量检索和 metadata filter。 |
| Sparse Retrieval | LlamaIndex `BM25Retriever` + minimal loader adapter | BM25 基于全部 nodes 持久化；adapter 在运行时加载已有 BM25 并注入 metadata filter。 |
| Hybrid Retrieval | LlamaIndex `QueryFusionRetriever` | `reciprocal_rerank` 实现 RRF；`relative_score` + weights 实现 weighted fusion。 |
| LLM Wrapper | LangChain ChatModel | 统一 LLM 调用。 |
| Structured Output | Pydantic | 约束 answer decision 输出。 |
| Data Contracts | Pydantic | 校验配置、文档 metadata、模块交接对象、API/SSE、CSV 与错误 payload。 |
| Trace / Experiment | Phoenix + OpenInference | Trace、Dataset、Experiment、Evaluator result。 |
| Evaluation | Ragas | `faithfulness`、`answer_relevancy`、`context_precision`、`context_recall`。 |
| Local State | SQLite | Ask request 最小状态。 |

## 技术边界

- LlamaIndex：reader、parser、retriever、index 能力。
- Chroma：向量存储。
- BM25：独立 sparse lexical retrieval，不是 Chroma 的一部分。
- BM25 Filter Adapter：仅组合持久化 BM25 与运行时 metadata filter，不实现稀疏检索算法或索引重建。
- Hybrid Retrieval：使用 LlamaIndex `QueryFusionRetriever`，不在 KnowFlow 中重复实现融合排序算法。
- LangChain：LLM wrapper 和 structured output。
- Phoenix / OpenInference：Trace、Dataset、Experiment、Evaluator result。
- Ragas：测试集生成和指标计算。
- FastAPI：后端 API 和 SSE。
- Vue 3 + TypeScript：前端 Ask 页面。
- SQLite：Ask request 最小状态。
- Pydantic Contracts：只建模 KnowFlow 自有或交接数据，不镜像 Phoenix、LlamaIndex、Chroma 或 Ragas 内部实体。

## 本地目录

```text
configs/
  config.yaml
  prompts/
    prompts.yaml
    answer_v1.md

knowledge_base/
  documents/
  documents.json
  ragas_dataset.csv

storage/
  chroma/
  bm25/
  knowflow.sqlite3
```

## 实现顺序

1. 配置与知识库骨架。
2. 索引闭环。
3. Ask 后端闭环。
4. Phoenix Trace 闭环。
5. Ask 前端 MVP。
6. Ragas Dataset 闭环。
7. Phoenix Experiment 闭环。

---

## Agentic RAG Pipeline (新增)

### 流水线

```
Ask API → AgenticRAGService
              ├── create_agent (LangChain 1.0)
              ├── @dynamic_prompt middleware
              │     └── Knowledge Memory injection (知识记忆)
              ├── @after_model invalid tool-call guard
              │     └── invalid_tool_calls → error ToolMessage → model retry
              ├── upsert_answer_slots tool
              ├── search_knowledge_base tool
              │     └── RetrievalService.retrieve_async()
              ├── write_slot_answers tool
              ├── read_slot_memory tool
              └── KnowledgeMemoryService
                    └── Chroma collection: knowflow_knowledge_memory
```

### 与现有模块的关系

- `RetrievalService` — 复用现有实现，仅通过 `search_knowledge_base` 工具并发调用
- `RuntimeRAGService` — 保持不变，继续服务 Evaluation pipeline
- `Evaluation pipeline` — 不受影响
- `Ask API` — 后续集成适配（规划阶段确定）

### 关键设计决策

- **Agent 框架**: LangChain 1.0 `create_agent`，基于 LangGraph，提供原生 agentic loop
- **状态管理**: `KnowFlowAgentState`（TypedDict），通过工具直接操作 `runtime.state`
- **中间件**: `@dynamic_prompt` 注入 Knowledge Memory；`@after_model` 监测 `invalid_tool_calls` 并要求模型重新生成合法工具参数
- **Slot 工作流**: 先规划 answer slots，再按 slot 检索、写入 slot memory，final 前读取 final slot memory
- **Marker 系统**: chunk 通过 `cN` marker 引用，Agent 无法直接接触真实 chunk_id
- **去重**: 批量 few-shot LLM 语义去重，单次调用判断所有新子问题
- **消息清理**: `write_slot_answers` 成功后替换 raw search ToolMessage，释放上下文空间
- **知识记忆**: 可选 Phase 2，独立 Chroma collection，向量相似度查询，级联删除

### 详细设计

参见 [Agentic RAG 槽位驱动修复设计](superpowers/specs/2026-07-07-agentic-rag-slot-repair-design.md)。
