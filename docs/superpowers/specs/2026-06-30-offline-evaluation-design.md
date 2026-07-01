# 离线评估体系优化设计

Status: Accepted
Last Updated: 2026-06-30
Owner: KnowFlow

## 1. 背景与动机

### 当前问题

Agentic RAG 流水线将检索-生成模式从"一次性检索"升级为"多轮 Agentic 迭代"后，旧的离线评估体系暴露出三个矛盾：

1. **输出结构不兼容**：旧流水线输出 `{answer, response_type, citations, selected_context}`，Agentic RAG 输出 `FinalAnswer {answerable, unanswerable, sources}`。不存在 `selected_context`。
2. **`retrieved_contexts` 语义坍塌**：Agentic RAG 中检索分散在多轮，中间 chunk 被 `RemoveMessage` 清除，不存在单一的"检出上下文集合"。
3. **`answer_relevancy` 指标缺陷**：该指标通过 answer 反向生成假设问题来评估相关度，不依赖 reference answer，无法衡量答案的事实正确性。

### 优化目标

- 保留旧离线评估体系（RuntimeRAG），确保双轨并存
- 新增 Agentic RAG 专用评估路径
- 统一替换 `answer_relevancy` 为 `factual_correctness(recall)`
- Agentic RAG 侧通过 `source_pool` 改造提供可评估的 contexts

---

## 2. 两套评估模式

### 模式矩阵

| 模式 | Task 管线 | Answer 来源 | Contexts 来源 |
|---|---|---|---|
| RuntimeRAG（单线检索） | `RuntimeRAGService.ask()` | `output["answer"]` | `output["selected_context"]` |
| AgenticRAG（多线推理） | `AgenticRAGService.ask()` | `output["answerable"] + "\n" + output["unanswerable"]` | `output["source_pool"]` 中提取 content 列表 |

### 指标矩阵

| 指标 | RuntimeRAG | AgenticRAG |
|---|---|---|
| `faithfulness` | ✅ | ✅ |
| `context_precision` | ✅ | ❌（Agentic RAG 中 source_pool 全为 LLM 主动引用，precision 天然接近 1.0，无区分度） |
| `context_recall` | ✅ | ✅ |
| `factual_correctness(recall)` | ✅（替代 answer_relevancy） | ✅（替代 answer_relevancy） |
| **共计** | **4** | **3** |

---

## 3. 指标详细说明

### faithfulness

测答案的 claims 是否被检索到的上下文支撑。

```
输入: answer + contexts（retrieved contexts 的 content 列表）
机制: answer 拆解为 claims → LLM NLI 判断每个 claim 是否被 contexts 支撑 → 得分
保留原因: 两个模式均需要验证"答案是否基于证据而非幻觉"
```

### context_precision

测检索到的上下文中与 reference 相关的比例。

```
输入: reference + contexts
机制: 判断每个 context 是否与 reference 相关 → precision
保留原因: 仅 RuntimeRAG 保留，衡量检索精准度
剔除原因(AgenticRAG): source_pool 中 chunk 均为 LLM 主动引用，precision 天然高，失去区分度
```

### context_recall

测检索到的上下文是否覆盖了 reference answer 需要的全部信息。

```
输入: reference + contexts
机制: reference 拆解为 claims → LLM NLI 判断每个 claim 是否被 contexts 支撑 → recall
保留原因: 两个模式均需要验证"检索是否覆盖了答案所需的所有证据"
```

### factual_correctness(recall)

测生成答案的事实声明是否覆盖了期望答案。

```
输入: answer + reference
机制: reference 拆解为 atomic claims → LLM NLI 判断每个 claim 是否被 answer 支撑 → recall
      仅检查 reference → answer 方向（recall），answer 多出的内容不扣分
配置: mode="recall"
替换原因: answer_relevancy 通过 answer 反推 question 测话题相关度，不测量事实正确性；
          factual_correctness 直接比较 answer 与 reference，更符合"与期望回答比较"的需求
```

---

## 4. 技术实现细节

### 4.1 ragas 版本

当前环境 ragas 0.4.3，`FactualCorrectness` 位于 collections 模块：

```python
from ragas.metrics.collections.factual_correctness import FactualCorrectness
```

### 4.2 API 签名差异

`FactualCorrectness`（collections v2）的调用签名与旧指标不同，需要独立适配：

```python
# 旧指标（faithfulness / context_precision / context_recall）: MetricWithLLM
metric.score(user_input=..., response=..., retrieved_contexts=...)  # → MetricResult.value

# FactualCorrectness（collections v2）: BaseMetric
metric.ascore(response="...", reference="...")   # async → MetricResult.value
metric.score(response="...", reference="...")     # sync wrapper → MetricResult.value
```

现有 `_score()` 适配函数两个分支（`hasattr(metric, "score")` / `_ascore(row=dict)`）均不匹配 `FactualCorrectness` 的签名——它没有旧式 `score(**inputs)`，`ascore` 是显式 `response`/`reference` 参数而非 `row=dict`。

`factual_correctness_evaluator` 需要独立实现，直接调用 `metric.score(response=..., reference=...)` 或 `asyncio.run(metric.ascore(response=..., reference=...))`。

### 4.3 LLM 类型要求

`FactualCorrectness` 要求 `InstructorBaseRagasLLM`：

```python
# 构造函数
FactualCorrectness(llm: InstructorBaseRagasLLM, mode="recall", beta=1.0,
                   atomicity="low", coverage="low")
```

项目已有的 `_make_ragas_llm()`（`llm_factory` + `AsyncOpenAI`）恰好产生 `InstructorBaseRagasLLM` 实例，现有 `Faithfulness` 等指标已使用此模式，无需改动。

### 4.4 evaluator 适配模式

```python
# evaluators.py 新增
def factual_correctness_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> float:
    """Score factual recall of answer against reference answer."""
    metric = metric_factory()
    try:
        return float(metric.score(
            response=output["answer"],
            reference=expected["reference"],
        ).value)
    finally:
        _close_metric_clients(metric)
```

### 4.5 contexts 提取适配

`_context_contents` 需要支持双模式：

```python
def _context_contents(output: dict[str, Any]) -> list[str]:
    # AgenticRAG 路径：sources 已为原文 content 字符串列表
    if "sources" in output and output["sources"]:
        return output["sources"]
    # RuntimeRAG 路径（现有逻辑）
    return [context["content"] for context in output["selected_context"]]
```

AgenticRAG 侧 `sources` 直接存原文 content（见第 6 节），无需二次提取 `["content"]`。

### 4.6 异步安全

`BaseMetric.score()` 内部检测当前线程是否有运行中的 event loop，有则抛异常。Phoenix 在独立线程池中运行 evaluator，不存在运行中的 loop，因此 `metric.score()` 安全可用。若未来切换执行模型，可降级为 `asyncio.run(metric.ascore(...))`。

---

## 5. source_pool 改造

### 5.1 旧结构

```python
source_pool: list[str]  # ["id_abc", "id_def"]
```

### 5.2 新结构

```python
source_pool: list[dict]  # [{"chunk_id": "id_abc", "content": "原文...", "title": "差旅制度"}, ...]
```

### 5.3 write_answer tool 改造

`write_answer` 在消费 `marker_to_chunk_id` 映射时，同步从映射中取出 chunk 的原始 content 和 doc title，与 chunk_id 一并写入 `source_pool`。

`marker_to_chunk_id` 映射结构同步扩充：

```python
# 旧
marker_to_chunk_id: dict[str, str]  # {"[c0]": "id_abc"}

# 新
marker_to_chunk_id: dict[str, dict]  # {"[c0]": {"chunk_id": "id_abc", "content": "原文...", "title": "差旅制度"}}
```

Agent 结束后，`AgenticRAGService.ask()` 从 `source_pool` 提取 content 列表，提供给评估层作为 `retrieved_contexts`。

---

## 6. FinalAnswer.sources 改造

### 6.1 改造后定义

```python
class FinalAnswer(BaseModel):
    answerable: str = Field(
        description="基于已掌握证据可以直接回答的部分。若完全无法回答，写'当前知识库无法回答此问题'"
    )
    unanswerable: str | None = Field(
        default=None,
        description="无法回答的部分及原因。若所有子问题均可回答，填 None"
    )
    sources: list[str] | None = Field(
        default=None,
        description="[强制要求] 无需填写此字段"
    )
```

### 6.2 注入流程

1. Agent 输出 FinalAnswer，sources 永远为 None（Agent 不填）
2. `AgenticRAGService.ask()` 从 `source_pool` 提取每个 chunk 的 `content`（原文）
3. 硬编码注入到 FinalAnswer.sources，sources 即为原文内容字符串列表
4. **前端负责解析和展示**：与当前 chunk 展示方式一致，前端自行提取和渲染文档标题

> 旧方案在 sources 中拼 `[文档标题] 原文引用内容`，评估侧和展示侧都不方便使用。改为存纯原文后，评估直接消费，前端自行解析。

---

## 7. 评估数据流

### RuntimeRAG 路径（不变）

```
evaluation_dataset.csv
  → RuntimeRAGService.ask(question)
    → output: {answer, response_type, citations, selected_context}
      → faithfulness(answer, selected_context contents)
      → context_precision(reference, selected_context contents)
      → context_recall(reference, selected_context contents)
      → factual_correctness(answer, reference, mode="recall")
```

### AgenticRAG 路径（新增）

```
evaluation_dataset.csv
  → AgenticRAGService.ask(question)
    → output: FinalAnswer {answerable, unanswerable}
      → answer = answerable + ("\n" + unanswerable if unanswerable else "")
      → sources = [item["content"] for item in source_pool]  ← 原文 content 列表
      → faithfulness(answer, sources)
      → context_recall(reference, sources)
      → factual_correctness(answer, reference, mode="recall")
```

---

## 8. 文件变更清单

### 修改文件

| 文件 | 变更 |
|---|---|
| `src/knowflow/agentic_rag/models.py` | KnowFlowAgentState.source_pool 和 marker_to_chunk_id 结构调整；FinalAnswer.sources 改为可选、存原文 content |
| `src/knowflow/agentic_rag/tools.py` | `_assign_markers`、`_resolve_markers`、`write_answer` 适配 dict 结构 |
| `src/knowflow/agentic_rag/service.py` | `ask()` 新增 sources 注入逻辑；KM precipitation chunk_ids 提取适配 |
| `src/knowflow/evaluation/evaluators.py` | 移除 answer_relevancy_evaluator，新增 factual_correctness_evaluator；`_context_contents` 双模式适配 |
| `src/knowflow/evaluation/models.py` | 新增 AgenticTaskOutput（仅 answer + sources 字段） |
| `src/knowflow/evaluation/experiment.py` | 新增 AgenticRAG task adapter |
| `scripts/run_experiment.py` | 新增 mode 参数 + EVALUATOR_REGISTRY；评估器调度 YAML 化 |
| `configs/config.yaml` | 新增 evaluation.evaluator_sets 配置 |
| `docs/specs/09_evaluation.md` | 同步更新指标列表和评估说明 |
| `docs/superpowers/specs/2026-06-30-agentic-rag-design.md` | 同步 source_pool 和 FinalAnswer.sources 的结构变更 |
| **前端源码** | sources 展示适配：纯原文 → 前端解析并展示标题（与 chunk 展示一致） |

### 不变文件

| 文件 | 说明 |
|---|---|
| `src/knowflow/runtime/` | 全部不变 |
| `src/knowflow/retrieval/` | 全部不变 |
| `src/knowflow/agentic_rag/middleware.py` | 不变 |
| `src/knowflow/agentic_rag/prompts.py` | 不变 |
| `src/knowflow/agentic_rag/knowledge_memory.py` | 不变 |
| `knowledge_base/evaluation_dataset.csv` | 不变（两模式共用） |

---

## 9. 评估 runner 设计

评估 runner 按 mode 参数调度：

```python
# 使用示例
runner = EvalRunner(dataset_path="knowledge_base/evaluation_dataset.csv")

# 单线检索评估（保留旧行为）
results_runtime = runner.run(mode="runtime_rag")

# 多线推理评估（新增）
results_agentic = runner.run(mode="agentic_rag")
```

runner 内部根据 mode 选择对应的 task 函数和 context 提取逻辑。

---

## 10. 验证计划

1. **RuntimeRAG 评估不受影响**：运行旧评估路径，确认 4 个指标正常产出
2. **AgenticRAG 评估正常产出**：确认 3 个指标正常产出，无报错
3. **source_pool 改造通过**：chunk 原文正确存入 source_pool，Agent 结束后可提取
4. **sources 硬编码注入**：FinalAnswer 输出后 sources 正确拼接
5. **factual_correctness 替换验证**：两种模式下 answer_relevancy 不再出现，factual_correctness 正常计算
6. **特例验证**：完全无法回答的题目，unanswerable 正确拼接进 answer，factual_correctness recall 合理低分

---

## GSTACK REVIEW REPORT

| Review | Trigger | Why | Runs | Status | Findings |
|--------|---------|-----|------|--------|----------|
| CEO Review | `/plan-ceo-review` | Scope & strategy | 0 | — | — |
| Eng Review | `/plan-eng-review` | Architecture & tests (required) | 1 | CLEAR (PLAN) | 18 issues, 0 critical gaps |
| Design Review | `/plan-design-review` | UI/UX gaps | 0 | — | — |
| Codex Review | `/codex review` | Independent 2nd opinion | 0 | — | — |
| DX Review | `/plan-devex-review` | Developer experience gaps | 0 | — | — |

**UNRESOLVED:** 0  
**VERDICT:** ENG CLEARED — ready to implement

### Review Decisions Applied

| # | Section | Decision |
|---|---------|----------|
| A1 | Architecture | ExperimentTaskOutput → 新建 AgenticTaskOutput 轻量模型 |
| A2 | Architecture | unanswerable=None → 条件拼接 |
| A3 | Architecture | sources 改为直接存原文 content，前端解析展示 |
| C1 | Code Quality | `_context_contents` 对齐 sources 重设计 |
| C2 | Code Quality | `factual_correctness_evaluator` 保持独立于 `_score()` |
| C3 | Code Quality | 评估器调度 → YAML 配置 + EVALUATOR_REGISTRY |
| T1 | Test | answer_relevancy 测试替换为 factual_correctness |
| T2 | Test | source_pool fixture 全部更新为 dict 格式 |
| T3 | Test | marker_to_chunk_id fixture 全部更新为 dict 格式 |
| T4 | Test | factual_correctness_evaluator happy + error 各 1 测试 |
| T5 | Test | `_context_contents` sources 路径直接单元测试 |
| T6 | Test | AgenticRAG task adapter 集成测试 |
| T7 | Test | `ask()` sources 注入测试 |
| T8 | Test | FinalAnswer.sources fixture 更新为原文格式 |
| T9 | Test | EVALUATOR_REGISTRY 参数化测试 |
| T10 | Test | RuntimeRAG 完整链路回归测试 |
| T11 | Test | unanswerable 边界在集成测试中覆盖 |
| T12 | Test | 空 source_pool 边界测试 |
| — | Implementation | 前端 sources 展示适配纳入范围 |
| — | Implementation | KM chunk_ids 提取适配纳入范围 |
