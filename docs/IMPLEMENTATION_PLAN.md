# KnowFlow v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现一个具备文档索引、白盒 RAG 问答、Phoenix 追踪与 Ragas/Phoenix 评估闭环的 KnowFlow v1。

---

## 当前进度总览（2026-05-27）

| 任务 | 状态 | 备注 |
|------|------|------|
| 1. 项目骨架/依赖/配置 | ✅ 完成 | 测试通过 |
| 2. Document Registry | ✅ 完成 | 测试通过 |
| 3. Indexing Service & CLI | ✅ 完成 | 功能可用（`knowflow-kb init` 通过），单元测试待补 |
| 4. Retriever Strategy | ✅ 完成 | 功能可用（hybrid RRF 已验证），单元测试待补 |
| 5. Phoenix 追踪 | ✅ 完成 | OTLP trace + deep link 已验证 |
| 6. Runtime RAG | ✅ 完成 | Ask API 返回 correct 结果，单元测试待补 |
| 7. Ask API + SSE | ✅ 完成 | FastAPI + SSE streaming 已验证，单元测试待补 |
| 8. Vue 前端 | ✅ 完成 | 单栏 Ask 工作台已构建 |
| 9. Phoenix Experiment + Ragas | ✅ 完成 | evaluator 返回 float；相关测试通过 |
| 10. 端到端验证 | ⚠️ 人工验收收尾 | Step 5 的 1-4 已人工通过；Phoenix trace link 改用 `/redirects/traces/{trace_id}`；真实 provider experiment 待环境变量与人工运行 |

### 环境验收项

1. **Phoenix experiment 人工验收** — evaluator wrapper 已提取 `MetricResult.value` 并返回 `float`，`tests/unit/evaluation/test_evaluators.py` 已覆盖该契约。真实 Phoenix experiment 仍需要本地 Phoenix、可用 LLM/embedding provider 环境变量后手工确认 UI 展示四个 evaluator result。

2. **Provider 环境变量** — `scripts/run_experiment.py` 需要 `CHATGPT_API_KEY`、`CHATGPT_BASE_URL`、`ZHIPUAI_EMBEDDINGS_API_KEY`、`ZHIPUAI_EMBEDDINGS_BASE_URL`。文档只记录变量名，不记录值。

3. **Conda env 依赖一致性** — 端到端测试依赖 `llama-index-core`、`bm25s`、`email-validator` 等项目声明依赖；执行前需确保这些包安装在 `langchain` 环境中，而不是仅存在于不可访问的 user site-packages。

4. **LLM 供应商选择** — Google Gemini 免费层 20次/天限流，ZhipuAI 每分钟限流，DeepSeek 不支持 structured output。当前运行手册采用 ChatAnywhere `gpt-5-mini` 作为 RAG 和评估 LLM。

**Architecture:** 后端采用 FastAPI 与 `src/knowflow/` Python 包承载配置、索引、检索、Runtime RAG、Ask API、Phoenix 与 Evaluation 模块；前端采用 Vue 3 + TypeScript 实现单栏 Ask 工作台。Chroma 负责 dense index，LlamaIndex `BM25Retriever` 负责 sparse index，LlamaIndex `QueryFusionRetriever` 负责 hybrid fusion；Ask 与 Phoenix experiment task 复用同一个 Runtime RAG service。

**Tech Stack:** Python、FastAPI、Pydantic、LlamaIndex、Chroma、LangChain ChatModel、Phoenix/OpenInference、Ragas、SQLite、Vue 3、TypeScript、Vite、Vitest、Playwright

---

## 实施边界

本计划以 [PRD](PRD.md)、[ARCHITECTURE](ARCHITECTURE.md) 与 [specs](specs/00_index.md) 为实现依据，并锁定以下边界：

- 只实现一套知识库 `knowledge_base/`，不实现上传或管理 UI。
- `init` / `rebuild` 为全部文档构建 Chroma 与 BM25；`add` / `update` 对 Chroma 做 document 级变更并全量重建 BM25。
- 默认检索过滤 `status = active`，inactive 文档仍被索引和维护。
- Hybrid retrieval 使用 LlamaIndex `QueryFusionRetriever`；不自建融合算法。
- Runtime RAG 是 Ask API 与 Phoenix experiment task 的唯一问答行为入口。
- Phoenix 保存 trace/span/dataset/experiment/evaluator result；KnowFlow 不自建这些数据模型或页面。
- 前端只实现单栏 Ask 工作台与 Phoenix 外链。
- Ask 请求使用 `request_status` 表达 `running/completed/failed` 整体生命周期，使用 `stage` 表达执行中的 Runtime 阶段。
- KnowFlow 自有、持久化或跨模块传递的数据通过 Pydantic contracts 校验；不镜像 LlamaIndex、Chroma、bm25s、Phoenix 或 Ragas 内部实体。

## 目录与文件映射

计划建立以下代码结构：

```text
pyproject.toml
configs/
  config.yaml
  prompts/
    answer_v1.md
    prompts.yaml

src/knowflow/
  __init__.py
  main.py
  config.py
  contracts/
    __init__.py
    retrieval.py
    runtime.py
    errors.py
  knowledge_base/
    models.py
    registry.py
  indexing/
    service.py
    cli.py
  retrieval/
    bm25_loader.py
    service.py
  runtime/
    models.py
    prompt.py
    service.py
  observability/
    phoenix.py
  ask/
    models.py
    repository.py
    service.py
    api.py
  evaluation/
    models.py
    dataset.py
    evaluators.py
    experiment.py

frontend/
  package.json
  vite.config.ts
  src/
    App.vue
    main.ts
    api/ask.ts
    components/
      QuestionComposer.vue
      RequestStatus.vue
      AnswerPanel.vue
      CitationList.vue
    styles/main.css

tests/
  unit/
  integration/
frontend/src/**/*.spec.ts
frontend/e2e/ask-page.spec.ts
```

文件职责保持单一：索引模块不调用 Runtime，检索模块不生成回答，Ask API 不直接操作 retriever，Evaluation 只适配 Runtime 与 Phoenix。

## 任务 1：项目骨架、依赖与运行配置

**Status:** Completed on 2026-05-25. Implemented in `e2ee8c4`, `63179ab`, and `af99035`; final branch verification included the full suite passing (`47 passed`).

**Files:**
- Create: `pyproject.toml`
- Create: `configs/config.yaml`
- Create: `configs/prompts/prompts.yaml`
- Create: `configs/prompts/answer_v1.md`
- Create: `src/knowflow/__init__.py`
- Create: `src/knowflow/config.py`
- Create: `src/knowflow/contracts/__init__.py`
- Create: `src/knowflow/contracts/errors.py`
- Test: `tests/unit/test_config.py`

- [x] **Step 1: 写配置加载失败测试**

覆盖 YAML 加载、`partial_evidence_top_n <= context.top_n`、仅对 `hybrid_weighted` 生效的 hybrid weights 约束与配置中不得声明 secret 字段。默认 YAML 的示例权重为 `0.5/0.5`；`hybrid_rrf` 可以携带权重字段但运行时不读取：

```python
def test_partial_evidence_top_n_cannot_exceed_context_top_n(tmp_path):
    path = write_config(tmp_path, context_top_n=2, partial_top_n=3)
    with pytest.raises(ValidationError):
        load_runtime_config(path)


def test_hybrid_weighted_requires_weights(tmp_path):
    path = write_config(tmp_path, strategy="hybrid_weighted", hybrid=None)
    with pytest.raises(ValidationError):
        load_runtime_config(path)


def test_hybrid_weighted_rejects_weights_outside_unit_interval(tmp_path):
    path = write_config(tmp_path, strategy="hybrid_weighted", hybrid={"dense_weight": 1.1, "sparse_weight": 0.0})
    with pytest.raises(ValidationError):
        load_runtime_config(path)


def test_hybrid_weighted_rejects_weights_that_do_not_sum_to_one(tmp_path):
    path = write_config(tmp_path, strategy="hybrid_weighted", hybrid={"dense_weight": 0.6, "sparse_weight": 0.3})
    with pytest.raises(ValidationError):
        load_runtime_config(path)
```

- [x] **Step 2: 运行测试确认初始失败**

Run:

```powershell
conda run -n langchain pytest tests/unit/test_config.py -v
```

Expected: FAIL，原因是 `knowflow.config` 尚不存在。

- [x] **Step 3: 建立依赖清单与配置模型**

`pyproject.toml` 声明后端运行与测试依赖；实现 Pydantic 配置模型：

```python
class RetrieverConfig(BaseModel):
    strategy: Literal["vector", "bm25", "hybrid_rrf", "hybrid_weighted"]
    top_k: int = Field(gt=0)
    hybrid: HybridConfig | None = None


class ResponseConfig(BaseModel):
    partial_evidence_top_n: int = Field(gt=0)


class RuntimeConfig(BaseModel):
    context: ContextConfig
    response: ResponseConfig
    retriever: RetrieverConfig

    @model_validator(mode="after")
    def validate_relationships(self) -> "RuntimeConfig":
        if self.response.partial_evidence_top_n > self.context.top_n:
            raise ValueError("partial_evidence_top_n must not exceed context.top_n")
        if self.retriever.strategy == "hybrid_weighted":
            if not self.retriever.hybrid:
                raise ValueError("hybrid_weighted requires hybrid weights")
            if not (
                0 <= self.retriever.hybrid.dense_weight <= 1
                and 0 <= self.retriever.hybrid.sparse_weight <= 1
            ):
                raise ValueError("hybrid weights must be between 0 and 1")
            if not isclose(
                self.retriever.hybrid.dense_weight + self.retriever.hybrid.sparse_weight,
                1.0,
                rel_tol=0.0,
                abs_tol=1e-9,
            ):
                raise ValueError("hybrid weights must sum to 1.0")
        return self
```

`answer_v1.md` 写入 `06_runtime_rag.md` 确认的固定 Markdown system prompt；`prompts.yaml` 只映射 `answer_v1` 到该文件。

- [x] **Step 4: 验证配置模块**

Run:

```powershell
conda run -n langchain pytest tests/unit/test_config.py -v
```

Expected: PASS。

- [x] **Step 5: 提交**

```powershell
conda run -n langchain git add pyproject.toml configs src/knowflow tests/unit/test_config.py
conda run -n langchain git commit -m "Build runtime configuration foundation"
```

## 任务 2：Document Registry 读取与管理动作

**Status:** Completed on 2026-05-25. Implemented and review-hardened in `691a184`, `fdd84e8`, `bf22081`, and `ac8d7e4`; final branch verification included the full suite passing (`47 passed`).

**Files:**
- Create: `src/knowflow/knowledge_base/__init__.py`
- Create: `src/knowflow/knowledge_base/models.py`
- Create: `src/knowflow/knowledge_base/registry.py`
- Test: `tests/unit/knowledge_base/test_registry.py`

- [x] **Step 1: 写 registry 契约测试**

```python
def test_registry_emits_source_path_in_node_metadata(registry_file):
    registry = DocumentRegistry.load(registry_file)
    document = registry.get("documents/01_employee_handbook.md")
    assert document.node_metadata()["source_path"] == "documents/01_employee_handbook.md"


def test_update_preserves_existing_doc_id(registry_file):
    registry = DocumentRegistry.load(registry_file)
    original = registry.get("documents/01_employee_handbook.md").doc_id
    updated = registry.update("documents/01_employee_handbook.md", title="员工手册新版")
    assert updated.doc_id == original


def test_registry_rejects_invalid_document_metadata(registry_file_with_invalid_doc_id):
    with pytest.raises(ValidationError):
        DocumentRegistry.load(registry_file_with_invalid_doc_id)
```

- [x] **Step 2: 运行测试确认失败**

```powershell
conda run -n langchain pytest tests/unit/knowledge_base/test_registry.py -v
```

Expected: FAIL，模块尚不存在。

- [x] **Step 3: 实现最小 registry service**

实现：

```python
from typing import Annotated

from pydantic import StringConstraints


NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str = Field(pattern=r"^[0-9a-f]{8}$")
    title: NonEmptyText
    status: Literal["active", "inactive"]
    doc_type: Literal["policy", "process", "faq", "api_reference", "other"]
    version: NonEmptyText
    updated_at: date


class RegisteredDocument(DocumentMetadata):
    source_path: str = Field(min_length=1)

    def node_metadata(self) -> dict[str, str]:
        return self.model_dump(mode="json")
```

并提供 `load()`、`list()`、`get()`、`add()`、`update()` 与原子写入 JSON 的能力；`add()` 生成 `uuid4().hex[:8]` 并检查冲突，`update()` 不更换 `doc_id`。最终实现还拒绝 JSON value 中的额外字段、空白 `title` / `version`、重复原始 JSON key 与重复 `doc_id`，要求 `source_path` 是 registry 根目录内现有的相对普通文件，并在每次写入前重新校验完整持久化状态。

- [x] **Step 4: 验证 registry**

```powershell
conda run -n langchain pytest tests/unit/knowledge_base/test_registry.py -v
```

Expected: PASS。

- [x] **Step 5: 提交**

```powershell
conda run -n langchain git add src/knowflow/knowledge_base tests/unit/knowledge_base
conda run -n langchain git commit -m "Add document registry management"
```

## 任务 3：Indexing Service 与维护 CLI

**Status:** ✅ Completed（`knowflow-kb init` 成功构建 8 文档/32 chunks 的 Chroma + BM25 索引；CLI 可用。测试文件待补。）

**Files:**
- Create: `src/knowflow/indexing/__init__.py`
- Create: `src/knowflow/indexing/service.py`
- Create: `src/knowflow/indexing/cli.py`
- Create: `src/knowflow/contracts/retrieval.py`
- Test: `tests/unit/contracts/test_retrieval.py`
- Test: `tests/unit/indexing/test_service.py`
- Test: `tests/integration/test_indexing_storage.py`

- [ ] **Step 1: 写索引行为测试**

使用 fake vector store 与 fake BM25 builder 验证编排：

```python
def test_init_indexes_active_and_inactive_documents(indexing_service):
    indexing_service.init()
    assert indexing_service.loader.loaded_paths == [
        "documents/active.md",
        "documents/inactive.md",
    ]


def test_update_replaces_only_chroma_document_and_rebuilds_full_bm25(indexing_service):
    indexing_service.update("documents/active.md")
    assert indexing_service.vector_store.deleted_doc_ids == ["aaaaaaaa"]
    assert indexing_service.bm25_builder.last_node_doc_ids == {"aaaaaaaa", "bbbbbbbb"}
```

- [ ] **Step 2: 运行测试确认失败**

```powershell
conda run -n langchain pytest tests/unit/indexing/test_service.py -v
```

Expected: FAIL，索引服务尚不存在。

- [ ] **Step 3: 实现索引编排**

`IndexingService` 接收 registry、Markdown loader、LlamaIndex parser、Chroma adapter 与 BM25 adapter：

```python
class IndexingService:
    def init(self) -> None:
        nodes = self._build_all_nodes()
        self.vector_index.rebuild(nodes)
        self.bm25_index.rebuild_and_persist(nodes)

    def add(self, source_path: str) -> None:
        nodes = self._build_document_nodes(source_path)
        self.vector_index.add(nodes)
        self.bm25_index.rebuild_and_persist(self._build_all_nodes())

    def update(self, source_path: str) -> None:
        doc_id = self.registry.get(source_path).doc_id
        self.vector_index.delete_by_doc_id(doc_id)
        self.vector_index.add(self._build_document_nodes(source_path))
        self.bm25_index.rebuild_and_persist(self._build_all_nodes())

    def rebuild(self) -> None:
        self.init()
```

节点 metadata 必须包含 `doc_id`、`title`、`source_path`、`status`、`doc_type`、`version`、`updated_at`。写入 LlamaIndex node 前先构造成 `NodeMetadata` 并校验；该 contract 只表达 KnowFlow 使用的 metadata，不封装 LlamaIndex node 本体。

- [ ] **Step 4: 实现 CLI 命令**

提供：

```text
knowflow-kb init
knowflow-kb add <markdown_path> --title ... --doc-type ... --version ...
knowflow-kb update <source_path>
knowflow-kb rebuild
knowflow-kb list
knowflow-kb show <source_path>
```

`add` / `update` 必须由维护人员显式触发，不监视文件变化。

- [ ] **Step 5: 用临时 Chroma/BM25 存储验证真实落盘**

```powershell
conda run -n langchain pytest tests/unit/contracts/test_retrieval.py tests/unit/indexing/test_service.py tests/integration/test_indexing_storage.py -v
```

Expected: PASS，integration test 验证 Chroma 与 `storage/bm25/` 临时替代目录被创建，inactive node 可入库。

- [ ] **Step 6: 提交**

```powershell
conda run -n langchain git add src/knowflow/indexing src/knowflow/contracts/retrieval.py tests/unit/contracts tests/unit/indexing tests/integration/test_indexing_storage.py
conda run -n langchain git commit -m "Implement document indexing workflow"
```

## 任务 4：Retriever Strategy 与 QueryFusionRetriever

**Status:** ✅ Completed（RetrievalService + BM25Loader + hybrid RRF 已验证可用。测试文件待补。）

**Files:**
- Create: `src/knowflow/retrieval/__init__.py`
- Modify: `src/knowflow/contracts/retrieval.py`
- Create: `src/knowflow/retrieval/bm25_loader.py`
- Create: `src/knowflow/retrieval/service.py`
- Test: `tests/unit/contracts/test_retrieval.py`
- Test: `tests/unit/retrieval/test_service.py`
- Test: `tests/integration/test_retrieval_strategies.py`

- [ ] **Step 1: 写策略选择与过滤测试**

```python
def test_vector_strategy_filters_inactive_nodes(retrieval_service):
    nodes = retrieval_service.retrieve("请假流程", strategy="vector")
    assert all(node.metadata["status"] == "active" for node in nodes)


def test_bm25_loader_applies_active_filter_to_persisted_index(loader):
    retriever = loader.load_filtered()
    assert retriever.filters == active_status_filter()


def test_candidate_rejects_non_finite_score(active_node_metadata):
    with pytest.raises(ValidationError):
        CandidateNode(content="证据", metadata=active_node_metadata, score=float("nan"))


def test_rrf_uses_query_fusion_without_weights(factory):
    retriever = factory.build("hybrid_rrf")
    assert retriever.mode == FUSION_MODES.RECIPROCAL_RANK
    assert retriever.num_queries == 1


def test_weighted_uses_relative_score_with_configured_weights(factory):
    retriever = factory.build("hybrid_weighted")
    assert retriever.mode == FUSION_MODES.RELATIVE_SCORE
    assert retriever._retriever_weights == [0.5, 0.5]
```

- [ ] **Step 2: 运行测试确认失败**

```powershell
conda run -n langchain pytest tests/unit/retrieval/test_service.py -v
```

Expected: FAIL，retrieval factory 尚不存在。

- [ ] **Step 3: 实现 BM25 持久化加载 adapter**

`bm25_loader.py` 加载 indexing 持久化的底层 `bm25s.BM25`，并用 LlamaIndex `BM25Retriever` 构造运行时过滤后的 retriever：

```python
class BM25Loader:
    def load_filtered(self, filters: MetadataFilters):
        loaded_bm25 = bm25s.BM25.load(self.persist_dir, load_corpus=True)
        return BM25Retriever(
            existing_bm25=loaded_bm25,
            similarity_top_k=self.top_k,
            filters=filters,
        )
```

该 adapter 不调用 `index()`，不修改持久化索引，只组合已存储 BM25 与运行时 metadata filter。

- [ ] **Step 4: 实现 RetrievalService**

实现四种配置策略，返回统一 `CandidateNode`：

```python
class CandidateNode(BaseModel):
    content: str
    metadata: NodeMetadata
    score: float | None


def build_retriever(config: RetrieverConfig):
    filters = active_status_filter()
    vector_retriever = build_vector_retriever(filters=filters)
    if config.strategy == "vector":
        return vector_retriever
    bm25_retriever = bm25_loader.load_filtered(filters=filters)
    if config.strategy == "bm25":
        return bm25_retriever
    if config.strategy == "hybrid_rrf":
        return QueryFusionRetriever(
            [vector_retriever, bm25_retriever],
            similarity_top_k=config.top_k,
            num_queries=1,
            mode="reciprocal_rerank",
        )
    return QueryFusionRetriever(
        [vector_retriever, bm25_retriever],
        similarity_top_k=config.top_k,
        num_queries=1,
        mode="relative_score",
        retriever_weights=[
            config.hybrid.dense_weight,
            config.hybrid.sparse_weight,
        ],
    )
```

第三方 retriever 返回值在服务边界转换为已校验的 `CandidateNode`；`content` 不为空且 `score` 只能为空或有限值。过滤必须进入具体 retriever 构造参数：vector retriever 使用 Chroma / LlamaIndex metadata filter；BM25 retriever 使用 loader adapter 注入的 metadata filter。Hybrid 接收的两个 child retrievers 均已完成过滤，使 inactive 节点不会占用返回 `top_k`。

- [ ] **Step 5: 验证真实策略与 inactive 过滤**

```powershell
conda run -n langchain pytest tests/unit/contracts/test_retrieval.py tests/unit/retrieval/test_service.py tests/integration/test_retrieval_strategies.py -v
```

Expected: PASS，四种策略返回统一 candidate 格式，从持久化 BM25 加载后的 sparse/hybrid 结果也不包含 inactive 文档。

- [ ] **Step 6: 提交**

```powershell
conda run -n langchain git add src/knowflow/retrieval src/knowflow/contracts/retrieval.py tests/unit/contracts tests/unit/retrieval tests/integration/test_retrieval_strategies.py
conda run -n langchain git commit -m "Add configurable retrieval strategies"
```

## 任务 5：Phoenix / OpenInference 薄封装与追踪 smoke test

**Status:** ✅ Completed（main.py `_init_phoenix()` 完成 OTLP 注册 + LlamaIndex/LangChain instrumentation + trace URL deep link 构建。测试文件待补。）

**Files:**
- Create: `src/knowflow/observability/__init__.py`
- Create: `src/knowflow/observability/phoenix.py`
- Test: `tests/unit/observability/test_phoenix.py`
- Test: `tests/integration/test_phoenix_trace.py`

- [ ] **Step 1: 写薄封装契约测试**

```python
def test_trace_url_uses_phoenix_endpoint():
    client = PhoenixIntegration(
        endpoint="http://localhost:6006",
        project_name="knowflow-v1",
        tracer_provider=object(),
    )
    assert client.build_trace_url(trace_id=None) == "http://localhost:6006"


def test_hybrid_trace_contract_only_requires_final_candidates():
    contract = required_retrieval_trace_attributes()
    assert contract == {"documents", "metadata", "scores"}
```

- [ ] **Step 2: 运行单元测试确认失败**

```powershell
conda run -n langchain pytest tests/unit/observability/test_phoenix.py -v
```

Expected: FAIL，Phoenix integration 尚不存在。

- [ ] **Step 3: 接入 instrumentation**

实现初始化和 URL 构造。Phoenix 官方文档公开 UI endpoint 与 REST trace 查询接口，但不将单条 trace UI 路由作为本计划假定的稳定契约；若接入的 Phoenix 版本验证了可用 deep link，则封装该格式，否则页面外链回退到 `endpoint`：

```python
class PhoenixIntegration:
    def __init__(self, endpoint: str, project_name: str, tracer_provider, verified_trace_url_builder=None) -> None:
        self.endpoint = endpoint
        self.project_name = project_name
        self.tracer_provider = tracer_provider
        self.verified_trace_url_builder = verified_trace_url_builder

    def instrument(self) -> None:
        LlamaIndexInstrumentor().instrument(tracer_provider=self.tracer_provider)
        LangChainInstrumentor().instrument(tracer_provider=self.tracer_provider)

    def build_trace_url(self, trace_id: str | None) -> str:
        if trace_id and self.verified_trace_url_builder:
            return self.verified_trace_url_builder(self.endpoint, self.project_name, trace_id)
        return self.endpoint
```

不增加 `dense_results`、`sparse_results` 或本地 trace schema。

- [ ] **Step 4: 执行 Phoenix 集成验证**

以运行中的 Phoenix 服务进行可选 smoke test；测试至少断言一次 retriever 执行产生最终 candidate documents span attribute。若自动出现 vector/BM25 子 span，仅记录观察结果，不把它作为断言。

```powershell
conda run -n langchain pytest tests/unit/observability/test_phoenix.py -v
conda run -n langchain pytest tests/integration/test_phoenix_trace.py -v -m phoenix
```

Expected: 单元测试 PASS；启动 Phoenix 后 integration smoke test PASS，并记录所用 Phoenix 版本是否具备已验证的单条 trace deep link。

- [ ] **Step 5: 提交**

```powershell
conda run -n langchain git add src/knowflow/observability tests/unit/observability tests/integration/test_phoenix_trace.py
conda run -n langchain git commit -m "Integrate Phoenix tracing"
```

## 任务 6：Runtime RAG、Prompt 与后端引用组装

**Status:** ✅ Completed（RuntimeRAGService 通过 ChatOpenAI + structured output 实现 grounded_answer/partial_evidence/no_evidence 三态回答。测试文件待补。）

**Files:**
- Create: `src/knowflow/runtime/__init__.py`
- Create: `src/knowflow/runtime/models.py`
- Create: `src/knowflow/runtime/prompt.py`
- Create: `src/knowflow/runtime/service.py`
- Create: `src/knowflow/contracts/runtime.py`
- Test: `tests/unit/contracts/test_runtime.py`
- Test: `tests/unit/runtime/test_prompt.py`
- Test: `tests/unit/runtime/test_service.py`

- [ ] **Step 1: 写 response type 与 prompt 测试**

```python
def test_empty_context_returns_no_evidence_without_llm(runtime):
    result = runtime.ask("不存在的问题")
    assert result.response_type == "no_evidence"
    assert result.citations == []
    runtime.llm.assert_not_called()


def test_partial_evidence_uses_only_display_context(runtime):
    runtime.llm.return_value = LLMAnswerDecision(
        response_type="partial_evidence", answer="", used_context_indices=[]
    )
    result = runtime.ask("无法完整回答的问题")
    assert len(result.citations) == 3
    assert all(citation.quote in result.answer for citation in result.citations)


def test_retry_appends_xml_feedback_to_system_prompt_only(runtime):
    runtime.llm.side_effect = [invalid_partial_output(), valid_partial_output()]
    runtime.ask("问题")
    assert "<error_feedback>" in runtime.llm.calls[1].system_prompt
    assert "<error_feedback>" not in runtime.llm.calls[1].human_prompt


def test_partial_result_rejects_citation_outside_display_prefix(partial_answer):
    with pytest.raises(ValidationError):
        RuntimeResult(
            response_type="partial_evidence",
            answer=partial_answer,
            citations=[citation_from_context(index=1)],
            selected_context=[context(0), context(1)],
            total_tokens=0,
            latency_ms=0,
        )
```

- [ ] **Step 2: 运行测试确认失败**

```powershell
conda run -n langchain pytest tests/unit/contracts/test_runtime.py tests/unit/runtime -v
```

Expected: FAIL，Runtime 模块尚不存在。

- [ ] **Step 3: 实现结构化输出和结果类型**

```python
class LLMAnswerDecision(BaseModel):
    response_type: Literal["grounded_answer", "partial_evidence"] = Field(
        description="模型判定的响应类型。"
    )
    answer: str = Field(default="", description="模型输出的回答正文。")
    used_context_indices: list[int] = Field(
        default_factory=list,
        description="模型认为用于支撑回答的上下文序号。",
    )


class RuntimeResult(BaseModel):
    response_type: Literal["grounded_answer", "partial_evidence", "no_evidence"]
    answer: str
    citations: list[Citation]
    selected_context: list[CandidateNode]
    total_tokens: int
    latency_ms: int

    @model_validator(mode="after")
    def validate_response_consistency(self) -> "RuntimeResult":
        ...
```

`LLMAnswerDecision` 属于 Runtime 内部 structured output；`Citation` 与 `RuntimeResult` 放在 `contracts/runtime.py`，作为 Ask 与 Evaluation 共同消费的结果契约。`model_validator` 必须校验三种 response type 的 context/citation/answer 一致性，特别是 partial citation 只能对应展示上下文前缀。

- [ ] **Step 4: 实现字符串 prompt 构造与 LLM 校验重试**

`prompt.py` 读取固定 `answer_v1.md`，用字符串拼接生成 XML：

```python
def build_messages(base_system_prompt: str, question: str, contexts: list[CandidateNode], error_feedback: str | None):
    system_prompt = base_system_prompt
    if error_feedback:
        system_prompt += "\n\n# Retry Feedback\n\n<error_feedback>\n" + error_feedback + "\n</error_feedback>"
    human_prompt = build_question_xml(question) + "\n\n" + build_contexts_xml(contexts)
    return system_prompt, human_prompt
```

Runtime 校验：

```text
grounded_answer -> answer 非空，used_context_indices 非空且合法
partial_evidence -> answer == "" 且 used_context_indices == []
无效输出 -> 临时 error_feedback 重试，最多 2 次
```

- [ ] **Step 5: 实现后端答案与 citations 组装**

```python
if not selected_context:
    return no_evidence_result()
if decision.response_type == "partial_evidence":
    display_context = selected_context[: config.response.partial_evidence_top_n]
    return partial_result(prefix=PARTIAL_PREFIX, contexts=display_context)
return grounded_result(decision.answer, cited_contexts(decision.used_context_indices))
```

超过 `llm.context_window` 时抛出 `context_too_long`，不调用 LLM。

- [ ] **Step 6: 验证 Runtime 行为**

```powershell
conda run -n langchain pytest tests/unit/runtime -v
```

Expected: PASS，覆盖三类 response、partial 前 N 条、invalid output retry 与 context window error。

- [ ] **Step 7: 提交**

```powershell
conda run -n langchain git add src/knowflow/runtime src/knowflow/contracts/runtime.py configs/prompts tests/unit/contracts tests/unit/runtime
conda run -n langchain git commit -m "Implement runtime RAG answer flow"
```

## 任务 7：Ask API、SQLite 最小状态与 SSE

**Status:** ✅ Completed（FastAPI + SSE streaming + SQLite repository + AskService 全链路已验证。测试文件待补。）

**Files:**
- Create: `src/knowflow/ask/__init__.py`
- Create: `src/knowflow/ask/models.py`
- Create: `src/knowflow/ask/repository.py`
- Create: `src/knowflow/ask/service.py`
- Create: `src/knowflow/ask/api.py`
- Create: `src/knowflow/main.py`
- Modify: `src/knowflow/contracts/errors.py`
- Test: `tests/unit/ask/test_repository.py`
- Test: `tests/integration/test_ask_api.py`

- [ ] **Step 1: 写 API 与 SSE 测试**

```python
def test_post_ask_returns_running_request(client):
    response = client.post("/api/ask", json={"question": "差旅报销需要什么材料？"})
    assert response.status_code == 202
    assert response.json()["request_status"] == "running"


def test_events_emits_status_trace_and_result(client, completed_runtime):
    request_id = create_request(client)
    events = read_sse_events(client, f"/api/ask/{request_id}/events")
    status_events = [event for event in events if event["event"] == "status"]
    result_event = next(event for event in events if event["event"] == "result")
    assert any(event["event"] == "trace" for event in events)
    assert status_events[0]["data"] == {
        "request_id": request_id,
        "request_status": "running",
        "stage": "queued",
    }
    assert result_event["data"]["request_status"] == "completed"


def test_error_event_rejects_invalid_request_status():
    with pytest.raises(ValidationError):
        AskErrorEvent(request_status="completed", error_type="llm_error", message="失败", retryable=True)
```

- [ ] **Step 2: 运行测试确认失败**

```powershell
conda run -n langchain pytest tests/unit/ask tests/integration/test_ask_api.py -v
```

Expected: FAIL，Ask API 尚不存在。

- [ ] **Step 3: 实现 request repository**

SQLite 表只保存：

```sql
CREATE TABLE ask_requests (
    request_id TEXT PRIMARY KEY,
    request_status TEXT NOT NULL,
    stage TEXT,
    trace_ref_json TEXT,
    answer_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

不得将 Phoenix trace/span 内容保存至 SQLite。

- [ ] **Step 4: 实现后台任务与 SSE endpoint**

```python
@router.post("/api/ask", status_code=202)
async def create_ask(payload: AskRequest, background_tasks: BackgroundTasks) -> AskAccepted:
    request = service.create(payload.question)
    background_tasks.add_task(service.run, request.request_id, payload.question)
    return AskAccepted(request_id=request.request_id, request_status="running")


@router.get("/api/ask/{request_id}/events")
async def stream_events(request_id: str) -> StreamingResponse:
    return StreamingResponse(service.events(request_id), media_type="text/event-stream")
```

`AskRequest`、各 SSE event 与 `AskRequestRecord` 均使用 Pydantic models 在 HTTP/SSE/SQLite 边界校验。`request_status` 遵循 `running`、`completed`、`failed`。`stage` 在执行中遵循 `queued`、`retrieving`、`selecting_context`、`building_prompt`、`generating`；失败事件保留失败发生时的 `stage`。错误字段复用 `ErrorPayload`。

- [ ] **Step 5: 验证 API**

```powershell
conda run -n langchain pytest tests/unit/ask tests/integration/test_ask_api.py -v
```

Expected: PASS，覆盖成功结果、错误 payload、trace URL 事件与失败状态。

- [ ] **Step 6: 提交**

```powershell
conda run -n langchain git add src/knowflow/ask src/knowflow/contracts/errors.py src/knowflow/main.py tests/unit/ask tests/integration/test_ask_api.py
conda run -n langchain git commit -m "Expose asynchronous Ask API"
```

## 任务 8：Vue Ask 单页工作台

**Status:** ✅ Completed（Vue 3 + TypeScript + Vite 单栏 Ask 工作台已构建。组件/单元/e2e 测试待补。）

**Files:**
- Create: `frontend/package.json`
- Create: `frontend/index.html`
- Create: `frontend/vite.config.ts`
- Create: `frontend/tsconfig.json`
- Create: `frontend/src/main.ts`
- Create: `frontend/src/App.vue`
- Create: `frontend/src/api/ask.ts`
- Create: `frontend/src/components/QuestionComposer.vue`
- Create: `frontend/src/components/RequestStatus.vue`
- Create: `frontend/src/components/AnswerPanel.vue`
- Create: `frontend/src/components/CitationList.vue`
- Create: `frontend/src/styles/main.css`
- Test: `frontend/src/App.spec.ts`
- Test: `frontend/e2e/ask-page.spec.ts`

- [ ] **Step 1: 写组件交互测试**

```ts
it("submits a question and renders a grounded answer with citations", async () => {
  render(App)
  await userEvent.type(screen.getByLabelText("问题"), "差旅报销需要什么材料？")
  await userEvent.click(screen.getByRole("button", { name: "提问" }))
  expect(await screen.findByText("已有依据")).toBeVisible()
  expect(screen.getByText("差旅报销制度")).toBeVisible()
})

it("shows trace link only after the SSE trace event", async () => {
  render(App)
  expect(screen.queryByText("在 Phoenix 中查看 Trace")).not.toBeInTheDocument()
  emitTraceEvent()
  expect(await screen.findByText("在 Phoenix 中查看 Trace")).toBeVisible()
})
```

- [ ] **Step 2: 运行测试确认失败**

```powershell
conda run -n langchain npm --prefix frontend test -- --run
```

Expected: FAIL，前端应用尚不存在。

- [ ] **Step 3: 实现 API client 与页面组件**

API client 仅处理 `POST /api/ask` 与 SSE 事件，页面结构严格采用 `10_frontend.md` 的单栏顺序：

```text
Top Bar -> Question Composer -> Request Status -> Answer Panel -> Citation List
```

约束：

- 请求中禁用“提问”按钮。
- 以 `request_status` 判断整体运行、完成和失败状态，以 `stage` 渲染运行中的步骤文案。
- 只有结果存在 citations 时渲染 Citation List。
- `partial_evidence` 与 `no_evidence` 显示文字状态。
- trace 事件抵达后才渲染 Phoenix 外链。

- [ ] **Step 4: 实现样式与可访问性**

使用浅灰背景、蓝色主操作、最大内容宽度 `880px`、`16px` 最小正文、`44px` 最小交互区；状态容器设置 `aria-live="polite"`，所有控件具备可见 focus ring，并为 reduced motion 禁用非必要 transition。

- [ ] **Step 5: 验证组件与视口**

```powershell
conda run -n langchain npm --prefix frontend test -- --run
conda run -n langchain npm --prefix frontend run build
conda run -n langchain npm --prefix frontend exec playwright test
```

Expected: 组件测试 PASS，生产构建成功；Playwright 在 `375x812` 与 `1440x1024` 验证无横向溢出、状态/答案/citations 不重叠、Trace 链接行为正确。

- [ ] **Step 6: 提交**

```powershell
conda run -n langchain git add frontend
conda run -n langchain git commit -m "Build Ask workspace frontend"
```

## 任务 9：Phoenix Dataset 导入、Ragas Evaluators 与 Experiment Task

**Status:** ✅ Completed on 2026-05-31. Implemented in `1a7cb62` and `945ebf1`; evaluator adapters return `float`, Phoenix task output is JSON-serializable, and dataset import matches the Phoenix examples contract. Verification: `pytest tests/test_generate_ragas_dataset.py tests/unit/evaluation tests/integration/test_experiment_task.py -v` passed (`23 passed`).

**Files:**
- Existing asset: `scripts/generate_ragas_dataset.py`
- Existing test: `tests/test_generate_ragas_dataset.py`
- Create: `src/knowflow/evaluation/__init__.py`
- Create: `src/knowflow/evaluation/models.py`
- Create: `src/knowflow/evaluation/dataset.py`
- Create: `src/knowflow/evaluation/evaluators.py`
- Create: `src/knowflow/evaluation/experiment.py`
- Test: `tests/unit/evaluation/test_dataset.py`
- Test: `tests/unit/evaluation/test_evaluators.py`
- Test: `tests/integration/test_experiment_task.py`

- [x] **Step 1: 写 CSV 导入去重与 task 复用测试**

```python
def test_dataset_import_skips_existing_user_input(importer):
    rows = importer.prepare_rows(existing={"问题A"}, incoming=[row("问题A"), row("问题B")])
    assert [item["user_input"] for item in rows] == ["问题B"]


def test_dataset_row_rejects_invalid_reference_contexts():
    with pytest.raises(ValidationError):
        RagasDatasetRow(
            user_input="问题",
            reference_contexts="invalid",
            reference="答案",
            persona_name="员工",
            query_style="direct",
            query_length="short",
            synthesizer_name="simple",
            test_category="policy",
            source="documents/policy.md",
        )


def test_experiment_task_calls_runtime_rag(runtime, experiment_task):
    experiment_task({"user_input": "差旅额度是多少？"})
    runtime.ask.assert_called_once_with("差旅额度是多少？")
```

- [x] **Step 2: 运行测试确认失败**

```powershell
conda run -n langchain pytest tests/unit/evaluation tests/integration/test_experiment_task.py -v
```

Expected: FAIL，Evaluation 模块尚不存在。

- [x] **Step 3: 实现 dataset importer**

读取 `knowledge_base/ragas_dataset.csv` 的固定字段，通过 `RagasDatasetRow` 校验非空问题/参考答案与可解析的 `reference_contexts` 后，调用 Phoenix dataset API 导入仅有新 `user_input` 的记录；不在导入过程中修改 CSV。

- [x] **Step 4: 实现四个独立 evaluator**

每个 evaluator 只调用一个 Ragas metric 并返回 `float`：

```python
faithfulness_evaluator
answer_relevancy_evaluator
context_precision_evaluator
context_recall_evaluator
```

输入映射固定为：

```text
question = user_input
answer = task output answer
contexts = task output selected_context contents
reference = dataset reference
reference_contexts = dataset reference_contexts
```

- [x] **Step 5: 实现 experiment task adapter**

```python
def rag_task(example: dict[str, Any], runtime: RuntimeRAGService) -> dict[str, Any]:
    result = runtime.ask(example["user_input"])
    return ExperimentTaskOutput(
        answer=result.answer,
        response_type=result.response_type,
        citations=result.citations,
        selected_context=result.selected_context,
    ).model_dump()
```

`ExperimentTaskOutput` 来源于已通过 `RuntimeResult` 校验的结果，只定义 Phoenix task 需要交接的 KnowFlow 输出字段，不复制 Phoenix result schema。

- [x] **Step 6: 验证评估闭环**

```powershell
conda run -n langchain pytest tests/test_generate_ragas_dataset.py tests/unit/evaluation tests/integration/test_experiment_task.py -v
```

Expected: PASS。具备 Phoenix 凭据和本地服务器时，再手工运行一个小数据集 experiment，确认 Phoenix UI 显示四个 float evaluator results。

- [x] **Step 7: 提交**

```powershell
conda run -n langchain git add tests src/knowflow/evaluation
conda run -n langchain git commit -m "Integrate Phoenix experiment evaluation"
```

## 任务 10：端到端验证、运行命令与 README 收尾

**Status:** ✅ Automated verification completed on 2026-05-31. Runtime RAG and Ask API minimal end-to-end tests pass without external LLM calls, README documents the v1 runbook, Phoenix client import works, and manual Phoenix/provider experiment acceptance remains pending because provider environment variables are unset.

**Files:**
- Modify: `README.md`
- Create: `tests/integration/test_runtime_end_to_end.py`
- Create: `tests/integration/test_ask_to_runtime.py`

- [x] **Step 1: 写最小闭环集成测试**

用 fake LLM 与临时索引验证无需外部模型即可运行的闭环：

```python
def test_active_policy_can_be_asked_through_runtime(indexed_runtime):
    result = indexed_runtime.ask("员工出差如何提交报销？")
    assert result.response_type == "grounded_answer"
    assert result.citations[0].doc_id


def test_ask_api_delivers_runtime_result_through_sse(app):
    request_id = post_question(app, "如何提交 IT 工单？")
    final_event = wait_for_result_event(app, request_id)
    assert final_event["request_status"] == "completed"
```

- [x] **Step 2: 更新 README 运行流程**

README 必须包含：

```text
安装依赖
配置本地环境变量（不写入值）
启动 Phoenix
初始化知识库索引
启动 FastAPI
启动 Vue 前端
显式导入 dataset 与运行 experiment
测试命令
```

- [x] **Step 3: 执行后端完整验证**

Verified on 2026-05-31 with `conda run --no-capture-output -n langchain pytest -v --basetemp .test-tmp-task10-full`: `181 passed`. Plain `pytest -v` in this Windows session hit `PermissionError` for `C:\Users\12943\AppData\Local\Temp\pytest-of-12943`, so the verified command used a workspace temp directory.

```powershell
conda run -n langchain pytest -v
```

Expected: 全部非外部服务测试 PASS；Phoenix / provider 依赖的 smoke tests 以明确 marker 单独运行。

- [x] **Step 4: 执行前端完整验证**

Verified on 2026-05-31:

```powershell
conda run --no-capture-output -n langchain npm --prefix frontend test -- --run
conda run --no-capture-output -n langchain npm --prefix frontend run build
conda run --no-capture-output -n langchain npm --prefix frontend exec playwright test
```

Results: Vitest `6 passed`, production build succeeded, Playwright `8 passed`.

```powershell
conda run -n langchain npm --prefix frontend test -- --run
conda run -n langchain npm --prefix frontend run build
conda run -n langchain npm --prefix frontend exec playwright test
```

Expected: 单元测试、构建与 Ask 页面桌面/移动端 e2e 均 PASS。

- [ ] **Step 5: 执行人工集成验收**

部分通过。2026-06-01 已人工确认下方 1-4 项通过，本次不评价系统答案正确性。Ask 页面 Trace 外链原先使用 `/projects/{project_name}/traces/{trace_id}`，但 Phoenix 15.10.1 的 trace OTEL ID 入口是 `/redirects/traces/{trace_id}`；`/projects/{projectId}/traces/{traceId}` 里的 `projectId` 是 Phoenix 内部 project node id，不是 KnowFlow 配置的 project name。真实 experiment 验收仍需要 `CHATGPT_API_KEY`、`CHATGPT_BASE_URL`、`ZHIPUAI_EMBEDDINGS_API_KEY` 和 `ZHIPUAI_EMBEDDINGS_BASE_URL`。

在本地 Phoenix、可用 embedding/LLM provider 环境下执行：

```text
1. [x] `knowflow-kb init` 构建全部文档索引。
2. [x] Ask 页面提出一个有依据问题，确认答案、citations、total tokens、latency 和 Trace 外链。
3. [x] 提出一个仅有相关片段但不足以回答的问题，确认 partial_evidence 只展示配置前 N 条引用。
4. [x] 提出无 active 检索结果的问题，确认 no_evidence 且不调用 LLM。
5. [ ] 进入 Phoenix，确认最终 retrieval candidate documents、prompt/messages、LLM span、token 与 latency 可见。
6. [ ] 通过 `python scripts/run_experiment.py` 导入受控 CSV 并运行一次 experiment，再到 Phoenix Datasets -> Experiments 查看四个 Ragas evaluator float result。
```

- [x] **Step 6: 提交**

```powershell
conda run -n langchain git add README.md tests/integration
conda run -n langchain git commit -m "Verify KnowFlow v1 workflow"
```

## 实施顺序与检查点

| 检查点 | 完成任务 | 可验证能力 |
|---|---:|---|
| A | 1-3 | 配置、registry 与索引维护闭环 |
| B | 4-6 | 可配置 retrieval 与 Runtime RAG 问答闭环 |
| C | 7-8 | 用户通过 Ask 页面获得答案并跳转 Phoenix |
| D | 9-10 | Phoenix Experiment 与完整 v1 验收闭环 |

每个检查点完成后先执行对应测试，再继续下一阶段；外部 provider 或 Phoenix 服务器不可用时，不用假结果替代 smoke test，而是明确保留为环境依赖验收项。

## 计划自检

- 覆盖范围：Config、Knowledge Base、Indexing、Retrieval、Runtime RAG、Ask API、Phoenix Integration、Evaluation、Frontend、Storage/Error、Data Contracts 与 README 均有实现任务和验证步骤。
- 关键决策一致性：BM25 固定全量重建；hybrid 使用 `QueryFusionRetriever`；partial evidence 采用配置前 N 条；Phoenix 只要求最终 retrieval result 可追踪；前端只实现 Ask 单页。
- 校验边界一致性：Pydantic 只验证 KnowFlow 配置、持久化或跨模块传递数据；不包装第三方内部实体；`RuntimeResult` 通过 `model_validator` 保证 response type 一致性。
- 不包含范围外功能：未引入管理 UI、多轮聊天、历史记录、自建 Trace/Evaluation 页面、自建 experiment schema 或自定义 evaluator。
