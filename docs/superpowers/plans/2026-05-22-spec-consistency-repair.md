# Spec Consistency Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Repair the accepted KnowFlow v1 specs so architecture, data flow, Pydantic models, configuration, Trace, Evaluation, error handling, fallback, and out-of-scope boundaries agree before implementation starts.

**Architecture:** This is a documentation-only design repair. The source of truth remains `docs/specs/00_index.md` through `docs/specs/12_error_handling.md`; changes should clarify existing v1 behavior, not add new product scope.

**Tech Stack:** Markdown specs, FastAPI/Vue architecture descriptions, Pydantic model contracts, Ragas evaluation contracts.

---

## Assumptions

- No implementation code is changed in this plan.
- The accepted v1 product scope remains Ask + Evaluate + Optimization only.
- The repair should prefer explicit contracts over open-ended alternatives.
- Because `E:\E\projects\pycharm\KnowFlow` is not currently detected as a Git repository, verification uses file inspection commands rather than commits or git diff.

## File Structure

- Modify: `docs/specs/04_data_structures.md`
  - Owns Pydantic model contracts, Trace schema, Evaluation schema, and cross-object validation rules.
- Modify: `docs/specs/05_api_design.md`
  - Owns API lifecycle behavior, especially evaluation run creation and polling.
- Modify: `docs/specs/06_frontend_pages.md`
  - Owns frontend display requirements and should not demand fields the backend does not persist.
- Modify: `docs/specs/07_evaluation_and_pareto.md`
  - Owns exact Ragas metric input mapping.
- Modify: `docs/specs/08_configuration_management.md`
  - Owns `RunPreset`, prompt registry, Ragas config, and fallback policy config.
- Modify: `docs/specs/10_storage_persistence.md`
  - Owns persisted vs rebuildable data, index rebuild policy, and evaluation persistence lifecycle.
- Modify: `docs/specs/11_retrieval_design.md`
  - Owns retrieval query, access filtering, scoring, and retrieval Trace details.
- Modify: `docs/specs/12_error_handling.md`
  - Owns retry, repair, fallback, failure Trace, Evaluation failure, and circuit breaker rules.

## NOT In Scope

- No code implementation.
- No database, vector store, keyword index, UI component library, chart library, or LLM provider selection.
- No login, real ACL, document upload, prompt editing UI, Trace replay, failed-run auto recovery, or failed-case auto rerun.
- No backward compatibility layer for older spec versions.

## Task 1: Lock Evaluation Run Lifecycle

**Files:**
- Modify: `docs/specs/05_api_design.md`
- Modify: `docs/specs/10_storage_persistence.md`
- Modify: `docs/specs/12_error_handling.md`

- [ ] **Step 1: Choose one v1 execution model**

Use this decision: v1 uses an in-process background evaluation runner. `POST /api/evaluation-runs` validates config and dataset, persists an `EvaluationRun` with `status = running`, returns immediately, and clients poll `GET /api/evaluation-runs/{run_id}` plus case endpoints.

- [ ] **Step 2: Update API spec**

In `docs/specs/05_api_design.md`, replace the open question about sync vs background execution with explicit lifecycle rules:

```markdown
## Evaluation Run Lifecycle

v1 uses an in-process background evaluation runner.

`POST /api/evaluation-runs` must:

- Validate `dataset_id`, `config_preset_id`, requested `ragas_metrics`, prompt registry, and source data before creating the run.
- Persist an `EvaluationRun` with `status = running` and the actual `RunPreset` config snapshot.
- Return `{ "run_id": "...", "status": "running" }` immediately after the run record is created.
- Execute cases asynchronously inside the backend process.

Clients poll:

- `GET /api/evaluation-runs/{run_id}` for aggregate status and metrics.
- `GET /api/evaluation-runs/{run_id}/cases` for case progress.
- `GET /api/evaluation-runs/{run_id}/cases/{case_id}` for detailed case result.

v1 does not require a distributed task queue. If the backend process stops, unfinished runs remain `failed` or require developer cleanup; v1 does not auto-resume or auto-rerun them.
```

- [ ] **Step 3: Update storage spec**

In `docs/specs/10_storage_persistence.md`, replace the open question about background tasks with:

```markdown
- v1 uses an in-process background runner for `EvaluationRun`; no external task queue is required.
```

Also add under EvaluationRun persistence:

```markdown
EvaluationRun persistence lifecycle:

- Create `EvaluationRun` before processing cases.
- Persist the actual `RunPreset` config snapshot at creation time.
- Append or update `EvaluationCaseResult` records as cases finish.
- Mark the run `completed`, `partial_failed`, or `failed` after processing stops.
- Do not auto-resume unfinished historical runs after process restart.
```

- [ ] **Step 4: Update error handling spec**

In `docs/specs/12_error_handling.md`, under Evaluation failure rules, add:

```markdown
For the in-process background runner, a process restart or worker crash may leave a run incomplete. v1 should mark such runs `failed` on next explicit inspection or developer cleanup; it must not silently resume or overwrite historical case results.
```

- [ ] **Step 5: Verify**

Run:

```powershell
conda activate langchain
rg -n "同步执行|后台任务|in-process|background|Evaluation Run Lifecycle|auto-resume|自动恢复|自动补跑" docs/specs/05_api_design.md docs/specs/10_storage_persistence.md docs/specs/12_error_handling.md
```

Expected: no remaining open question that asks whether EvaluationRun is synchronous or background; explicit in-process background behavior appears in all three files.

## Task 2: Repair RunPreset and Index Configuration Contract

**Files:**
- Modify: `docs/specs/04_data_structures.md`
- Modify: `docs/specs/08_configuration_management.md`
- Modify: `docs/specs/10_storage_persistence.md`
- Modify: `docs/specs/11_retrieval_design.md`

- [ ] **Step 1: Add `embedding_model` to RunPreset config**

In `docs/specs/08_configuration_management.md`, add `embedding_model` to every preset example:

```yaml
    embedding_model: text-embedding-xxx
```

Place it next to `retriever_type` and `top_k`, before retrieval weights.

- [ ] **Step 2: Add RunPreset validation rule**

In `docs/specs/08_configuration_management.md`, under Run preset validation rules, add:

```markdown
- `embedding_model` 必须非空。
```

- [ ] **Step 3: Clarify EvaluationRun config snapshot**

In `docs/specs/04_data_structures.md`, ensure `EvaluationRun.config` continues to include `embedding_model`, `chunk_strategy`, retriever settings, LLM settings, fallback policy, prompt id, Ragas metrics, and scoring weights.

- [ ] **Step 4: Lock index mismatch policy**

In `docs/specs/10_storage_persistence.md`, replace “应提示重建或自动重建” with:

```markdown
- 如果索引配置与当前 run preset 不匹配，v1 应自动重建派生索引；重建失败时返回或记录明确错误，不得使用不匹配索引继续运行。
```

- [ ] **Step 5: Mirror retrieval spec**

In `docs/specs/11_retrieval_design.md`, under retrieval optimization fields, clarify that `embedding_model` comes from `RunPreset` and affects index compatibility.

- [ ] **Step 6: Verify**

Run:

```powershell
conda activate langchain
rg -n "embedding_model|提示重建或自动重建|自动重建|RunPreset|索引配置" docs/specs/04_data_structures.md docs/specs/08_configuration_management.md docs/specs/10_storage_persistence.md docs/specs/11_retrieval_design.md
```

Expected: `embedding_model` is present in RunPreset examples and validation; index mismatch has one behavior, not two alternatives.

## Task 3: Complete Pydantic and Trace Schema Boundaries

**Files:**
- Modify: `docs/specs/04_data_structures.md`
- Modify: `docs/specs/11_retrieval_design.md`

- [ ] **Step 1: Add missing model field contracts**

In `docs/specs/04_data_structures.md`, after the core validation rules, add compact field tables for:

- `RetrievalQuery`
- `RetrievalCandidate`
- `AuthorityRankingItem`
- `SelectedChunk`
- `AccessFilterTrace`
- `ContextBuildingTrace`
- `GenerationTrace`
- `Trace`

Use these required fields:

```markdown
### RetrievalQuery

| Field | Type | Required | Notes |
|---|---|---:|---|
| `type` | Literal[`original`] | yes | v1 只允许 `original`; rewrite 类型是 future-only。 |
| `text` | str | yes | 实际进入检索的查询文本。 |

### RetrievalCandidate

| Field | Type | Required | Notes |
|---|---|---:|---|
| `chunk_id` | str | yes | 候选 chunk ID。 |
| `doc_id` | str | yes | 文档 ID。 |
| `title` | str | yes | 文档标题。 |
| `section_path` | str | yes | 引用章节路径。 |
| `content_preview` | str | yes | Trace 展示用摘要，不用于 Ragas contexts。 |
| `keyword_score` | float | yes | `0.0 - 1.0`。 |
| `vector_score` | float | yes | `0.0 - 1.0`。 |
| `retrieval_score` | float | yes | `0.0 - 1.0`。 |

### SelectedChunk

| Field | Type | Required | Notes |
|---|---|---:|---|
| `chunk_id` | str | yes | 进入 prompt 的 chunk ID。 |
| `doc_id` | str | yes | 文档 ID。 |
| `title` | str | yes | 文档标题。 |
| `section_path` | str | yes | 引用章节路径。 |
| `content` | str | yes | 完整选中内容，用于 prompt 和 Ragas contexts。 |
| `final_score` | float | yes | 权威排序后的最终分。 |

### AccessFilterTrace

| Field | Type | Required | Notes |
|---|---|---:|---|
| `user_role` | str | yes | 本次请求使用的角色。 |
| `access_filter_applied` | bool | yes | 是否执行角色过滤。 |
| `filtered_out_count` | int | yes | 被过滤候选数量，不包含正文。 |
```

- [ ] **Step 2: Add Trace nesting rule**

In `docs/specs/04_data_structures.md`, update the Trace example so `retrieval` contains `access_filter`:

```json
"retrieval": {
  "queries": [],
  "access_filter": {
    "user_role": "employee",
    "access_filter_applied": true,
    "filtered_out_count": 0
  },
  "candidates": []
}
```

- [ ] **Step 3: Align retrieval spec with Trace schema**

In `docs/specs/11_retrieval_design.md`, replace the standalone access filter Trace snippet with the same nested `retrieval.access_filter` shape.

- [ ] **Step 4: Verify**

Run:

```powershell
conda activate langchain
rg -n "RetrievalQuery|RetrievalCandidate|SelectedChunk|AccessFilterTrace|access_filter|content_preview|selected_chunks.content|future-only" docs/specs/04_data_structures.md docs/specs/11_retrieval_design.md
```

Expected: model contracts and retrieval Trace shape agree.

## Task 4: Make Ragas Metric Mapping Deterministic

**Files:**
- Modify: `docs/specs/07_evaluation_and_pareto.md`
- Modify: `docs/specs/11_retrieval_design.md`

- [ ] **Step 1: Replace ambiguous retrieved_contexts mapping**

In `docs/specs/07_evaluation_and_pareto.md`, replace:

```text
retrieved_contexts -> retrieval candidates 或 selected chunks，取决于具体 Ragas metric 要求
```

with:

```text
contexts -> Trace.context_building.selected_chunks[].content
retrieved_contexts -> Trace.retrieval.candidates[].content_preview for retrieval-oriented metrics only
```

- [ ] **Step 2: Add default metric mapping table**

Add:

```markdown
默认 metric 字段映射：

| Ragas metric | `question` | `answer` | `contexts` | `reference` | `retrieved_contexts` |
|---|---|---|---|---|---|
| `faithfulness` | Golden case question | AnswerOutput.answer | selected chunk full content | not required | not used |
| `answer_relevancy` | Golden case question | AnswerOutput.answer | not required | not required | not used |
| `context_precision` | Golden case question | AnswerOutput.answer | selected chunk full content | Golden case reference | retrieval candidate previews when supported by the installed Ragas version |
| `context_recall` | Golden case question | AnswerOutput.answer | selected chunk full content | Golden case reference | not used |

If the installed Ragas version uses different parameter names, the adapter must keep this semantic mapping.
```

- [ ] **Step 3: Align retrieval spec**

In `docs/specs/11_retrieval_design.md`, under “与评估的关系”, reference the mapping table in `07_evaluation_and_pareto.md` and state that selected chunk full content is the canonical context source.

- [ ] **Step 4: Verify**

Run:

```powershell
conda activate langchain
rg -n "retrieved_contexts|默认 metric 字段映射|canonical|selected chunk full content|content_preview" docs/specs/07_evaluation_and_pareto.md docs/specs/11_retrieval_design.md
```

Expected: no ambiguous “or selected chunks, depending” wording remains.

## Task 5: Define Generation Retry, Repair, and Fallback State Machine

**Files:**
- Modify: `docs/specs/08_configuration_management.md`
- Modify: `docs/specs/12_error_handling.md`
- Modify: `docs/specs/04_data_structures.md`

- [ ] **Step 1: Add generation state machine**

In `docs/specs/12_error_handling.md`, under “模型 fallback”, add:

```markdown
Generation 调用顺序：

```text
primary LLM call
-> if structured output invalid: one schema repair call on primary model
-> if timeout/rate_limit/server_error OR repaired structured output still invalid:
     fallback LLM call
-> if fallback structured output invalid: one schema repair call on fallback model
-> if still invalid: validation_error
```

Rules:

- Transport failures use retry rules before model fallback.
- Schema repair calls are not free-form answer retries; they only transform the previous output into valid `LLMAnswerOutput`.
- `fallback_policy.max_fallback_attempts = 1` means one fallback model answer attempt, plus one schema repair call only if that fallback output is structurally invalid.
- If fallback also fails, Ask returns API error and Evaluation records a failed case.
```

- [ ] **Step 2: Add retry attempt Trace field**

In `docs/specs/04_data_structures.md`, extend `GenerationTrace` with:

```markdown
| `attempts` | list[GenerationAttempt] | yes | Primary/fallback attempts and repair calls with sanitized error summaries. |
```

Add `GenerationAttempt`:

```markdown
### GenerationAttempt

| Field | Type | Required | Notes |
|---|---|---:|---|
| `model` | str | yes | LLM model used. |
| `attempt_type` | Literal[`primary`, `primary_repair`, `fallback`, `fallback_repair`] | yes | Attempt category. |
| `status` | Literal[`succeeded`, `failed`] | yes | Attempt result. |
| `error` | ErrorInfo \| null | yes | Sanitized error when failed. |
```

- [ ] **Step 3: Align config wording**

In `docs/specs/08_configuration_management.md`, clarify that `max_fallback_attempts` does not count schema repair calls.

- [ ] **Step 4: Verify**

Run:

```powershell
conda activate langchain
rg -n "Generation 调用顺序|GenerationAttempt|max_fallback_attempts|schema repair|primary_repair|fallback_repair|structured output" docs/specs/04_data_structures.md docs/specs/08_configuration_management.md docs/specs/12_error_handling.md
```

Expected: generation failure flow has one explicit order and no unclear repair/fallback count.

## Task 6: Define Trace Creation and Failure Persistence

**Files:**
- Modify: `docs/specs/03_module_boundaries.md`
- Modify: `docs/specs/04_data_structures.md`
- Modify: `docs/specs/12_error_handling.md`

- [ ] **Step 1: Add Trace lifecycle rule**

In `docs/specs/04_data_structures.md`, under “Trace”, add:

```markdown
Trace lifecycle:

- The service layer creates `trace_id` at the start of Ask execution after API request validation succeeds.
- Each pipeline stage appends its trace section as it completes.
- A failed stage records `status = failed`, `failed_stage`, and sanitized `error`.
- If request validation fails before `trace_id` creation, API returns an error with `trace_id = null`.
- If Trace persistence itself fails, API returns `persistence_error`; the response may have `trace_id = null` if the failed Trace was not durably written.
```

- [ ] **Step 2: Update module boundary diagram**

In `docs/specs/03_module_boundaries.md`, clarify that Trace Store is used throughout the service pipeline, not only after answer generation:

```text
Ask Service Orchestrator
  -> creates trace_id
  -> Document/Index access
  -> Retriever
  -> Authority Ranker
  -> Context Builder
  -> Answer & Citation Generator
  -> Trace Store writes completed or failed Trace
```

- [ ] **Step 3: Align error handling**

In `docs/specs/12_error_handling.md`, update Trace failure rules to reference the same lifecycle and avoid implying arbitrary late creation.

- [ ] **Step 4: Verify**

Run:

```powershell
conda activate langchain
rg -n "Trace lifecycle|creates trace_id|Ask Service Orchestrator|Trace Store|trace_id = null|persistence_error" docs/specs/03_module_boundaries.md docs/specs/04_data_structures.md docs/specs/12_error_handling.md
```

Expected: Trace creation timing is consistent across module, data, and error specs.

## Task 7: Define v1 Role Registry

**Files:**
- Modify: `docs/specs/04_data_structures.md`
- Modify: `docs/specs/08_configuration_management.md`
- Modify: `docs/specs/11_retrieval_design.md`

- [ ] **Step 1: Add role registry contract**

In `docs/specs/04_data_structures.md`, under core validation rules, add:

```markdown
- v1 allowed roles are `employee`, `manager`, `finance`, `it`, `security`, and `admin`.
- `user_role` and every `access_roles` value must belong to the v1 allowed role set.
```

- [ ] **Step 2: Add config/source of truth rule**

In `docs/specs/08_configuration_management.md`, add a short section:

```markdown
## Role Registry

v1 使用固定角色集合，不提供角色配置 UI：

```text
employee
manager
finance
it
security
admin
```

Document metadata, golden cases, and API requests must use this same role set.
```

- [ ] **Step 3: Align retrieval spec**

In `docs/specs/11_retrieval_design.md`, under role access filtering, state invalid `user_role` is a validation/API error, not `no_evidence`.

- [ ] **Step 4: Verify**

Run:

```powershell
conda activate langchain
rg -n "allowed roles|Role Registry|employee|manager|finance|it|security|admin|invalid `user_role`|user_role" docs/specs/04_data_structures.md docs/specs/08_configuration_management.md docs/specs/11_retrieval_design.md
```

Expected: role validation has one fixed v1 source of truth.

## Task 8: Remove or Model Optional Latency Display

**Files:**
- Modify: `docs/specs/06_frontend_pages.md`

- [ ] **Step 1: Remove backend-unsupported latency requirement**

In `docs/specs/06_frontend_pages.md`, replace:

```markdown
- 平均延迟，如果可用
```

with:

```markdown
- 平均延迟不属于 v1 必需字段；如后端未提供，不展示该列。
```

- [ ] **Step 2: Verify**

Run:

```powershell
conda activate langchain
rg -n "平均延迟|latency|延迟" docs/specs/06_frontend_pages.md docs/specs/04_data_structures.md docs/specs/10_storage_persistence.md
```

Expected: frontend no longer requires a persisted backend latency field.

## Task 9: Keep Query Rewrite Future-Only

**Files:**
- Modify: `docs/specs/04_data_structures.md`
- Modify: `docs/specs/11_retrieval_design.md`

- [ ] **Step 1: Restrict v1 query type**

In `docs/specs/04_data_structures.md`, ensure `RetrievalQuery.type` is `Literal["original"]` for v1.

- [ ] **Step 2: Mark other query types future-only**

In `docs/specs/11_retrieval_design.md`, replace “后续可增加 `rewrite`、`keyword`、`multi_query`” with:

```markdown
`rewrite`、`keyword`、`multi_query` 等类型是 future-only，不属于 v1 model 枚举，不能在 v1 Trace 中出现。
```

- [ ] **Step 3: Verify**

Run:

```powershell
conda activate langchain
rg -n "RetrievalQuery|Literal\\[`original`\\]|rewrite|multi_query|future-only" docs/specs/04_data_structures.md docs/specs/11_retrieval_design.md
```

Expected: v1 does not accidentally include query rewrite behavior.

## Task 10: Final Consistency Review

**Files:**
- Read: `docs/specs/00_index.md`
- Read: `docs/specs/01_product_positioning.md`
- Read: `docs/specs/02_v1_scope.md`
- Read: `docs/specs/03_module_boundaries.md`
- Read: `docs/specs/04_data_structures.md`
- Read: `docs/specs/05_api_design.md`
- Read: `docs/specs/06_frontend_pages.md`
- Read: `docs/specs/07_evaluation_and_pareto.md`
- Read: `docs/specs/08_configuration_management.md`
- Read: `docs/specs/09_out_of_scope.md`
- Read: `docs/specs/10_storage_persistence.md`
- Read: `docs/specs/11_retrieval_design.md`
- Read: `docs/specs/12_error_handling.md`

- [ ] **Step 1: Run focused contradiction scan**

Run:

```powershell
conda activate langchain
rg -n "开放问题|同步执行|后台任务|提示重建或自动重建|retrieved_contexts|rewrite|multi_query|平均延迟|fallback|Trace lifecycle|Role Registry|embedding_model" docs/specs
```

Expected: remaining open questions are only technology choices, not internal behavior contradictions.

- [ ] **Step 2: Run plan-eng-review**

Use `plan-eng-review` on `docs/specs/00-12` with focus on:

- architecture consistency
- data flow
- module boundaries
- Pydantic models
- configuration
- Trace
- Evaluation
- error handling
- fallback
- out-of-scope boundaries

Expected: no P0 or P1 findings remain. P2 findings are acceptable only if they are explicitly deferred and do not block implementation.

## Self-Review

- Spec coverage: Covers all prior P1 findings and P2 findings from the first engineering review.
- Placeholder scan: No `TBD`, `TODO`, or unspecified “handle edge cases” instructions are used.
- Type consistency: Field names are consistent across tasks: `embedding_model`, `retrieval.access_filter`, `GenerationAttempt`, `Trace lifecycle`, `Role Registry`, and `RetrievalQuery.type`.

## Approval Gate

Before editing the spec files, get user approval for this plan because it changes accepted design documents and system behavior contracts.

Recommended approval wording:

```text
批准按此计划修订 docs/specs/04-08、10-12；不改代码，不扩大 v1 产品范围。
```
