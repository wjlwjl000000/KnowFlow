# KnowFlow v1 Module Contracts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按 accepted specs 00-13 实现 KnowFlow v1 的 Ask、Trace、Evaluation 和 Optimization 闭环。

**Architecture:** 后端以 FastAPI 服务层编排强类型模块链路，跨模块只传 `docs/specs/04_data_structures.md` 定义的 Pydantic / SQLModel model，不传裸 `dict`。源数据和配置先经 loader 校验成 model，检索、权威排序、上下文、生成、Trace、Evaluation 都围绕同一批 model 和 ErrorInfo 错误契约实现。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLModel、SQLite、LlamaIndex、Chroma PersistentClient、BM25Retriever、QueryFusionRetriever、LangChain chat wrapper、Ragas、Vue 3、TypeScript、Vite、Naive UI、Pinia、TanStack Query for Vue、ECharts、pytest、ruff、mypy、Vitest、Vue Test Utils、Playwright、ESLint、Prettier。

---

## 关键假设

- 仓库当前处于实现前设计阶段，尚无 `backend/`、`frontend/`、`configs/`、`data/` 代码目录。
- 本计划只规划实现，不修改现有业务代码；后续实施时再创建目录和代码。
- v1 只实现 accepted specs 中的能力，不做 `docs/specs/09_out_of_scope.md` 排除项。
- 不引入 backward compatibility，因为当前没有历史运行数据、历史 API 或旧 schema 需要兼容。
- 模型密钥只从环境变量读取，不写入 YAML、代码、测试 fixture 或文档示例。
- 所有项目命令必须先执行 `conda activate langchain`。

## 非目标

- 不做登录、账号系统、真实 ACL、多租户、文档上传、在线文档编辑、在线 YAML 编辑。
- 不做真实报销、请假、IT 工单或内部工具执行。
- 不做 Trace replay、generation-only replay、失败 run 自动恢复、失败 case 自动补跑。
- 不做 Phoenix UI 嵌入、Phoenix 代理页、Phoenix datasets / experiments / prompts 同步。
- 不做 LangChain Agent、LlamaIndex QueryEngine 直接生成答案、复杂 cross-encoder reranker、多轮 query rewrite。
- 不持久化 display score、Pareto frontier、Pareto optimal 状态或前端 Optimization 权重。

## 目标目录结构

```text
KnowFlow/
  backend/
    app/
      main.py
      api/
        ask.py
        traces.py
        evaluation_runs.py
        datasets.py
        configs.py
        errors.py
      core/
        contracts.py
        roles.py
        errors.py
        config_loader.py
        source_data.py
      retrieval/
        chunker.py
        indexer.py
        bm25.py
        chroma.py
        fusion.py
        retriever.py
      ranking/
        authority_ranker.py
      context/
        context_builder.py
      generation/
        llm_client.py
        prompt_registry.py
        answer_generator.py
      persistence/
        database.py
        trace_store.py
        evaluation_store.py
      evaluation/
        dataset_loader.py
        ragas_adapter.py
        runner.py
      services/
        ask_service.py
        evaluation_service.py
      observability/
        phoenix.py
    tests/
      unit/
      integration/
  frontend/
    src/
      api/
      components/
      features/
        ask/
        trace/
        evaluation/
        optimization/
      stores/
      types/
      router/
    tests/
      unit/
      e2e/
  configs/
    run_presets.yaml
    ragas.yaml
    observability.yaml
    prompts/
      prompts.yaml
      answer_v1.md
  data/
    sqlite/
    indexes/
      chroma/
      bm25/
```

## 模块间数据流

```text
API Request
  -> ConfigLoader resolves RunPreset / RagasConfig / PromptRegistry / roles
  -> source loaders validate DocumentMetadata / GoldenCase
  -> AskService creates Trace(status=running)
  -> Retriever receives RetrievalQuery + RunPreset + user_role
  -> Retriever returns RetrievalCandidate[] + AccessFilterTrace
  -> AuthorityRanker returns AuthorityRankingItem[]
  -> ContextBuilder returns SelectedChunk[] + ContextBuildingTrace
  -> AnswerGenerator returns GenerationTrace + LLMAnswerOutput
  -> TraceStore persists Trace and exposes TraceResponse / AnswerOutput

EvaluationService
  -> creates EvaluationRun(config snapshot)
  -> for each GoldenCase runs AskService pipeline
  -> RagasAdapter maps Trace + GoldenCase to Ragas input
  -> EvaluationStore persists EvaluationCaseResult
  -> EvaluationRun metrics aggregate raw Ragas scores and TokenUsage only

Frontend
  -> calls API typed clients
  -> renders Trace / EvaluationRun / EvaluationCaseResult models
  -> computes Optimization display score and Pareto frontier locally
```

跨模块禁止传裸 `dict`。唯一例外是从 YAML、JSON、Markdown、LLM SDK、Ragas SDK 或数据库 JSON 字段刚读出的原始输入；这些原始输入必须在进入业务链路前转换并校验为对应 model。

## 模块契约

### 1. 契约层

**Owns**

- `backend/app/core/contracts.py` 中所有 Pydantic / SQLModel model。
- `ErrorInfo` 与错误类型枚举。
- 状态枚举：Trace stage status、Trace status、EvaluationRun status、EvaluationCaseResult status、GenerationAttempt status、response_type、retriever_type、authority_level。
- 角色注册表：`employee`、`manager`、`hr`、`finance`、`it_admin`、`security`、`developer`、`agent_runtime`、`admin`。
- `RunPreset`、`FallbackPolicy`、`RagasConfig`、`PromptRegistryEntry`、`PromptRegistry`、`ObservabilityConfig`。
- 统一校验：分数范围、权重和、非空字段、fallback 配置、`total_tokens` 汇总。

**Inputs**

- loader 传入的原始 YAML / JSON / Markdown 解析结果。
- API request body。
- LLM structured output 原始对象。
- Ragas 原始 scores。
- SQLModel 从 SQLite JSON 字段反序列化后的对象。

**Outputs**

- `DocumentMetadata`、`Chunk`、`RetrievalQuery`、`RetrievalCandidate`、`AuthorityRankingItem`、`SelectedChunk`。
- `AccessFilterTrace`、`ContextBuildingTrace`、`GenerationAttempt`、`GenerationTrace`、`TraceStageStatuses`、`Trace`。
- `Citation`、`LLMAnswerOutput`、`AnswerOutput`、`AskRunResponse`、`TraceResponse`。
- `GoldenCase`、`EvaluationRun`、`EvaluationRunMetrics`、`EvaluationCaseResult`、`TokenUsage`。
- `ErrorInfo`、`ExternalObservabilityRef`。

**Must not**

- 不在 model 内做跨对象校验：`prompt_id` 是否存在、版本替代关系双向一致、golden expected 内容是否存在源文档中，交给 loader / service。
- 不把 API error 和合法 `no_evidence` / `partial_evidence` 混淆。
- 不接受注册表外角色。
- 不用 `clamp` 静默修正越界分数。
- 不引入 v1 未定义 query 类型。

**Failure modes / ErrorInfo**

- Pydantic 字段不合法：`validation_error`，`retryable=false`。
- 配置 model 校验失败：由 ConfigLoader 包装为 `config_error`，`retryable=false`。
- 源数据 model 校验失败：由 source loader 包装为 `data_error`，`retryable=false`。
- 未分类模型转换异常：`unknown_error`，`retryable=false`。

**Tests**

- `tests/unit/test_contracts.py`
- 覆盖权重和必须等于 `1.0`：`keyword_weight + vector_weight`、`retrieval_weight + authority_weight`、`authority_level_weight + version_weight`。
- 覆盖所有 score 字段只能在 `0.0 - 1.0`。
- 覆盖 `access_roles` 非空且角色必须来自角色注册表。
- 覆盖 `fallback_policy.enabled=true` 时 `fallback_llm_model` 必须非空。
- 覆盖 `TokenUsage.total_tokens` 必须等于各分项和。
- 覆盖 `RetrievalQuery.type` 只允许 `original`。
- 覆盖 `EvaluationCaseResult.trace_id` 在 `completed` 时必须非空，只有 `failed + persistence_error` 场景可为 `null`。

### 2. 配置与源数据层

**Owns**

- `ConfigLoader` 读取 `configs/run_presets.yaml`、`configs/ragas.yaml`、`configs/observability.yaml`、`configs/prompts/prompts.yaml` 和 prompt Markdown。
- DocumentMetadata loader 读取 `novatech_enterprise_docs/metadata/documents.json` 和 `documents/`。
- Golden dataset loader 读取 `novatech_enterprise_docs/golden_dataset_draft.json`。
- 配置校验和跨文件校验：`prompt_id` 存在、prompt 文件存在、Ragas metrics 合法、观测配置完整、角色合法。
- 源数据校验：文档文件存在、metadata 必填、`supersedes` / `superseded_by` 双向一致、golden `expected_doc_ids` 和 `expected_chunks_content` 可在源文档中找到。

**Inputs**

- YAML 配置文件。
- Prompt Markdown 文件。
- NovaTech metadata JSON。
- NovaTech Markdown 文档。
- Golden dataset JSON。
- 角色注册表。

**Outputs**

- `dict[str, RunPreset]` 只在 ConfigLoader 内部用于按 `config_preset_id` 查找；对外返回具体 `RunPreset` model 或 typed collection model。
- `RagasConfig`、`PromptRegistry`、`ObservabilityConfig`。
- `list[DocumentMetadata]`。
- `list[GoldenCase]`。
- Prompt 模板文本与 `PromptRegistryEntry` 的绑定结果。

**Must not**

- 不修改配置文件或源数据文件。
- 不自动补齐缺失配置。
- 不根据 `prompt_id`、`version` 或命名约定拼接 prompt 路径。
- 不根据标题、版本、日期或 tags 推断替代关系。
- 不从 golden dataset 反向扩展角色集合。
- 不把非法配置静默替换为默认配置。

**Failure modes / ErrorInfo**

- YAML / JSON 缺失或结构非法：`config_error` 或 `data_error`，`retryable=false`。
- prompt registry 缺失、`prompt_id` 不存在、prompt 文件不存在：`config_error`，`retryable=false`。
- 观测配置启用但 `project_name` 或 `endpoint` 为空：`config_error`，`retryable=false`。
- metadata 文档文件缺失、替代关系不一致、golden expected 内容不存在：`data_error`，`retryable=false`。
- 文件短暂不可读或锁定：`dependency_error`，`retryable=true`，最多按默认重试策略重试。

**Tests**

- `tests/unit/test_config_loader.py`
- `tests/unit/test_source_data_loader.py`
- `tests/unit/test_golden_dataset_loader.py`
- 覆盖合法 fixtures 能加载为强类型 model。
- 覆盖 `prompt_id` 不存在时失败，不自动猜路径。
- 覆盖 prompt 文件缺失时失败。
- 覆盖角色注册表外角色在 metadata、golden case 中失败。
- 覆盖 `supersedes` / `superseded_by` 双向不一致时失败。
- 覆盖 golden `expected_doc_ids` 不存在、`expected_chunks_content` 不存在时失败。

### 3. 索引与检索层

**Owns**

- `Chunker`：按 spec 切分 Markdown 为 `Chunk`。
- `Indexer`：构建和校验派生索引，记录 `chunk_strategy`、`embedding_model`、构建时间、源数据版本摘要。
- BM25：按角色构建可访问 node 集合或 per-role BM25 retriever。
- Chroma：使用 PersistentClient 和角色展开 metadata filter。
- `QueryFusionRetriever` adapter：用 LlamaIndex relative score fusion，`num_queries=1`，只处理 original query。
- 权限前置过滤：BM25 和 Chroma 检索前过滤，不允许候选后过滤占用 top_k。
- `RetrievalCandidate` 转换与 score 归一化。

**Inputs**

- `list[DocumentMetadata]` 和源 Markdown 文本。
- `RunPreset`：`chunk_strategy`、`retriever_type`、`top_k`、`embedding_model`、`keyword_weight`、`vector_weight`。
- `RetrievalQuery(type="original", text=question)`。
- `user_role`。
- 角色注册表。

**Outputs**

- `list[Chunk]`。
- 派生索引文件：Chroma persistent directory、BM25 index cache、index manifest。
- `list[RetrievalCandidate]`。
- `AccessFilterTrace(user_role=..., access_filter_applied=true, filter_mode="pre_retrieval", filtered_out_count=null)`。

**Must not**

- 不启用 query rewrite、multi-query 或 LLM query generation。
- 不使用 LlamaIndex QueryEngine 生成最终答案。
- 不让权限外 chunk 占用 BM25 或 Chroma top_k 候选位。
- 不在 Trace 中暴露权限外 chunk 的 ID、正文、摘要或分数。
- 不因 `QueryFusionRetriever` 只有 fusion score 而丢失 `keyword_score` / `vector_score`。
- 不使用不匹配当前 `RunPreset` 的旧索引继续运行。
- 不在检索失败后退回全量文档扫描或空 context 自由回答。

**Failure modes / ErrorInfo**

- 当前索引 manifest 与 `chunk_strategy` / `embedding_model` / 源数据摘要不匹配且重建失败：`retrieval_error`，`retryable=false` 或由底层依赖决定。
- Chroma / embedding API timeout、429、5xx：`dependency_error`，`retryable=true`。
- BM25 或 Chroma 不支持检索前置角色过滤：`permission_error`，`retryable=false`。
- 索引损坏或检索异常：`retrieval_error`，`retryable=false`。
- 无可访问候选：不是错误，返回空 `RetrievalCandidate[]`，后续生成合法 `no_evidence`。

**Tests**

- `tests/unit/test_chunker.py`
- `tests/unit/test_index_manifest.py`
- `tests/unit/test_retriever_scores.py`
- `tests/integration/test_retrieval_access_filter.py`
- 覆盖制度文档按 `##` 切分、FAQ 每个 `### Qx` 一个 chunk、API/工具文档每个工具定义一个 chunk。
- 覆盖 Chroma metadata 包含 `access_employee`、`access_manager`、`access_hr`、`access_finance`、`access_it_admin`、`access_security`、`access_developer`、`access_agent_runtime`、`access_admin`。
- 覆盖 `employee` 检索时不返回只允许 `finance` 的 chunk，且权限外 chunk 不占用 top_k。
- 覆盖单通道模式未使用通道 score 为 `0.0`。
- 覆盖 hybrid score 归一化和 `keyword_weight` / `vector_weight` 组合。
- 覆盖索引 manifest 不匹配时触发重建，重建失败不继续使用旧索引。

### 4. 排序与上下文层

**Owns**

- `AuthorityRanker`：根据 retrieval score、authority level、版本状态和 run preset 权重生成 `AuthorityRankingItem`。
- `ContextBuilder`：从排序后的候选选择最多 `top_k` 个 `SelectedChunk`，构建 prompt context 和 `ContextBuildingTrace`。
- FAQ 与正式制度优先级规则。
- 旧版被新版替代时的版本状态分。

**Inputs**

- `list[RetrievalCandidate]`。
- 候选对应 `Chunk` / `DocumentMetadata` 强类型 metadata。
- `RunPreset`：`retrieval_weight`、`authority_weight`、`authority_level_weight`、`version_weight`、`top_k`。
- 原始 question，用于判断是否明确询问历史规则或旧版。

**Outputs**

- `list[AuthorityRankingItem]`。
- `list[SelectedChunk]`。
- `ContextBuildingTrace(selected_chunks, prompt_context_preview, context_token_count)`。
- prompt context 文本片段，作为 generation 输入。

**Must not**

- 不把 AuthorityRanker 做成 LlamaIndex 黑盒 reranker。
- 不用额外负分或 `clamp` 修正越界结果。
- 不把权限外 chunk 重新加入排序或上下文。
- 不将被新版替代的旧制度与新版制度作为同等依据同时注入。
- 不让 FAQ 覆盖正式制度。
- 不新增 `selection_reason` 或 `exclusion_reason` 字段。

**Failure modes / ErrorInfo**

- 权威或版本 score 算法产生越界：`validation_error`，`retryable=false`。
- 缺少候选 metadata 导致无法排序：`data_error`，`retryable=false`。
- 上下文 token 估算失败但可用简单估算替代时不失败；如果导致无法构造 prompt：`unknown_error`，`retryable=false`。
- 无 selected chunks：不是系统错误，进入 generation 生成合法 `no_evidence`。

**Tests**

- `tests/unit/test_authority_ranker.py`
- `tests/unit/test_context_builder.py`
- 覆盖 `official_policy=1.0`、`process_guide=0.8`、`api_reference=0.7`、`faq=0.4`。
- 覆盖 `superseded_by` 存在时 `version_status_score=0.2`。
- 覆盖用户明确问历史规则时旧版可得 `0.7`。
- 覆盖 `final_score = retrieval_score * retrieval_weight + authority_score * authority_weight`。
- 覆盖报销 v2 正式制度能排在相关性更高但已被替代的 v1 前面。
- 覆盖 ContextBuilder 只从排序候选中选 `top_k`，输出 `SelectedChunk.content` 作为 Ragas contexts 标准来源。

### 5. 生成与 Trace 层

**Owns**

- LangChain chat model wrapper 和 OpenAI-compatible structured output。
- Prompt 组装：静态 Markdown + XML 风格 `<context>` chunk 标签。
- schema repair：主模型输出结构非法时一次修复调用，fallback 输出结构非法时一次修复调用。
- fallback：只在 generation 阶段按 `FallbackPolicy` 处理 timeout、rate_limit、server_error、structured_output_failure。
- `GenerationAttempt`、`GenerationTrace`、`LLMAnswerOutput`、`AnswerOutput`。
- `TraceStore`：SQLite + SQLModel + JSON 字段持久化完整 `Trace`。
- 异步 Ask lifecycle：`POST /api/ask` 创建并持久化 running Trace 后立即返回，后台执行 pipeline，前端轮询 Trace。
- 可选 Phoenix / OpenInference 外部观测引用。

**Inputs**

- `question`、`user_role`、`RunPreset`、resolved prompt template。
- `list[SelectedChunk]` 和 prompt context。
- `Trace` 当前状态。
- LLM SDK response、usage metadata、error。
- `ObservabilityConfig`。

**Outputs**

- `GenerationTrace`。
- `LLMAnswerOutput`。
- `AnswerOutput(trace_id=...)` 仅在 Trace completed 后组装。
- 持久化 `Trace(status=running|completed|failed)`。
- `TraceResponse(trace, answer_output|null)`。
- 可选 `ExternalObservabilityRef`。

**Must not**

- 不把 raw LLM text 当作 `AnswerOutput` 返回。
- 不在检索失败、权限过滤失败、配置非法、索引损坏、用户问题超出知识库范围时触发模型 fallback。
- 不在 structured output 修复失败后伪装成 `no_evidence`。
- 不让 Phoenix 导出失败改变本地 Trace status。
- 不把 Trace 内容重新注入 prompt。
- 不在 `POST /api/ask` 返回假答案；答案只能通过 Trace completed 后的 `GET /api/traces/{trace_id}` 读取。

**Failure modes / ErrorInfo**

- 请求校验在 trace_id 创建前失败：API error，`trace_id=null`，通常 `validation_error`。
- 初始 Trace 持久化失败：API error `persistence_error`，`trace_id=null` 或仅在已持久化时返回。
- LLM timeout、429、5xx：`dependency_error`，`retryable=true`，按重试策略后可 fallback。
- structured output repair 后仍非法：`validation_error`，`retryable=false`，可按策略触发 fallback；fallback 仍失败则 Trace failed。
- Trace 写入失败：`persistence_error`，`retryable=true`。
- Phoenix 导出失败：`observability_error`，不影响 Ask / Evaluation 主状态。

**Tests**

- `tests/unit/test_prompt_registry.py`
- `tests/unit/test_answer_generator.py`
- `tests/unit/test_trace_store.py`
- `tests/integration/test_ask_lifecycle.py`
- 覆盖 generation attempt 顺序：`primary -> primary_repair -> fallback -> fallback_repair`。
- 覆盖 fallback 只在允许原因触发，且最多一次 fallback answer attempt。
- 覆盖 schema repair 不计入 `max_fallback_attempts`。
- 覆盖 completed Trace 必须有 `answer_output`，running / failed Trace 的 `answer_output=null`。
- 覆盖 failed Trace 记录 `failed_stage` 和脱敏 `ErrorInfo`。
- 覆盖 Phoenix 导出失败只写 `external_observability.export_status="failed"` 或日志，不改变 Trace status。

### 6. Evaluation 层

**Owns**

- `EvaluationRun` runner：进程内后台任务或 asyncio task。
- `EvaluationCaseResult` 创建与更新。
- Ragas adapter：将 KnowFlow Trace + GoldenCase 映射为 Ragas 输入。
- resolved evaluator model / embedding 继承规则。
- run 级聚合 metrics：total/completed/failed cases、raw Ragas averages、avg token usage、fallback_used_cases、error_type_counts。
- startup stale run cleanup：服务启动时把遗留 `running` run 标记为 `failed`，`unknown_error`，message 固定为 `Evaluation runner stopped before completion`。

**Inputs**

- `dataset_id`。
- `config_preset_id`。
- 请求选择的 `ragas_metrics`。
- `RunPreset` 快照。
- `RagasConfig`。
- `list[GoldenCase]`。
- AskService pipeline 输出的 Trace / AnswerOutput。

**Outputs**

- `EvaluationRun(status=running|completed|partial_failed|failed)`。
- `EvaluationCaseResult(status=completed|failed)`。
- `EvaluationRunMetrics`。
- 持久化 records，供 API 和前端读取。

**Must not**

- 不使用 Ragas 替代 KnowFlow Trace、Case Detail 或 EvaluationRun。
- 不让 Ragas 直接读取 Chroma。
- 不把 `Trace.retrieval.candidates[].content` 当作标准 `contexts` 来源；标准来源只能是 `Trace.context_building.selected_chunks[].content`。
- 不持久化 display score、Performance Score、Pareto frontier 或 Pareto optimal。
- 不自动恢复或补跑 stale running run。
- 不让失败 case 参与 Ragas 平均分。

**Failure modes / ErrorInfo**

- 创建 run 前配置或数据非法：API 直接返回 `config_error` / `data_error`，不创建假 run。
- 单 case Ask 失败且 Trace 已持久化：`EvaluationCaseResult.status=failed`，`trace_id` 非空，记录 Ask 的 `ErrorInfo`。
- Trace 创建或持久化失败：`EvaluationCaseResult.status=failed`，`trace_id=null`，`error.type=persistence_error`，不运行 Ragas。
- Ragas 依赖 timeout、429、5xx：`dependency_error`，`retryable=true`，case 可失败并继续后续 case。
- 连续多个 case 因同一外部依赖失败达到轻量熔断阈值：run `failed`，`dependency_error`。
- EvaluationCaseResult 无法写入或连续持久化失败：run `failed`，`persistence_error`。

**Tests**

- `tests/unit/test_ragas_adapter.py`
- `tests/unit/test_evaluation_metrics.py`
- `tests/integration/test_evaluation_runner.py`
- `tests/integration/test_stale_run_cleanup.py`
- 覆盖 Ragas mapping：`question`、`answer`、`contexts`、`reference`、支持时的 `retrieved_contexts`。
- 覆盖 evaluator model / embedding 默认继承 `RunPreset`，显式配置时使用 RagasConfig。
- 覆盖部分 case 失败后 run 进入 `partial_failed`。
- 覆盖全部 case 成功后 run 进入 `completed`。
- 覆盖 run 创建前配置失败不创建 run。
- 覆盖 startup stale cleanup 不在查询接口中隐式修改状态。

### 7. API 层

**Owns**

- FastAPI app、依赖注入、统一 API 错误响应。
- `POST /api/ask`、`GET /api/traces/{trace_id}`。
- `POST /api/evaluation-runs`、`GET /api/evaluation-runs`、`GET /api/evaluation-runs/{run_id}`、`GET /api/evaluation-runs/{run_id}/cases`、`GET /api/evaluation-runs/{run_id}/cases/{case_id}`。
- `GET /api/datasets`、`GET /api/datasets/{dataset_id}`。
- `GET /api/configs/run-presets`、`GET /api/configs/ragas`。
- API request / response model 与 `ErrorInfo` 映射。

**Inputs**

- JSON request body。
- path params：`trace_id`、`run_id`、`case_id`、`dataset_id`。
- service 层返回的强类型 model。

**Outputs**

- `AskRunResponse`。
- `TraceResponse`。
- Evaluation run list/detail/cases typed responses。
- dataset/config read-only typed responses。
- 统一错误：

```json
{
  "error": {
    "type": "dependency_error",
    "message": "LLM service is temporarily unavailable.",
    "retryable": true,
    "trace_id": "trace_001"
  }
}
```

**Must not**

- 不提供文档上传、用户管理、权限管理、Checklist 编辑、Prompt 编辑、业务工具执行 API。
- 不提供 Phoenix UI 嵌入、代理或会话 API。
- 不在 `GET` 查询接口中隐式修复 stale run。
- 不将 `no_evidence` / `partial_evidence` 渲染为 API error。
- 不对 Ask mutation 做静默自动重试。

**Failure modes / ErrorInfo**

- API body、path param 或角色非法：`validation_error`，`retryable=false`，`trace_id=null`。
- 配置加载失败：`config_error`，`retryable=false`。
- dataset 不存在或非法：`data_error`，`retryable=false`。
- Trace / Evaluation 读取或写入失败：`persistence_error`，按实际重试性标记。
- 异步 Ask 启动后链路失败：优先通过 Trace failed 返回，不通过 `POST /api/ask` 伪装同步失败。

**Tests**

- `tests/integration/test_api_ask.py`
- `tests/integration/test_api_traces.py`
- `tests/integration/test_api_evaluation_runs.py`
- `tests/integration/test_api_datasets_configs.py`
- 覆盖 `POST /api/ask` 成功只返回 `trace_id + running`。
- 覆盖 `GET /api/traces/{trace_id}` running / completed / failed 三种状态。
- 覆盖创建 EvaluationRun 后立即返回 `run_id + running`。
- 覆盖 run/case 查询接口不隐式修改 run 状态。
- 覆盖统一 API error 不泄露密钥、token、完整请求体或敏感响应。

### 8. 前端层

**Owns**

- App Shell：`SideNav`、`TopContextBar`、`MainWorkspace`。
- Ask workspace：输入、角色选择、提交、轮询、Answer Panel、Trace Inspector。
- Trace Inspector：Retrieval candidates、Authority ranking、Context building、Generation output tabs。
- Evaluation views：Run Evaluation、Runs Table、Run Detail、Case Detail。
- Optimization：Weight Controls、Metrics Comparison Table、Cost-Performance Pareto Chart 和表格替代数据。
- TypeScript API types 与后端 response 对齐。
- TanStack Query 轮询停止规则。
- Naive UI theme override、响应式、可访问性。

**Inputs**

- `GET /api/configs/run-presets`、`GET /api/configs/ragas`。
- `GET /api/datasets`。
- `POST /api/ask`、`GET /api/traces/{trace_id}`。
- Evaluation run/case APIs。
- 前端本地 UI state：当前 dataset/run/case、Optimization 权重。

**Outputs**

- Ask 答案、引用、相关 chunk 和 Trace。
- Evaluation run 创建表单、run 列表、run 详情、case 详情。
- 前端现场计算 display score 和 Pareto frontier。
- API error、表单校验错误、运行失败摘要。

**Must not**

- 不硬编码角色选择；角色应来自后端配置/registry 暴露的只读数据，或与同一 registry 生成的前端常量保持一致。
- 不把 running Trace 渲染成假答案。
- 不把 failed Trace 渲染成 `no_evidence`。
- 不将 `access_filter.filtered_out_count=null` 显示为 `0`。
- 不 iframe 嵌入 Phoenix UI。
- 不把缺失 metric 当作 `0` 参与 display score。
- 不持久化 Optimization 权重、display score 或 Pareto frontier 到后端。
- 不展示后端未提供的平均延迟列。

**Failure modes / ErrorInfo**

- API error：显示独立错误区域，`role="alert"`，如果包含 `trace_id` 提供复制入口。
- Trace stage `failed`：Trace Inspector 展示 `failed_stage`、`error.type`、`error.message`、`error.retryable`。
- Ragas metric 缺失：display score 显示“不可计算”，排序时排在可计算 run 之后。
- 权重总和为 0：Weight Controls 附近显示校验错误，不计算 display score。
- case `trace_id=null`：显示 case 级 `persistence_error`，不提供 Trace 跳转。

**Tests**

- `frontend/tests/unit/trace-inspector.spec.ts`
- `frontend/tests/unit/optimization-scoring.spec.ts`
- `frontend/tests/unit/evaluation-views.spec.ts`
- `frontend/tests/e2e/ask.spec.ts`
- `frontend/tests/e2e/evaluation.spec.ts`
- 覆盖 Ask 轮询在 completed / failed 后停止。
- 覆盖 Trace Inspector 四个 tab 的 stage status 展示。
- 覆盖 `filtered_out_count=null` 的文案。
- 覆盖 Generation attempts 时间线和 fallback 信息。
- 覆盖 Run Detail 的 `running`、`completed`、`partial_failed`、`failed` 状态。
- 覆盖 Case Detail 的 expected vs actual 对比。
- 覆盖 Optimization display score 和 Pareto frontier 前端计算。
- 覆盖 1440px、1024px、768px、375px 响应式布局和基本可访问性。

## 实施顺序

### Phase 0: 项目骨架和命令基线

- [ ] 创建 `backend/`、`frontend/`、`configs/`、`data/` 目录和最小项目配置。
- [ ] 后端建立 `requirements.txt`、pytest、ruff、mypy 配置。
- [ ] 前端建立 Vite + Vue 3 + TypeScript + Naive UI + Pinia + TanStack Query + ECharts + Vitest + Playwright + ESLint + Prettier。
- [ ] 创建默认 configs 文件：`run_presets.yaml`、`ragas.yaml`、`observability.yaml`、`prompts/prompts.yaml`、`prompts/answer_v1.md`。
- [ ] 验证命令：

```powershell
conda activate langchain
python --version
pytest --version
ruff --version
mypy --version
```

```powershell
conda activate langchain
cd frontend
pnpm install
pnpm lint
pnpm test:unit
```

### Phase 1: 契约层优先

- [ ] 先写 `test_contracts.py` 覆盖所有枚举、校验、权重、角色和 token usage。
- [ ] 实现 Pydantic / SQLModel model。
- [ ] 运行后端单测和静态检查。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests/unit/test_contracts.py -v
ruff check backend
mypy backend
```

### Phase 2: 配置和源数据加载

- [ ] 先写 ConfigLoader、DocumentMetadata loader、Golden dataset loader 的失败用例。
- [ ] 实现 loader 和跨文件校验。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests/unit/test_config_loader.py backend/tests/unit/test_source_data_loader.py backend/tests/unit/test_golden_dataset_loader.py -v
ruff check backend
mypy backend
```

### Phase 3: 持久化和 TraceStore

- [ ] 先写 SQLite + SQLModel 的 Trace、EvaluationRun、EvaluationCaseResult 持久化测试。
- [ ] 实现 database session、TraceStore、EvaluationStore。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests/unit/test_trace_store.py backend/tests/unit/test_evaluation_store.py -v
```

### Phase 4: Chunker、Indexer、Retriever

- [ ] 先写 chunk 切分和权限前置过滤测试。
- [ ] 实现 Chunker、index manifest、BM25、Chroma、QueryFusionRetriever adapter。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests/unit/test_chunker.py backend/tests/unit/test_index_manifest.py backend/tests/unit/test_retriever_scores.py backend/tests/integration/test_retrieval_access_filter.py -v
```

### Phase 5: AuthorityRanker 和 ContextBuilder

- [ ] 先写权威排序公式、版本替代、FAQ 降权、上下文选择测试。
- [ ] 实现排序和上下文构建。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests/unit/test_authority_ranker.py backend/tests/unit/test_context_builder.py -v
```

### Phase 6: Generation 和 AskService

- [ ] 先写 prompt 组装、structured output、schema repair、fallback、Trace lifecycle 测试。
- [ ] 实现 AnswerGenerator、LLM client wrapper、AskService。
- [ ] 用 fake LLM 覆盖成功、no_evidence、partial_evidence、cannot_execute、schema repair、fallback、失败 Trace。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests/unit/test_answer_generator.py backend/tests/integration/test_ask_lifecycle.py -v
```

### Phase 7: Evaluation runner 和 Ragas adapter

- [ ] 先写 Ragas adapter mapping、case result、run metrics、stale cleanup 测试。
- [ ] 实现进程内 Evaluation runner。
- [ ] 用 fake Ragas adapter 做确定性测试；真实 Ragas 留集成 smoke test。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests/unit/test_ragas_adapter.py backend/tests/unit/test_evaluation_metrics.py backend/tests/integration/test_evaluation_runner.py backend/tests/integration/test_stale_run_cleanup.py -v
```

### Phase 8: API 层

- [ ] 先写 API integration tests，使用 fake services 或 test DB。
- [ ] 实现 ask/traces、evaluation-runs/cases、datasets/configs 路由和统一错误响应。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests/integration/test_api_ask.py backend/tests/integration/test_api_traces.py backend/tests/integration/test_api_evaluation_runs.py backend/tests/integration/test_api_datasets_configs.py -v
ruff check backend
mypy backend
```

### Phase 9: 前端 typed API 和基础 Shell

- [ ] 先定义 TypeScript types 与后端 response 对齐。
- [ ] 实现 API client、AppShell、SideNav、TopContextBar。
- [ ] 验证命令：

```powershell
conda activate langchain
cd frontend
pnpm lint
pnpm test:unit
```

### Phase 10: Ask Workspace 和 Trace Inspector

- [ ] 实现 AskInputPanel、AnswerPanel、CitationList、TraceInspector。
- [ ] 实现轮询停止、错误区域、失败 Trace 展示。
- [ ] 验证命令：

```powershell
conda activate langchain
cd frontend
pnpm test:unit -- trace-inspector
pnpm exec playwright test tests/e2e/ask.spec.ts
```

### Phase 11: Evaluation Views

- [ ] 实现 EvaluationRunForm、RunsTable、RunDetailView、CaseDetailView。
- [ ] 实现 run/case 轮询和 expected vs actual 对比。
- [ ] 验证命令：

```powershell
conda activate langchain
cd frontend
pnpm test:unit -- evaluation
pnpm exec playwright test tests/e2e/evaluation.spec.ts
```

### Phase 12: Optimization

- [ ] 实现 MetricWeightControls、MetricsComparisonTable、ParetoChart。
- [ ] display score 和 Pareto frontier 只在前端计算。
- [ ] 验证命令：

```powershell
conda activate langchain
cd frontend
pnpm test:unit -- optimization
pnpm exec playwright test tests/e2e/optimization.spec.ts
```

### Phase 13: 端到端验收

- [ ] 启动后端和前端，使用 NovaTech 数据集跑 Ask smoke test。
- [ ] 运行一个小型 EvaluationRun，确认 completed / partial_failed 都可展示。
- [ ] 检查 Trace Inspector、Case Detail、Optimization 的数据来源符合契约。
- [ ] 验证命令：

```powershell
conda activate langchain
pytest backend/tests -v
ruff check backend
mypy backend
```

```powershell
conda activate langchain
cd frontend
pnpm lint
pnpm test:unit
pnpm exec playwright test
pnpm build
```

## 验收标准

- 契约层完整覆盖 `docs/specs/04_data_structures.md` 所列 model，跨模块不传裸 `dict`。
- `ConfigLoader` 能加载并校验全部配置、PromptRegistry、RunPreset、RagasConfig、ObservabilityConfig。
- DocumentMetadata loader 校验版本替代关系双向一致，golden dataset loader 校验 expected doc / chunk 内容存在。
- Retriever 支持 keyword、vector、hybrid，权限过滤在 BM25 和 Chroma 检索前生效，Trace 不暴露权限外 chunk。
- `RetrievalCandidate` 保留 `keyword_score`、`vector_score`、`retrieval_score`。
- `AuthorityRanker` 按 spec 公式输出 `AuthorityRankingItem`，新版正式制度优先于已替代旧版和 FAQ。
- `ContextBuilder` 输出 `SelectedChunk` 和 `ContextBuildingTrace`，Ragas contexts 只来自 selected chunks full content。
- Ask API 异步返回 `trace_id + running`，Trace completed 后返回 `AnswerOutput`，failed 时返回失败 Trace。
- Generation structured output、schema repair、fallback 顺序和 `GenerationAttempt` Trace 可验证。
- TraceStore 写入前校验完整 `Trace` model。
- EvaluationRun runner 持久化 config 快照，按 case 写入 `EvaluationCaseResult`，聚合 raw Ragas metrics 和 token usage。
- 服务启动时 stale `running` EvaluationRun 被标记 failed，查询接口不隐式修改。
- API 只提供 spec 允许的 endpoints，错误响应统一且脱敏。
- 前端 Ask、Trace Inspector、Evaluation views、Optimization 满足 spec 的状态、响应式和可访问性要求。
- display score 和 Pareto frontier 不写入后端。
- 后端 `pytest`、`ruff`、`mypy` 通过；前端 `pnpm lint`、`pnpm test:unit`、`pnpm build`、Playwright 核心 e2e 通过。

## 风险点

- LlamaIndex `QueryFusionRetriever` 可能不直接暴露足够的 per-channel score。实施时必须用子 retriever 结果补齐 `keyword_score` / `vector_score`，否则不能通过 Trace 契约。
- Chroma metadata list contains 支持在版本间可能不稳定。必须使用角色展开布尔字段做 metadata filter。
- BM25 权限前置过滤容易误做成候选后过滤。测试必须证明权限外 chunk 不占用 top_k。
- Ragas 版本的 metric 参数名可能变化。adapter 要保持语义映射，不让版本差异改变 `contexts` 来源。
- LLM structured output 和 token usage metadata 在不同 OpenAI-compatible provider 上字段可能不同。wrapper 只能做必要映射，不能放宽 schema 校验。
- 进程内后台任务在开发重载时可能留下 running run。startup stale cleanup 必须在应用启动路径显式执行。
- 前端表格和图表容易把缺失 metric 当 0。Optimization 测试必须覆盖不可计算状态。
- API / 前端类型漂移风险高。实施时应从后端 OpenAPI 或共享 schema 生成前端类型，或至少用 contract tests 锁定字段。

## 自检

- Spec 覆盖：本计划覆盖 00-13 中的产品主链路、模块边界、数据结构、API、前端、评估、配置、排除项、持久化、检索、错误处理和技术栈。
- 必填模块覆盖：契约层、配置与源数据层、索引与检索层、排序与上下文层、生成与 Trace 层、Evaluation 层、API 层、前端层均有 Owns / Inputs / Outputs / Must not / Failure modes / ErrorInfo / Tests。
- 数据流一致性：跨模块数据流明确使用 `docs/specs/04_data_structures.md` 的 model，不允许裸 `dict` 穿越模块边界。
- Scope 控制：没有引入 spec 未要求的新功能，没有 backward compatibility。
- 验证闭环：每个阶段都有对应测试与命令，最终有后端、前端和端到端验收命令。

## Approval Gate

后续实施会创建后端、前端、配置、数据库和索引目录，并改变系统级数据契约、API、持久化和前端行为。开始编码前需要用户明确批准实施范围。

建议批准语句：

```text
批准按 docs/superpowers/plans/2026-05-22-knowflow-v1-module-contracts.md 实施 KnowFlow v1；严格按 specs 00-13，不增加新功能，不做 backward compatibility。
```
