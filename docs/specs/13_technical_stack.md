# 技术选型

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 KnowFlow v1 的技术栈选择、使用边界和不采用方案。

本文档只定义技术决策和实现约束，不作为代码级实现手册。具体目录结构、类名、函数签名、测试用例和迁移步骤应在后续 implementation plan 中展开。

## 当前决策

v1 采用折中技术路线：本地开发和演示足够轻量，同时保留清晰模块边界，便于后续替换存储、索引、模型和观测实现。

## 后端基础

| 类别 | 选择 |
|---|---|
| Python | Python 3.11 |
| Web API | FastAPI |
| 数据校验 | Pydantic v2 |
| 持久化 ORM | SQLModel |
| 本地数据库 | SQLite |
| 后台评估运行器 | FastAPI 进程内后台任务或 asyncio task |

约束：

- API 输入输出、跨模块数据和持久化对象必须使用 Pydantic / SQLModel 校验。
- v1 不引入 Celery、Redis、分布式任务队列或微服务拆分。
- 进程内后台评估运行器不自动恢复失败 run，不自动补跑失败 case。

## 配置

配置使用 YAML 文件和薄 `ConfigLoader`。

配置文件：

```text
configs/
  run_presets.yaml
  ragas.yaml
  observability.yaml
  prompts/
    prompts.yaml
    answer_v1.md
```

`ConfigLoader` 职责：

- 读取 YAML 和 prompt 文件。
- 转换为 Pydantic model。
- 执行跨文件校验，例如 `prompt_id` 是否存在、prompt 文件是否存在、观测配置是否完整。
- 校验文档 metadata、golden case 和 API 使用的角色值是否属于角色注册表。
- 返回强类型配置对象。

`ConfigLoader` 不负责：

- 执行 Ask 链路。
- 创建 EvaluationRun。
- 修改配置文件。
- 自动补齐缺失配置。
- 根据命名约定猜测 prompt 文件路径。

## 存储与持久化

| 数据 | 技术选择 | 说明 |
|---|---|---|
| Trace | SQLite + SQLModel + JSON 字段 | KnowFlow Trace 是过程透明化 source of truth。 |
| EvaluationRun | SQLite + SQLModel | 保存 run 状态、配置快照、聚合指标。 |
| EvaluationCaseResult | SQLite + SQLModel | 保存 case 分数、token usage、trace_id 和失败摘要。 |
| 静态源数据 | 文件系统 | `novatech_enterprise_docs/` 是源数据。 |
| 配置数据 | YAML 文件 | v1 只读，不进入数据库。 |
| 派生索引 | Chroma 本地持久化目录 + BM25 索引数据 | 可由源文档重建。 |

v1 不使用 PostgreSQL、MongoDB 或纯 JSON 文件作为业务持久化主存储。

## RAG 与检索

| 能力 | 选择 |
|---|---|
| RAG 框架 | LlamaIndex |
| 向量库 | Chroma PersistentClient |
| 向量检索 | LlamaIndex `VectorStoreIndex` + `ChromaVectorStore` |
| 关键词检索 | LlamaIndex `BM25Retriever` |
| Hybrid fusion | LlamaIndex `QueryFusionRetriever` |
| Fusion mode | `relative_score` |
| Query 数量 | `num_queries = 1` |

检索约束：

- v1 只允许 `original` query，不启用 query rewrite、multi-query 或 LLM query generation。
- `retriever_weights` 来自 `RunPreset.keyword_weight` 和 `RunPreset.vector_weight`。
- `QueryFusionRetriever` 只用于检索阶段的 relative score fusion，不参与 Authority Ranker、Context Builder 或 Answer 生成。
- fusion 后必须保留可追踪的 `keyword_score`、`vector_score` 和 `retrieval_score`，并转换为 KnowFlow `RetrievalCandidate`。
- 不使用 LlamaIndex QueryEngine 直接生成最终答案。
- 不使用 LlamaIndex Agent、LangChain Agent 或 RetrievalQA 作为 KnowFlow 主链路。
- LlamaIndex 检索输出必须转换为 KnowFlow `RetrievalCandidate` 并写入 Trace。

## 权限过滤

权限过滤必须是检索前置过滤。

规则：

- Chroma 向量检索必须使用 metadata filter，不得先取回权限外 chunk 再过滤。
- BM25 检索必须使用同一角色过滤约束，可使用按角色过滤后的 node 集合或 per-role BM25 检索器。
- 不支持检索前置权限过滤的索引实现不得作为 v1 检索实现。
- 不可访问 chunk 不得占用 top_k 候选位。
- 不可访问 chunk 不得出现在 `retrieval.candidates`、`authority_ranking`、`selected_chunks` 或 Trace UI 中。

Chroma metadata 建议同时保存：

- 原始 `access_roles`。
- 按角色注册表展开的布尔字段，例如 `access_employee`、`access_manager`、`access_hr`、`access_finance`、`access_it_admin`、`access_security`、`access_developer`、`access_agent_runtime`、`access_admin`。

## 权威排序

权威排序由 KnowFlow 自有 `AuthorityRanker` 负责。

LlamaIndex 只作为 metadata 承载和检索框架，不内置 KnowFlow 的企业知识治理语义。

`AuthorityRanker` 负责：

- `authority_level_score`
- `version_status_score`
- `authority_score`
- `final_score`
- `AuthorityRankingItem`

v1 不把权威排序实现为 LlamaIndex 黑盒 reranker。后续如要接入 LlamaIndex custom node postprocessor，必须保持 KnowFlow Trace 和 Pydantic model 是 source of truth。

## LLM

| 能力 | 选择 |
|---|---|
| LLM 调用封装 | LangChain chat model wrapper |
| 模型接口 | OpenAI-compatible chat completion API |
| 消息格式 | `SystemMessage` + `HumanMessage` -> `AIMessage` |
| Structured output | LangChain structured output 或 provider JSON schema 能力 |
| token / model metadata | `AIMessage.usage_metadata`、`AIMessage.response_metadata`、`AIMessage.additional_kwargs` |

LangChain 负责：

- 定义和调用 chat model。
- 统一 OpenAI-compatible LLM 接口。
- 返回 message 和 metadata。

LangChain 不负责：

- RAG 检索。
- Hybrid fusion。
- 权限过滤。
- 权威排序。
- ContextBuilder。
- Trace source of truth。
- EvaluationRun 生命周期。
- Agent / Chain 编排。

KnowFlow 负责：

- Prompt 组装。
- Pydantic schema 校验。
- schema repair。
- fallback 决策。
- `GenerationAttempt` Trace。
- `TokenUsage` 映射。
- `AnswerOutput` 生成。

模型密钥必须来自环境变量，不得写入 YAML、代码或文档示例。

## Evaluation

| 能力 | 选择 |
|---|---|
| 评估框架 | Ragas |
| 默认指标 | `faithfulness`、`answer_relevancy`、`context_precision`、`context_recall` |
| evaluator LLM | 默认继承 `RunPreset.llm_model`，可在 `ragas.yaml` 单独配置 |
| evaluator embedding | 默认继承 `RunPreset.embedding_model`，可在 `ragas.yaml` 单独配置 |

Ragas 输入映射：

```text
question  -> GoldenCase.question
answer    -> AnswerOutput.answer
contexts  -> Trace.context_building.selected_chunks[].content
reference -> GoldenCase.reference
retrieved_contexts -> Trace.retrieval.candidates[].content
```

约束：

- Ragas 不替代 KnowFlow EvaluationRun。
- Ragas 不替代 Case Detail。
- Ragas 不直接读取 Chroma。
- `retrieved_contexts` 只在已安装 Ragas 版本和所选 metric 支持时传入；不支持时不传，但不得改变 `contexts` 的标准来源。
- EvaluationRun.config 必须保存当次实际使用的 `RunPreset` 字段、请求实际选择的 Ragas metrics，以及 resolved evaluator model 和 embedding 配置快照。
- 数据层只保存 Ragas 原始指标和 token usage。
- display score 和 Pareto frontier 由前端现场计算，不持久化。

## Observability

| 能力 | 选择 |
|---|---|
| 观测后端 | Arize Phoenix |
| instrumentation | OpenInference / OpenTelemetry |
| 被观测库 | LlamaIndex + LangChain |
| 默认状态 | disabled |
| 配置文件 | `configs/observability.yaml` |

约束：

- Phoenix 是开发者外部观测工具，不嵌入 KnowFlow 前端。
- KnowFlow Trace 是 source of truth，Phoenix trace 只是外部调试引用。
- Phoenix / OpenInference 导出失败只产生 `observability_error` 摘要或 `external_observability.export_status = "failed"`，不得影响 Ask 或 Evaluate 主链路。
- v1 不同步 Phoenix datasets、experiments 或 prompts。

## 前端

| 类别 | 选择 |
|---|---|
| 框架 | Vue 3 |
| 语言 | TypeScript |
| 构建工具 | Vite |
| UI 组件库 | Naive UI |
| 状态管理 | Pinia |
| 数据请求与轮询 | TanStack Query for Vue |
| 图表 | ECharts |
| 表格 | Naive UI DataTable |

约束：

- Naive UI 必须通过 theme override 贴合 `06_frontend_pages.md` 的 Minimal / Swiss dashboard 风格。
- ECharts 只负责 Pareto scatter / frontier 可视化，必须提供表格替代数据。
- TanStack Query 用于 EvaluationRun 轮询和缓存；run 进入 `completed`、`partial_failed` 或 `failed` 后停止轮询。
- Ask mutation 不做静默自动重试。
- API error 不得被自动重试或缓存状态掩盖。
- Pinia 可保存当前 dataset、run、case、Optimization 权重和 UI 状态，但不持久化 display score 或 Pareto frontier。

## 测试与质量

后端：

- pytest
- ruff
- mypy

前端：

- Vitest
- Vue Test Utils
- Playwright
- ESLint
- Prettier

验证要求：

- 后端核心数据模型、ConfigLoader、检索前置权限过滤、AuthorityRanker、Trace 构建和 EvaluationRun 生命周期需要测试覆盖。
- 前端 Ask、Trace Inspector、Run Detail、Case Detail、Optimization、轮询状态和响应式断点需要组件测试或 Playwright 验证。

## 依赖管理

后端：

- 继续使用 Anaconda 环境 `langchain`。
- 使用 `requirements.txt` 记录 Python 依赖。

前端：

- 使用 pnpm。
- 使用 lockfile 固定依赖版本。

## 不采用方案

v1 不采用：

- Celery / Redis / 分布式任务队列。
- PostgreSQL 作为默认本地持久化。
- FAISS 作为 v1 默认向量索引。
- Chroma 外的生产向量数据库。
- LangChain Agent、LangChain Chain 或 RetrievalQA 作为主链路。
- LlamaIndex QueryEngine 直接生成最终答案。
- Phoenix UI 嵌入。
- AG Grid 等重型表格方案。
- 自研 BM25 或自研复杂 hybrid fusion 算法。
- 多 provider SDK 插件系统。

## Spec 与实现细节边界

每个 spec 文档应写清：

- 系统行为。
- 数据契约。
- 模块职责。
- 关键技术选择。
- 不能违反的边界和错误处理规则。

每个 spec 文档不应写入：

- 具体代码目录树。
- 类和函数的完整实现。
- 与当前行为无关的抽象接口。
- 为未来替换预埋的多实现插件结构。
- 逐步施工命令。

具体实现细节应进入后续 implementation plan，并根据当时的代码结构给出文件路径、测试步骤和验证命令。

## 开放问题

- 具体模型名称、embedding 模型名称和 Ragas 版本将在实现 spike 中验证后锁定。

## 变更记录

- 2026-05-22: 初始化并确认 v1 技术选型。
