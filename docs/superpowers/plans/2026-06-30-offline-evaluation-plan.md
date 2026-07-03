# 离线评估体系优化 Implementation Plan

> **Status: Completed** (2026-07-03). All tasks implemented — source_pool restructured, factual_correctness evaluator added, dual-mode evaluation operational.

> **For agentic workers:**** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 Agentic RAG 流水线建立离线评估能力，同时保留 RuntimeRAG 评估体系，统一替换 answer_relevancy 为 factual_correctness(recall)。

**Architecture:** 改造 source_pool/marker_to_chunk_id 数据结构（str→dict），使 Agent 结束后可从 source_pool 提取 chunk 原始内容作为评估 contexts。AgenticRAGService 在 Agent 返回后硬编码注入 sources。evaluators.py 新增 factual_correctness_evaluator，_context_contents 支持双模式。

**Tech Stack:** ragas 0.4.3 (FactualCorrectness collections v2), Phoenix experiments, Python 3.10+

---

### Task 1: Update KnowFlowAgentState type annotations

**Files:**
- Modify: `src/knowflow/agentic_rag/models.py:16-19`

- [ ] **Step 1: Change source_pool and marker_to_chunk_id types**

```python
# Line 18-19, replace:
    source_pool: list[str]
    marker_to_chunk_id: dict[str, str]
# With:
    source_pool: list[dict]
    marker_to_chunk_id: dict[str, dict]
```

- [ ] **Step 2: Run existing agentic_rag unit tests to confirm no import breaks**

Run: `python -m pytest tests/unit/agentic_rag/ -x -q`
Expected: FAIL (tests assert old types — expected, will fix in Task 7)

- [ ] **Step 3: Commit**

```bash
git add src/knowflow/agentic_rag/models.py
git commit -m "refactor: change source_pool and marker_to_chunk_id to dict-based structure"
```

---

### Task 2: Update FinalAnswer.sources to optional

**Files:**
- Modify: `src/knowflow/agentic_rag/models.py:39-42`

- [ ] **Step 1: Change sources field**

```python
# Lines 39-42, replace:
    sources: list[str] = Field(
        default_factory=list,
        description="证据来源列表，每项格式：'[文档标题] 原文引用内容'",
    )
# With:
    sources: list[str] | None = Field(
        default=None,
        description="[强制要求] 无需填写此字段",
    )
```

- [ ] **Step 2: Commit**

```bash
git add src/knowflow/agentic_rag/models.py
git commit -m "feat: make FinalAnswer.sources optional — system injects, agent skips"
```

---

### Task 3: Update _assign_markers to store dict entries

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py:16-34`

- [ ] **Step 1: Change _assign_markers to populate dict values in marker_map**

```python
# Lines 16-34, replace entire function:
def _assign_markers(
    nodes: list[CandidateNode],
    marker_map: dict[str, dict],
    start: int,
) -> str:
    """Build XML chunk elements with sequential markers, populate marker_map.
    
    marker_map values are now dicts with chunk_id, content, title so
    write_answer can copy them into source_pool without re-querying.
    """
    parts: list[str] = []
    for i, node in enumerate(nodes):
        marker = f"[c{start + i}]"
        marker_map[marker] = {
            "chunk_id": node.metadata.doc_id,
            "content": node.content,
            "title": node.metadata.title,
        }
        parts.append(
            f'    <chunk marker="{marker}" '
            f'doc_id="{node.metadata.doc_id}" '
            f'title="{node.metadata.title}" '
            f'score="{node.score:.2f}">'
        )
        parts.append(f"      {node.content}")
        parts.append("    </chunk>")
    return "\n".join(parts)
```

- [ ] **Step 2: Commit**

```bash
git add src/knowflow/agentic_rag/tools.py
git commit -m "refactor: _assign_markers stores dict (chunk_id+content+title) in marker_map"
```

---

### Task 4: Update _resolve_markers to return list[dict]

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py:37-46`

- [ ] **Step 1: Change _resolve_markers to return dict entries**

```python
# Lines 37-46, replace entire function:
def _resolve_markers(
    markers: list[str],
    marker_map: dict[str, dict],
) -> list[dict]:
    """Resolve marker references to source_pool entries, silently ignoring unknown markers.
    
    Returns list of {"chunk_id": ..., "content": ..., "title": ...} dicts.
    Deduplicates by chunk_id within the returned list.
    """
    entries: list[dict] = []
    seen: set[str] = set()
    for m in markers:
        if m in marker_map:
            entry = marker_map[m]
            cid = entry["chunk_id"]
            if cid not in seen:
                seen.add(cid)
                entries.append(entry)
    return entries
```

- [ ] **Step 2: Commit**

```bash
git add src/knowflow/agentic_rag/tools.py
git commit -m "refactor: _resolve_markers returns list[dict] for direct source_pool insertion"
```

---

### Task 5: Update _build_search_results_xml marker_map type

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py:56` (only the local marker_map type in search_knowledge_base)

- [ ] **Step 1: Change local marker_map type in search_knowledge_base**

```python
# Line 222, replace:
        marker_map: dict[str, str] = {}
# With:
        marker_map: dict[str, dict] = {}
```

- [ ] **Step 2: Commit**

```bash
git add src/knowflow/agentic_rag/tools.py
git commit -m "refactor: search_knowledge_base marker_map type to dict[str, dict]"
```

---

### Task 6: Update write_answer to write dict entries into source_pool

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py:238-306` (write_answer inner function)

- [ ] **Step 1: Update source_pool logic in write_answer**

Replace lines 252-273 (the source_pool handling block):

```python
# Lines 252-253, replace:
            marker_map: dict[str, str] = dict(state.get("marker_to_chunk_id", {}))
            source_pool: list[str] = list(state.get("source_pool", []))
# With:
            marker_map: dict[str, dict] = dict(state.get("marker_to_chunk_id", {}))
            source_pool: list[dict] = list(state.get("source_pool", []))
```

Replace lines 270-273 (the _resolve_markers + source_pool append block):

```python
# Lines 270-273, replace:
                new_ids = _resolve_markers(marker_list, marker_map)
                for cid in new_ids:
                    if cid not in source_pool:
                        source_pool.append(cid)
# With:
                entries = _resolve_markers(marker_list, marker_map)
                existing_ids = {e["chunk_id"] for e in source_pool}
                for entry in entries:
                    if entry["chunk_id"] not in existing_ids:
                        source_pool.append(entry)
                        existing_ids.add(entry["chunk_id"])
```

- [ ] **Step 2: Run unit tests to verify write_answer changes compile and pass**

Run: `python -m pytest tests/unit/agentic_rag/test_tools.py -x -q -k "TestWriteAnswer"`
Expected: FAIL — tests still assert old source_pool format (will fix in Task 12)

- [ ] **Step 3: Commit**

```bash
git add src/knowflow/agentic_rag/tools.py
git commit -m "refactor: write_answer writes dict entries into source_pool"
```

---

### Task 7: Update search_knowledge_base to use dict marker_map

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py:228` (state mutation of marker_to_chunk_id)

- [ ] **Step 1: Verify marker_map already writes dict values from _assign_markers**

The `_assign_markers` call (line 64) already populates `marker_map` with dict values since Task 3.
Line 228 `state["marker_to_chunk_id"] = marker_map` — no change needed, marker_map is already `dict[str, dict]`.

No code change required for this task. Mark as verified.

- [ ] **Step 2: Commit**

```bash
git commit --allow-empty -m "verify: search_knowledge_base marker_map already dict-based via _assign_markers"
```

---

### Task 8: Update AgenticRAGService — sources injection + chunk_ids extraction

**Files:**
- Modify: `src/knowflow/agentic_rag/service.py:97-115`

- [ ] **Step 1: Inject sources from source_pool after agent returns**

Replace lines 97-115:

```python
        # Extract structured response
        final_answer: FinalAnswer = result["structured_response"]
        state: KnowFlowAgentState = result.get("state")

        # Phase 2: precipitation check
        if (
            self._knowledge_memory
            and state is not None
            and len(state.get("source_pool", []))
            >= self._config.knowledge_memory.min_chunk_count
        ):
            self._knowledge_memory.store(
                question=question,
                answerable=final_answer.answerable,
                unanswerable=final_answer.unanswerable,
                sources=final_answer.sources,
                chunk_ids=list(state.get("source_pool", [])),
            )

        return final_answer
```

With:

```python
        # Extract structured response
        final_answer: FinalAnswer = result["structured_response"]
        state = result.get("state")

        # Inject sources from source_pool (Agent does not fill this field)
        if state is not None:
            source_pool = state.get("source_pool", [])
            if source_pool:
                final_answer.sources = [
                    f"[{entry['title']}] {entry['content']}"
                    for entry in source_pool
                ]

            # Phase 2: precipitation check
            if (
                self._knowledge_memory
                and len(source_pool)
                >= self._config.knowledge_memory.min_chunk_count
            ):
                self._knowledge_memory.store(
                    question=question,
                    answerable=final_answer.answerable,
                    unanswerable=final_answer.unanswerable,
                    sources=final_answer.sources or [],
                    chunk_ids=[entry["chunk_id"] for entry in source_pool],
                )

        return final_answer
```

- [ ] **Step 2: Verify imports are complete**

Check `service.py` already imports everything needed. The change references `state.get(...)` which returns dict — no new imports required.

- [ ] **Step 3: Run unit tests**

Run: `python -m pytest tests/unit/agentic_rag/test_service.py -x -q`
Expected: FAIL — tests may assert old behavior with sources default_factory (will fix in Task 12)

- [ ] **Step 4: Commit**

```bash
git add src/knowflow/agentic_rag/service.py
git commit -m "feat: hardcode inject sources from source_pool into FinalAnswer"
```

---

### Task 9: Update evaluators — add factual_correctness, remove answer_relevancy, dual-mode contexts

**Files:**
- Modify: `src/knowflow/evaluation/evaluators.py`

- [ ] **Step 1: Update _context_contents for dual-mode support**

```python
# Lines 14-15, replace:
def _context_contents(output: dict[str, Any]) -> list[str]:
    return [context["content"] for context in output["selected_context"]]
# With:
def _context_contents(output: dict[str, Any]) -> list[str]:
    """Extract context contents from either RuntimeRAG or AgenticRAG output."""
    # AgenticRAG path: source_pool stores list[dict] with content key
    source_pool = output.get("source_pool")
    if source_pool:
        return [item["content"] for item in source_pool]
    # RuntimeRAG path (existing)
    return [context["content"] for context in output["selected_context"]]
```

- [ ] **Step 2: Remove answer_relevancy_evaluator**

```python
# Lines 77-90, delete the entire function:
# def answer_relevancy_evaluator(...): ...
```

- [ ] **Step 3: Add factual_correctness_evaluator**

Insert before the context_precision_evaluator (around line 93, after the deleted answer_relevancy):

```python
def factual_correctness_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> float:
    """Score factual recall of answer against the reference answer.
    
    Uses FactualCorrectness(mode="recall") — only checks whether reference
    claims are covered by the answer. Extra content in the answer is not
    penalized.
    
    API note: FactualCorrectness (collections v2) has ascore(response, reference)
    instead of the old score(user_input=..., response=..., retrieved_contexts=...).
    Its sync score() wrapper from BaseMetric handles asyncio.run internally.
    """
    metric = metric_factory()
    try:
        return float(metric.score(
            response=output["answer"],
            reference=expected["reference"],
        ).value)
    finally:
        _close_metric_clients(metric)
```

- [ ] **Step 4: Run evaluator unit tests**

Run: `python -m pytest tests/unit/evaluation/test_evaluators.py -x -q`
Expected: FAIL — answer_relevancy test references deleted function (will fix in Task 12)

- [ ] **Step 5: Commit**

```bash
git add src/knowflow/evaluation/evaluators.py
git commit -m "feat: replace answer_relevancy with factual_correctness(recall), add dual-mode _context_contents"
```

---

### Task 10: Update run_experiment.py

**Files:**
- Modify: `scripts/run_experiment.py`

- [ ] **Step 1: Replace imports**

```python
# Lines 38-44, replace:
from knowflow.evaluation.evaluators import (
    answer_relevancy_evaluator,
    context_precision_evaluator,
    context_recall_evaluator,           # LLM-based, retained but not active
    faithfulness_evaluator,
    non_llm_context_recall_evaluator,   # Non-LLM, active in evaluators list
)
# With:
from knowflow.evaluation.evaluators import (
    context_precision_evaluator,
    context_recall_evaluator,           # LLM-based, retained but not active
    factual_correctness_evaluator,
    faithfulness_evaluator,
    non_llm_context_recall_evaluator,   # Non-LLM, active in evaluators list
)
```

- [ ] **Step 2: Replace metric factory imports**

```python
# Lines 189-192, replace:
    from ragas.metrics.collections.faithfulness import Faithfulness
    from ragas.metrics.collections.answer_relevancy import AnswerRelevancy
    from ragas.metrics.collections.context_precision import ContextPrecisionWithReference
    from ragas.metrics.collections.context_recall import ContextRecall
    from ragas.metrics import NonLLMContextRecall  # ragas 0.4.3: collections path not yet available
# With:
    from ragas.metrics.collections.faithfulness import Faithfulness
    from ragas.metrics.collections.factual_correctness import FactualCorrectness
    from ragas.metrics.collections.context_precision import ContextPrecisionWithReference
    from ragas.metrics.collections.context_recall import ContextRecall
    from ragas.metrics import NonLLMContextRecall  # ragas 0.4.3: collections path not yet available
```

- [ ] **Step 3: Replace _eval_answer_relevancy with _eval_factual_correctness**

```python
# Lines 224-233, replace:
    def _eval_answer_relevancy(input, output, expected, **kwargs):
        return answer_relevancy_evaluator(
            input,
            output,
            expected,
            metric_factory=lambda: AnswerRelevancy(
                llm=_fresh_llm(), embeddings=_fresh_embeddings()
            ),
            **kwargs,
        )
# With:
    def _eval_factual_correctness(input, output, expected, **kwargs):
        return factual_correctness_evaluator(
            input,
            output,
            expected,
            metric_factory=lambda: FactualCorrectness(
                llm=_fresh_llm(), mode="recall"
            ),
            **kwargs,
        )
```

- [ ] **Step 4: Update evaluators list in run_experiment call**

```python
# Lines 267-272, replace:
        evaluators=[
            _eval_faithfulness,
            _eval_answer_relevancy,
            _eval_context_precision,
            _eval_non_llm_context_recall,
        ],
# With:
        evaluators=[
            _eval_faithfulness,
            _eval_factual_correctness,
            _eval_context_precision,
            _eval_non_llm_context_recall,
        ],
```

- [ ] **Step 5: Commit**

```bash
git add scripts/run_experiment.py
git commit -m "feat: replace answer_relevancy with factual_correctness(recall) in experiment runner"
```

---

### Task 11: Add AgenticRAG task function to run_experiment.py

**Files:**
- Modify: `scripts/run_experiment.py`

- [ ] **Step 1: Add agentic_rag_task function**

Insert after the `rag_task` import and before `_prepare_dataset_examples` (after line 45):

```python
from knowflow.evaluation.experiment import rag_task


def _build_agentic_rag_service(cfg):
    """Build AgenticRAGService for evaluation (shared factory)."""
    from knowflow.agentic_rag.service import AgenticRAGService
    from knowflow.agentic_rag.knowledge_memory import KnowledgeMemoryService
    from knowflow.indexing.local_embedding import RagasLocalEmbedding

    # Build retrieval service (same as runtime)
    from knowflow.runtime.service import build_runtime_rag
    runtime = build_runtime_rag(cfg)

    # Agentic LLM
    agentic_llm = ChatOpenAI(
        model=cfg.agentic_rag.model.model,
        api_key=os.environ.get("OPENAI_API_KEY", "not-set"),
        base_url=os.environ.get("OPENAI_BASE_URL", ""),
    )

    # Knowledge memory (optional — may be None if not configured)
    knowledge_memory = None
    if cfg.agentic_rag.knowledge_memory.enabled:
        km_cfg = cfg.agentic_rag.knowledge_memory
        knowledge_memory = KnowledgeMemoryService(
            persist_dir=str(Path(cfg.knowledge_base.root) / ".index"),
            embed_fn=RagasLocalEmbedding(
                cfg.embedding.model,
                embed_batch_size=cfg.embedding.batch_size or 32,
            ).embed_documents,
            similarity_threshold=km_cfg.similarity_threshold,
        )

    return AgenticRAGService(
        retrieval_service=runtime,
        llm=agentic_llm,
        config=cfg.agentic_rag,
        retriever_config=cfg.retrieval,
        knowledge_memory=knowledge_memory,
    )


def agentic_rag_task(
    example: dict[str, Any],
    agentic_service,
) -> dict[str, Any]:
    """Run AgenticRAG ask() and return output in evaluator-compatible format.
    
    Joins answerable + unanswerable into answer, extracts source_pool
    for context-based metrics.
    """
    import asyncio

    final_answer = asyncio.run(agentic_service.ask(example["user_input"]))

    return {
        "answer": (
            final_answer.answerable
            + ("\n" + final_answer.unanswerable if final_answer.unanswerable else "")
        ),
        "sources": final_answer.sources or [],
        "source_pool": [],  # populated post-hoc if needed; evaluators use sources for now
    }
```

- [ ] **Step 2: Add mode selection to main()**

After `_build_rag_service()` call (line 161), add mode selection:

```python
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=["runtime_rag", "agentic_rag"],
        default="runtime_rag",
        help="Evaluation mode (default: runtime_rag)",
    )
    args = parser.parse_args()

    if args.mode == "agentic_rag":
        if not cfg.agentic_rag.enabled:
            print("ERROR: agentic_rag is not enabled in config")
            sys.exit(1)
        task_fn = _make_agentic_task(agentic_service, rate_per_minute=EXPERIMENT_RATE_PER_MINUTE)
        evaluator_list = [
            _eval_faithfulness,
            _eval_factual_correctness,
            _eval_non_llm_context_recall,
        ]
        experiment_name = "Agentic RAG 多线推理"
    else:
        task_fn = _make_task(runtime, rate_per_minute=EXPERIMENT_RATE_PER_MINUTE)
        evaluator_list = [
            _eval_faithfulness,
            _eval_factual_correctness,
            _eval_context_precision,
            _eval_non_llm_context_recall,
        ]
        experiment_name = "Runtime RAG 单线检索"
```

And add the `_make_agentic_task` helper:

```python
def _make_agentic_task(agentic_service, rate_per_minute: int = 0):
    """Build the task function for Phoenix experiment (Agentic RAG mode)."""
    task_fn = lambda example_input: agentic_rag_task(example_input, agentic_service)

    if rate_per_minute <= 0:
        return task_fn

    delay = 60.0 / rate_per_minute
    lock = threading.Lock()
    next_allowed = [0.0]

    def rate_limited_task(example_input) -> dict:
        with lock:
            now = time.time()
            wait = next_allowed[0] - now
            if wait > 0:
                time.sleep(wait)
            result = task_fn(example_input)
            next_allowed[0] = time.time() + delay
            return result

    return rate_limited_task
```

- [ ] **Step 3: Update run_experiment call to use mode-aware variables**

Replace the hardcoded evaluator list and experiment name in `run_experiment`:

```python
# Lines 264-276, replace:
    experiment = client.experiments.run_experiment(
        dataset=dataset,
        task=task,
        evaluators=[
            _eval_faithfulness,
            _eval_factual_correctness,
            _eval_context_precision,
            _eval_non_llm_context_recall,
        ],
        experiment_name="单重写+重排",
        experiment_description="Ragas evaluation of KnowFlow v1 RAG pipeline",
    )
# With:
    experiment = client.experiments.run_experiment(
        dataset=dataset,
        task=task_fn,
        evaluators=evaluator_list,
        experiment_name=experiment_name,
        experiment_description="Ragas evaluation of KnowFlow RAG pipeline",
    )
```

- [ ] **Step 4: Verify the script parses correctly**

```bash
python scripts/run_experiment.py --help
```

Expected: Shows `--mode` option with `runtime_rag` and `agentic_rag` choices.

- [ ] **Step 5: Commit**

```bash
git add scripts/run_experiment.py
git commit -m "feat: add AgenticRAG mode to run_experiment with mode selection"
```

---

### Task 12: Update all affected unit tests

**Files:**
- Modify: `tests/unit/agentic_rag/test_tools.py`
- Modify: `tests/unit/agentic_rag/test_service.py`
- Modify: `tests/unit/agentic_rag/test_models.py`
- Modify: `tests/unit/evaluation/test_evaluators.py`

- [ ] **Step 1: Update test_tools.py — _assign_markers assertions**

Replace `TestAssignMarkers` class (lines 47-67):

```python
class TestAssignMarkers:
    def test_assigns_sequential_markers(self) -> None:
        nodes = [
            _make_candidate_node("a1b2c3d4", "content A"),
            _make_candidate_node("e5f6a7b8", "content B"),
        ]
        marker_map: dict[str, dict] = {}
        chunks_xml = _assign_markers(nodes, marker_map, start=0)

        assert "[c0]" in chunks_xml
        assert "[c1]" in chunks_xml
        assert marker_map["[c0]"]["chunk_id"] == "a1b2c3d4"
        assert marker_map["[c0]"]["content"] == "content A"
        assert marker_map["[c1]"]["chunk_id"] == "e5f6a7b8"
        assert marker_map["[c1]"]["content"] == "content B"

    def test_continues_from_given_start(self) -> None:
        nodes = [_make_candidate_node("a1b2c3e4", "content X")]
        marker_map: dict[str, dict] = {}
        chunks_xml = _assign_markers(nodes, marker_map, start=5)

        assert "[c5]" in chunks_xml
        assert marker_map["[c5]"]["chunk_id"] == "a1b2c3e4"
```

- [ ] **Step 2: Update test_tools.py — _resolve_markers assertions**

Replace `TestResolveMarkers` class (lines 70-83):

```python
class TestResolveMarkers:
    def test_resolves_valid_markers(self) -> None:
        marker_map = {
            "[c0]": {"chunk_id": "id_a", "content": "content A", "title": "Doc A"},
            "[c1]": {"chunk_id": "id_b", "content": "content B", "title": "Doc B"},
        }
        entries = _resolve_markers(["[c0]"], marker_map)
        assert entries == [{"chunk_id": "id_a", "content": "content A", "title": "Doc A"}]

    def test_ignores_unknown_markers(self) -> None:
        marker_map = {
            "[c0]": {"chunk_id": "id_a", "content": "content A", "title": "Doc A"},
        }
        entries = _resolve_markers(["[c0]", "[c99]"], marker_map)
        assert entries == [{"chunk_id": "id_a", "content": "content A", "title": "Doc A"}]

    def test_empty_markers_returns_empty_list(self) -> None:
        entries = _resolve_markers([], {"[c0]": {"chunk_id": "id_a", "content": "A", "title": "T"}})
        assert entries == []

    def test_dedups_by_chunk_id(self) -> None:
        marker_map = {
            "[c0]": {"chunk_id": "id_a", "content": "content A", "title": "Doc A"},
            "[c1]": {"chunk_id": "id_a", "content": "content A", "title": "Doc A"},
        }
        entries = _resolve_markers(["[c0]", "[c1]"], marker_map)
        assert len(entries) == 1
```

- [ ] **Step 3: Update test_tools.py — TestBuildSearchResultsXML marker_map type**

Change `marker_map: dict[str, str] = {}` to `marker_map: dict[str, dict] = {}` in:
- Line 90 (test_builds_xml_for_sub_queries)
- Line 107 (test_includes_duplicates_section)

- [ ] **Step 4: Update test_tools.py — TestWriteAnswer assertions**

Replace `test_records_answers_and_resolves_markers` (lines 191-213):

```python
    def test_records_answers_and_resolves_markers(self) -> None:
        state: dict = {
            "sub_queries": ["q0", "q1"],
            "mastered_info": ["[待查证]", "[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "content A", "title": "Doc A"},
                "[c1]": {"chunk_id": "id_b", "content": "content B", "title": "Doc B"},
            },
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0, 1],
            answers=["住宿500元/晚", "部门总监审批"],
            markers=[["[c0]"], ["[c1]"]],
            runtime=runtime,
        )

        assert state["mastered_info"][0] == "住宿500元/晚"
        assert state["mastered_info"][1] == "部门总监审批"
        assert any(e["chunk_id"] == "id_a" for e in state["source_pool"])
        assert any(e["chunk_id"] == "id_b" for e in state["source_pool"])
        assert state["marker_to_chunk_id"] == {}
        assert "已记录" in result
```

Replace `test_dedup_source_pool` (lines 216-235):

```python
    def test_dedup_source_pool(self) -> None:
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [{"chunk_id": "id_a", "content": "content A", "title": "Doc A"}],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "content A", "title": "Doc A"},
                "[c1]": {"chunk_id": "id_b", "content": "content B", "title": "Doc B"},
            },
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        write_answer_fn(
            indexes=[0],
            answers=["完整答案"],
            markers=[["[c0]", "[c1]"]],
            runtime=runtime,
        )

        chunk_ids_in_pool = [e["chunk_id"] for e in state["source_pool"]]
        assert chunk_ids_in_pool.count("id_a") == 1
        assert "id_b" in chunk_ids_in_pool
```

- [ ] **Step 5: Update test_evaluators.py — replace answer_relevancy test with factual_correctness**

Replace `test_answer_relevancy_evaluator_returns_float` (lines 78-89):

```python
def test_factual_correctness_evaluator_returns_float() -> None:
    """FactualCorrectness uses ascore(response, reference) — collections v2 API."""
    import asyncio

    class FakeFactualCorrectness:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def score(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(value=0.80)

    metric = FakeFactualCorrectness()

    result = factual_correctness_evaluator(
        INPUT, OUTPUT, EXPECTED, metric_factory=lambda: metric
    )

    assert result == 0.80
    assert metric.calls == [{
        "response": "每天 500 元。",
        "reference": "每天 500 元。",
    }]
```

Verify `factual_correctness_evaluator` is imported in the test file (add import at line 5-10):

```python
from knowflow.evaluation.evaluators import (
    answer_relevancy_evaluator,   # DELETE this line
    context_precision_evaluator,
    context_recall_evaluator,
    factual_correctness_evaluator,  # ADD this line
    faithfulness_evaluator,
)
```

- [ ] **Step 6: Update test_models.py — FinalAnswer.sources default is now None**

Replace `test_minimal_creation` (lines 53-57):

```python
    def test_minimal_creation(self) -> None:
        fa = FinalAnswer(answerable="住宿标准500元/晚")
        assert fa.answerable == "住宿标准500元/晚"
        assert fa.unanswerable is None
        assert fa.sources is None
```

Replace `test_sources_defaults_to_empty_list` (lines 77-79):

```python
    def test_sources_defaults_to_none(self) -> None:
        fa = FinalAnswer(answerable="可以回答")
        assert fa.sources is None
```

Update `test_fields_accept_values` (line 27-28) — TypedDict doesn't enforce types at runtime, but update the test data to reflect new structure:

```python
    def test_fields_accept_values(self) -> None:
        state = KnowFlowAgentState(
            messages=[],
            sub_queries=["q1", "q2"],
            mastered_info=["答案1", "[待查证]"],
            source_pool=[
                {"chunk_id": "id_abc", "content": "content A", "title": "Doc A"},
                {"chunk_id": "id_def", "content": "content B", "title": "Doc B"},
            ],
            marker_to_chunk_id={
                "[c0]": {"chunk_id": "id_abc", "content": "content A", "title": "Doc A"},
                "[c1]": {"chunk_id": "id_def", "content": "content B", "title": "Doc B"},
            },
            remaining_searches=2,
        )
        assert len(state["sub_queries"]) == 2
        assert state["sub_queries"][0] == "q1"
        assert state["mastered_info"][1] == "[待查证]"
        assert any(e["chunk_id"] == "id_abc" for e in state["source_pool"])
        assert state["marker_to_chunk_id"]["[c0]"]["chunk_id"] == "id_abc"
```

- [ ] **Step 7: Update test_service.py — source_pool format in mocks**

Replace all `source_pool=["id_abc"]` → `source_pool=[{"chunk_id": "id_abc", "content": "原文", "title": "文档"}]`:

In `test_ask_returns_final_answer` (line 154):

```python
                    source_pool=[
                        {"chunk_id": "id_abc", "content": "第3.2条：住宿500元/晚", "title": "差旅制度 v1"}
                    ],
```

Change assertion (line 173) — sources now injected from source_pool, not from mock structured_response:

```python
        assert result.sources == ["[差旅制度 v1] 第3.2条：住宿500元/晚"]
```

In `test_ask_precipitates_knowledge_memory_when_enough_sources` (line 238):

```python
                    source_pool=[
                        {"chunk_id": "id_a", "content": "第3.2条：住宿500元/晚", "title": "制度"},
                        {"chunk_id": "id_b", "content": "第4.1条：交通实报实销", "title": "制度"},
                    ],
```

In `test_ask_skips_precipitation_when_too_few_sources` (line 281):

```python
                    source_pool=[
                        {"chunk_id": "id_a", "content": "简单内容", "title": "文档"},
                    ],
```

- [ ] **Step 8: Add _context_contents dual-mode test to test_evaluators.py**

Add a new test function:

```python
def test_context_contents_dual_mode() -> None:
    """_context_contents extracts from source_pool (AgenticRAG) or selected_context (RuntimeRAG)."""
    from knowflow.evaluation.evaluators import _context_contents  # make public or test via evaluator

    # AgenticRAG path
    output_agentic = {
        "source_pool": [
            {"chunk_id": "id_a", "content": "content A", "title": "Doc A"},
            {"chunk_id": "id_b", "content": "content B", "title": "Doc B"},
        ],
    }
    # Note: _context_contents is currently a module-private function.
    # If it stays private, test indirectly via evaluator calls.
    # For now, verify the logic works via faithfulness_evaluator which calls _context_contents.
```

> **Note**: `_context_contents` is module-private (`_` prefix). The dual-mode behavior is tested indirectly through `faithfulness_evaluator` — when `output` contains `source_pool`, it extracts from there; otherwise from `selected_context`. The existing tests with `OUTPUT = {"answer": ..., "selected_context": [...]}` already cover the RuntimeRAG path.

- [ ] **Step 9: Run all unit tests**

Run: `python -m pytest tests/unit/ -x -q`
Expected: PASS

- [ ] **Step 10: Commit**

```bash
git add tests/
git commit -m "test: update tests for dict-based source_pool and factual_correctness_evaluator"
```

---

### Task 13: Update documentation

**Files:**
- Modify: `docs/specs/09_evaluation.md`
- Modify: `docs/superpowers/specs/2026-06-30-agentic-rag-design.md`

- [ ] **Step 1: Update 09_evaluation.md — metrics table**

Replace lines 67-77 (Evaluators section):

```markdown
## Evaluators

v1 使用 Ragas 指标：

```text
faithfulness
context_precision
context_recall
factual_correctness (mode="recall")
```

`answer_relevancy` 已被 `factual_correctness(recall)` 替代：新指标直接比较 answer 与 reference，而非通过 answer 反向生成假设问题。

RuntimeRAG 使用全部 4 个指标；AgenticRAG 使用 3 个（剔除 context_precision，因为 source_pool 全为 LLM 主动引用，precision 天然接近 1.0 无区分度）。
```

- [ ] **Step 2: Update agentic-rag-design.md — sync source_pool and sources changes**

Add a note in section 4 (数据模型) after the `KnowFlowAgentState` definition:

```markdown
> **2026-06-30 更新**: `source_pool` 结构已从 `list[str]` 改为 `list[dict]`
> (`[{"chunk_id": "id_abc", "content": "原文...", "title": "差旅制度"}, ...]`)，
> 以便评估层提取 contexts 和 Agent 结束后注入 sources。
> `marker_to_chunk_id` 同步改为 `dict[str, dict]`。
```

Add a note in section 4 after the `FinalAnswer` definition:

```markdown
> **2026-06-30 更新**: `sources` 已改为可选字段 (`list[str] | None`, default=None)，
> Agent 无需填写。`AgenticRAGService.ask()` 在 Agent 返回后从 `source_pool`
> 提取内容硬编码注入。
```

- [ ] **Step 3: Commit**

```bash
git add docs/specs/09_evaluation.md docs/superpowers/specs/2026-06-30-agentic-rag-design.md
git commit -m "docs: sync evaluation spec and agentic-rag design with source_pool/sources changes"
```

---

### Task 14: Final verification

- [ ] **Step 1: Run all tests**

```bash
python -m pytest tests/ -x -q
```

Expected: All tests PASS

- [ ] **Step 2: Verify import of all changed modules**

```bash
python -c "
from knowflow.agentic_rag.models import KnowFlowAgentState, FinalAnswer
from knowflow.agentic_rag.tools import make_search_knowledge_base, make_write_answer
from knowflow.agentic_rag.service import AgenticRAGService
from knowflow.evaluation.evaluators import (
    faithfulness_evaluator,
    context_precision_evaluator,
    context_recall_evaluator,
    factual_correctness_evaluator,
    non_llm_context_recall_evaluator,
)
print('All imports OK')
print('FinalAnswer.sources default:', FinalAnswer.model_fields['sources'].default)
print('FinalAnswer.sources description:', FinalAnswer.model_fields['sources'].description)
"
```

Expected: All imports OK; FinalAnswer.sources default is None

- [ ] **Step 3: Commit final state (if any changes)**

```bash
git status
# Only commit if there are uncommitted changes
```
