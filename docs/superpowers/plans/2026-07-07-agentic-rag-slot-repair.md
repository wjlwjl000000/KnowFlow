# Agentic RAG Slot Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the current index-based Agentic RAG loop with a slot-driven workflow that improves the existing evaluation metrics over the Runtime RAG baseline.

**Architecture:** `answer_slots` becomes the source of truth for planned answer obligations. Search accepts only existing `slot_ids`, write stores slot memory cards by `slot_id`, final answers are generated only after `read_slot_memory("final")`, and service-level checks prevent early final / unsafe Knowledge Memory precipitation. Retrieval, indexing, Runtime RAG, and the evaluation model schema stay unchanged.

**Tech Stack:** Python, LangChain / LangGraph `ToolRuntime` and `Command`, Pydantic, pytest, existing KnowFlow `RetrievalService`, existing RAGAS / non-LLM evaluation pipeline.

---

## Scope Guardrails

- Do not change `src/knowflow/retrieval/`, `src/knowflow/runtime/`, or `src/knowflow/indexing/`.
- Do not add slot coverage, source precision by slot, or new persisted diagnostic metrics.
- Do not expand `AgenticTaskOutput`; keep `answer`, `sources`, and `cache_hit_rate`.
- Do not keep the old `write_answer(indexes, answers, markers)` registered in the agent.
- Use `runtime` in Python tool signatures, but never expose `runtime` as an agent-facing argument.
- Commands below assume the workspace root is `E:\E\projects\pycharm\KnowFlow`.

## File Structure

| File | Responsibility |
|---|---|
| `src/knowflow/agentic_rag/models.py` | Slot state models, reducers, and minimal monitoring fields. |
| `src/knowflow/agentic_rag/tools.py` | Slot planning, slot-only search, slot batch write, slot memory read, marker validation. |
| `src/knowflow/agentic_rag/prompts.py` | Exit prompt and slot memory XML formatting helpers. |
| `src/knowflow/agentic_rag/service.py` | Tool registration, initial state, final health checks, citation injection, Knowledge Memory guard. |
| `configs/prompts/agentic_system.md` | Slot state machine instructions and few-shot planning examples. |
| `configs/prompts/rewrite_bm25.md` | Few-shot BM25 rewrite prompt. |
| `src/knowflow/evaluation/experiment.py` | Agentic adapter answer concatenation and existing metric output. |
| `tests/unit/agentic_rag/test_models.py` | Slot state model and reducer coverage. |
| `tests/unit/agentic_rag/test_tools.py` | Tool behavior and validation coverage. |
| `tests/unit/agentic_rag/test_service.py` | Agent construction, state init, early final guard, source extraction. |
| `tests/unit/agentic_rag/test_prompts.py` | Prompt helper and static prompt coverage. |
| `tests/unit/evaluation/test_agentic_adapter.py` | Agentic evaluation adapter coverage. |
| `tests/integration/test_agentic_rag.py` | Regressions for the two known failure samples and early final behavior. |

---

### Task 1: Slot State Models And Reducers

**Files:**
- Modify: `src/knowflow/agentic_rag/models.py`
- Test: `tests/unit/agentic_rag/test_models.py`

- [ ] **Step 1: Write failing model tests**

Append these tests to `tests/unit/agentic_rag/test_models.py`:

```python
from knowflow.agentic_rag.models import (
    AnswerSlot,
    SlotMemoryCard,
    WriteRejections,
    _replace_marker_dicts,
)


class TestAnswerSlot:
    def test_answer_slot_defaults_to_pending(self) -> None:
        slot = AnswerSlot(
            slot_id="lodging_standard_shanghai",
            slot_question="上海出差住宿标准是多少？",
            required=True,
        )

        assert slot.status == "pending"
        assert slot.answer == ""
        assert slot.markers == []
        assert slot.sources == []

    def test_slot_memory_card_keeps_answer_and_sources(self) -> None:
        card = SlotMemoryCard(
            slot_id="overlimit_policy",
            status="answered",
            answer="住宿超标原则上个人承担，例外需部门负责人审批。",
            markers=["c0"],
            sources=[{"chunk_id": "doc_1", "content": "制度原文"}],
        )

        assert card.status == "answered"
        assert card.markers == ["c0"]
        assert card.sources[0]["chunk_id"] == "doc_1"


class TestSlotStateFields:
    def test_slot_state_defaults_are_available(self) -> None:
        state = KnowFlowAgentState(
            messages=[],
            sub_queries=[],
            mastered_info=[],
            source_pool=[],
            marker_to_chunk_id={},
            remaining_searches=3,
            answer_slots={},
            final_memory_read=False,
            next_marker_index=0,
            write_rejections=WriteRejections().model_dump(),
            early_final_blocked=False,
        )

        assert state["answer_slots"] == {}
        assert state["final_memory_read"] is False
        assert state["next_marker_index"] == 0
        assert state["write_rejections"]["unknown_marker"] == 0
        assert state["early_final_blocked"] is False

    def test_marker_map_empty_update_replaces_left(self) -> None:
        left = {"c0": {"chunk_id": "doc_1"}}
        assert _replace_marker_dicts(left, {}) == {}
```

- [ ] **Step 2: Run model tests and verify they fail**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_models.py -q
```

Expected: failures for missing `AnswerSlot`, `SlotMemoryCard`, `WriteRejections`, `_replace_marker_dicts`, and slot state fields.

- [ ] **Step 3: Add slot models and reducer**

In `src/knowflow/agentic_rag/models.py`, add these definitions above `KnowFlowAgentState`:

```python
from typing import Literal


SlotStatus = Literal["pending", "answered", "unanswerable"]


class SlotMemoryCard(BaseModel):
    """Compressed evidence for one answer slot."""

    slot_id: str
    status: SlotStatus = "pending"
    answer: str = ""
    markers: list[str] = Field(default_factory=list)
    sources: list[dict] = Field(default_factory=list)


class AnswerSlot(BaseModel):
    """One answer obligation planned before retrieval."""

    slot_id: str
    slot_question: str
    required: bool = True
    status: SlotStatus = "pending"
    answer: str = ""
    markers: list[str] = Field(default_factory=list)
    sources: list[dict] = Field(default_factory=list)


class WriteRejections(BaseModel):
    """Minimal run monitoring for rejected write attempts."""

    invalid_args: int = 0
    unknown_slot: int = 0
    unknown_marker: int = 0
    candidate_slot_mismatch: int = 0


def _merge_answer_slots(left: dict[str, dict], right: dict[str, dict]) -> dict[str, dict]:
    result = dict(left or {})
    result.update(right or {})
    return result


def _replace_marker_dicts(left: dict[str, dict], right: dict[str, dict]) -> dict[str, dict]:
    return dict(right or {})


def _merge_write_rejections(left: dict[str, int], right: dict[str, int]) -> dict[str, int]:
    base = WriteRejections().model_dump()
    base.update(left or {})
    for key, value in (right or {}).items():
        base[key] = int(base.get(key, 0)) + int(value)
    return base
```

Replace the `marker_to_chunk_id` reducer in `KnowFlowAgentState` and add slot fields:

```python
class KnowFlowAgentState(AgentState):
    """Agent state for the agentic RAG loop."""

    sub_queries: Annotated[list[str], add]
    mastered_info: Annotated[list[str], _merge_mastered_info]
    source_pool: Annotated[list[dict], add]
    marker_to_chunk_id: Annotated[dict[str, dict], _replace_marker_dicts]
    remaining_searches: int
    answer_slots: Annotated[dict[str, dict], _merge_answer_slots]
    final_memory_read: bool
    next_marker_index: int
    write_rejections: Annotated[dict[str, int], _merge_write_rejections]
    early_final_blocked: bool
```

- [ ] **Step 4: Run model tests and verify they pass**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_models.py -q
```

Expected: all tests in `test_models.py` pass.

- [ ] **Step 5: Commit Task 1**

```powershell
conda run --no-capture-output -n langchain git add src/knowflow/agentic_rag/models.py tests/unit/agentic_rag/test_models.py
conda run --no-capture-output -n langchain git diff --cached --check
conda run --no-capture-output -n langchain git commit -m "Add Agentic RAG slot state models"
```

---

### Task 2: Slot Planning Tool

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py`
- Test: `tests/unit/agentic_rag/test_tools.py`

- [ ] **Step 1: Write failing tests for slot planning**

Update the import block in `tests/unit/agentic_rag/test_tools.py`:

```python
from knowflow.agentic_rag.tools import (
    _assign_markers,
    _build_search_results_xml,
    make_search_knowledge_base,
    make_upsert_answer_slots,
)
```

Add these tests before `TestSearchKnowledgeBase`:

```python
class TestUpsertAnswerSlots:
    def test_creates_pending_slots(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["lodging_standard_shanghai", "overlimit_policy"],
            slot_questions=["上海出差住宿标准是多少？", "住宿超标时如何处理？"],
            required=[True, True],
            runtime=runtime,
        )

        slots = result.update["answer_slots"]
        assert slots["lodging_standard_shanghai"]["status"] == "pending"
        assert slots["overlimit_policy"]["required"] is True
        assert "已规划 2 个槽位" in result.update["messages"][0].content

    def test_rejects_mismatched_lengths(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["one"],
            slot_questions=["问题一？", "问题二？"],
            required=[True],
            runtime=runtime,
        )

        assert "长度不一致" in result.update["messages"][0].content
        assert "answer_slots" not in result.update

    def test_rejects_invalid_slot_id(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["Slot One"],
            slot_questions=["问题一？"],
            required=[True],
            runtime=runtime,
        )

        assert "非法 slot_id" in result.update["messages"][0].content
```

- [ ] **Step 2: Run slot planning tests and verify they fail**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_tools.py::TestUpsertAnswerSlots -q
```

Expected: import failure for `make_upsert_answer_slots`.

- [ ] **Step 3: Implement `make_upsert_answer_slots`**

In `src/knowflow/agentic_rag/tools.py`, add imports:

```python
import re

from knowflow.agentic_rag.models import AnswerSlot
```

Add helper and factory above `make_search_knowledge_base`:

```python
_SLOT_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _tool_message(content: str, runtime: Any) -> list[ToolMessage]:
    return [ToolMessage(content=content, tool_call_id=runtime.tool_call_id)]


def make_upsert_answer_slots():
    """Factory: create the upsert_answer_slots tool function."""

    def upsert_answer_slots(
        slot_ids: list[str],
        slot_questions: list[str],
        required: list[bool],
        runtime: Any,
    ) -> Command:
        """Plan answer slots before searching.

        Agent-facing args:
        - slot_ids: Stable lowercase ids using letters, digits, and underscores.
        - slot_questions: Natural-language questions used for retrieval.
        - required: Whether each slot blocks final answer completion.

        Runtime:
        - runtime is injected by LangGraph. Do not provide it in the tool call.
        """
        if not (len(slot_ids) == len(slot_questions) == len(required)):
            return Command(update={
                "messages": _tool_message("错误: slot_ids、slot_questions、required 长度不一致。", runtime),
            })

        if len(set(slot_ids)) != len(slot_ids):
            return Command(update={
                "messages": _tool_message("错误: slot_id 不能重复。", runtime),
            })

        updates: dict[str, dict] = {}
        existing = dict(runtime.state.get("answer_slots", {}) or {})
        for slot_id, question, is_required in zip(slot_ids, slot_questions, required):
            if not _SLOT_ID_RE.match(slot_id):
                return Command(update={
                    "messages": _tool_message(f"错误: 非法 slot_id={slot_id}。", runtime),
                })
            if not question.strip():
                return Command(update={
                    "messages": _tool_message(f"错误: slot_id={slot_id} 的 slot_question 不能为空。", runtime),
                })
            previous = existing.get(slot_id, {})
            status = previous.get("status", "pending")
            slot = AnswerSlot(
                slot_id=slot_id,
                slot_question=question.strip(),
                required=bool(is_required),
                status=status,
                answer=previous.get("answer", ""),
                markers=previous.get("markers", []),
                sources=previous.get("sources", []),
            )
            updates[slot_id] = slot.model_dump()

        required_count = sum(1 for item in updates.values() if item["required"])
        pending_count = sum(1 for item in updates.values() if item["status"] == "pending")
        return Command(update={
            "answer_slots": updates,
            "messages": _tool_message(
                f"已规划 {len(updates)} 个槽位：{required_count} required, "
                f"{len(updates) - required_count} optional, {pending_count} pending。",
                runtime,
            ),
        })

    return upsert_answer_slots
```

- [ ] **Step 4: Run slot planning tests and verify they pass**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_tools.py::TestUpsertAnswerSlots -q
```

Expected: all `TestUpsertAnswerSlots` tests pass.

- [ ] **Step 5: Commit Task 2**

```powershell
conda run --no-capture-output -n langchain git add src/knowflow/agentic_rag/tools.py tests/unit/agentic_rag/test_tools.py
conda run --no-capture-output -n langchain git diff --cached --check
conda run --no-capture-output -n langchain git commit -m "Add Agentic RAG slot planning tool"
```

---

### Task 3: Slot-Only Search And Candidate Slot XML

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py`
- Test: `tests/unit/agentic_rag/test_tools.py`

- [ ] **Step 1: Write failing tests for slot-only search**

Replace or add search XML tests in `tests/unit/agentic_rag/test_tools.py`:

```python
class TestBuildSearchResultsXML:
    def test_builds_xml_with_candidate_slots(self) -> None:
        slot_ids = ["lodging_standard_shanghai"]
        slot_questions = ["上海 <一线> & 出差住宿标准是多少？"]
        results = [[_make_candidate_node("a1b2c3d4", "住宿 <500> 元/晚 & 需票据", 0.92)]]
        marker_map: dict[str, dict] = {}

        xml = _build_search_results_xml(
            slot_ids=slot_ids,
            slot_questions=slot_questions,
            results=results,
            marker_map=marker_map,
            start_offset=0,
        )

        assert "<candidate_slots>" in xml
        assert 'id="lodging_standard_shanghai"' in xml
        assert "上海 &lt;一线&gt; &amp; 出差住宿标准是多少？" in xml
        assert "住宿 &lt;500&gt; 元/晚 &amp; 需票据" in xml
        assert 'marker="c0"' in xml
        assert marker_map["c0"]["candidate_slots"] == ["lodging_standard_shanghai"]


class TestSearchKnowledgeBase:
    def test_searches_existing_slot_questions(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("a1b2c3d4", "住宿500元/晚", 0.9)]
        )
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {
                "lodging_standard_shanghai": {
                    "slot_id": "lodging_standard_shanghai",
                    "slot_question": "上海出差住宿标准是多少？",
                    "required": True,
                    "status": "pending",
                    "answer": "",
                    "markers": [],
                    "sources": [],
                }
            },
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=["lodging_standard_shanghai"], runtime=runtime))

        retrieval_service.retrieve_async.assert_awaited_once()
        assert retrieval_service.retrieve_async.await_args.args[0] == "上海出差住宿标准是多少？"
        assert result.update["remaining_searches"] == 2
        assert result.update["next_marker_index"] == 1
        assert "candidate_slots" in result.update["messages"][0].content

    def test_rejects_unknown_slot_id(self) -> None:
        search_fn = make_search_knowledge_base(
            retrieval_service=MagicMock(),
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        runtime = _make_fake_runtime({"answer_slots": {}, "remaining_searches": 3})

        result = asyncio.run(search_fn(slot_ids=["missing_slot"], runtime=runtime))

        assert "未知 slot_id" in result.update["messages"][0].content
```

- [ ] **Step 2: Run search tests and verify they fail**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_tools.py::TestBuildSearchResultsXML tests/unit/agentic_rag/test_tools.py::TestSearchKnowledgeBase -q
```

Expected: failures because `_build_search_results_xml` and `search_knowledge_base` still use `sub_queries`.

- [ ] **Step 3: Update XML builder and search tool**

Change `_build_search_results_xml` signature and body to use slots and XML escaping:

```python
from xml.sax.saxutils import escape, quoteattr


def _build_search_results_xml(
    slot_ids: list[str],
    slot_questions: list[str],
    results: list[list[CandidateNode]],
    marker_map: dict[str, dict],
    start_offset: int,
    duplicates: list[str] | None = None,
) -> str:
    parts = ["<search_results>"]
    unique: dict[str, tuple[CandidateNode, dict[str, str]]] = {}
    for slot_id, question, nodes in zip(slot_ids, slot_questions, results):
        for node in nodes:
            key = node.content
            if key not in unique:
                unique[key] = (node, {})
            unique[key][1][slot_id] = question

    parts.append(f"  <chunks_retrieved>{len(unique)}</chunks_retrieved>")
    for i, (_, (node, candidate_slots)) in enumerate(unique.items()):
        marker = f"c{start_offset + i}"
        doc_id = node.metadata.doc_id
        marker_map[marker] = {
            "chunk_id": doc_id,
            "content": node.content,
            "title": node.metadata.title,
            "source_path": node.metadata.source_path,
            "candidate_slots": sorted(candidate_slots),
        }
        parts.append(
            f"  <chunk marker={quoteattr(marker)} "
            f"doc_id={quoteattr(doc_id)} "
            f"title={quoteattr(node.metadata.title)} "
            f"score={quoteattr(f'{node.score:.2f}')}>"
        )
        parts.append("    <candidate_slots>")
        for candidate_slot_id in sorted(candidate_slots):
            question = candidate_slots[candidate_slot_id]
            parts.append(
                f"      <slot id={quoteattr(candidate_slot_id)} "
                f"question={quoteattr(question)} />"
            )
        parts.append("    </candidate_slots>")
        parts.append(f"    {escape(node.content)}")
        parts.append("  </chunk>")

    if duplicates:
        parts.append("  <duplicates_skipped>")
        for item in duplicates:
            parts.append(f"    <slot>{escape(item)}</slot>")
        parts.append("  </duplicates_skipped>")

    parts.append("</search_results>")
    return "\n".join(parts)
```

Change `search_knowledge_base` to accept `slot_ids`, read state slots, and update marker index:

```python
async def search_knowledge_base(
    slot_ids: list[str],
    runtime: Any,
) -> Command:
    """Search the knowledge base for planned answer slots."""
    state = runtime.state
    slots: dict[str, dict] = dict(state.get("answer_slots", {}) or {})
    missing = [slot_id for slot_id in slot_ids if slot_id not in slots]
    if missing:
        return Command(update={
            "messages": _tool_message(f"错误: 未知 slot_id: {', '.join(missing)}。", runtime),
        })

    selected = [slots[slot_id] for slot_id in slot_ids]
    slot_questions = [slot["slot_question"] for slot in selected]
    remaining = state.get("remaining_searches", 0)
    new_remaining = max(0, remaining - 1)

    try:
        results = await asyncio.gather(
            *[
                retrieval_service.retrieve_async(
                    question,
                    config=retriever_config,
                    rewriter=query_rewriter,
                )
                for question in slot_questions
            ]
        )
    except Exception as e:
        return Command(update={
            "remaining_searches": new_remaining,
            "messages": _tool_message(
                f"<search_results>\n  <error>检索失败: {e}</error>\n</search_results>",
                runtime,
            ),
        })

    results = [list(items[:top_n]) for items in results]
    marker_map: dict[str, dict] = {}
    start_offset = int(state.get("next_marker_index", 0))
    xml = _build_search_results_xml(
        slot_ids=slot_ids,
        slot_questions=slot_questions,
        results=results,
        marker_map=marker_map,
        start_offset=start_offset,
    )
    return Command(update={
        "remaining_searches": new_remaining,
        "marker_to_chunk_id": marker_map,
        "next_marker_index": start_offset + len(marker_map),
        "messages": _tool_message(xml, runtime),
    })
```

- [ ] **Step 4: Remove index-query assertions from old search tests**

Edit old tests that assert `sub_queries`, `mastered_info`, `index="0"`, `query=`, or `[c0]`. Replace them with slot assertions from Step 1.

Specific rewrites:

- `test_adds_sub_queries_and_placeholders` becomes `test_searches_existing_slot_questions`.
- `test_skips_duplicate_sub_queries` is removed; slot dedup is not part of this repair.
- `test_empty_sub_queries_list` becomes `test_empty_slot_ids_list_returns_empty_search_results`.
- `test_remaining_searches_decremented` passes a real `answer_slots` dict and asserts only `remaining_searches`.
- `test_all_duplicates_returns_valid_xml` is removed unless the new slot search still implements duplicate slot suppression.
- `test_retrieval_zero_results` passes a known `slot_id` and asserts `<chunks_retrieved>0</chunks_retrieved>`.
- `test_retrieval_failure_returns_error_xml` passes a known `slot_id` and asserts `<error>检索失败`.

- [ ] **Step 5: Run tool search tests**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_tools.py::TestBuildSearchResultsXML tests/unit/agentic_rag/test_tools.py::TestSearchKnowledgeBase tests/unit/agentic_rag/test_tools.py::TestSearchKnowledgeBaseEdgeCases -q
```

Expected: all listed tests pass.

- [ ] **Step 6: Commit Task 3**

```powershell
conda run --no-capture-output -n langchain git add src/knowflow/agentic_rag/tools.py tests/unit/agentic_rag/test_tools.py
conda run --no-capture-output -n langchain git diff --cached --check
conda run --no-capture-output -n langchain git commit -m "Use slots for Agentic RAG search"
```

---

### Task 4: Slot Batch Write And Read Slot Memory

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py`
- Modify: `src/knowflow/agentic_rag/prompts.py`
- Test: `tests/unit/agentic_rag/test_tools.py`
- Test: `tests/unit/agentic_rag/test_prompts.py`

- [ ] **Step 1: Write failing tests for slot write**

First update the import block in `tests/unit/agentic_rag/test_tools.py` to add the Task 4 tools:

```python
from knowflow.agentic_rag.tools import (
    _assign_markers,
    _build_search_results_xml,
    make_read_slot_memory,
    make_search_knowledge_base,
    make_upsert_answer_slots,
    make_write_slot_answers,
)
```

Then add tests to `tests/unit/agentic_rag/test_tools.py`:

```python
class TestWriteSlotAnswers:
    def test_writes_answered_slot_and_sources(self) -> None:
        tool = make_write_slot_answers()
        state = {
            "answer_slots": {
                "lodging_standard_shanghai": {
                    "slot_id": "lodging_standard_shanghai",
                    "slot_question": "上海出差住宿标准是多少？",
                    "required": True,
                    "status": "pending",
                    "answer": "",
                    "markers": [],
                    "sources": [],
                }
            },
            "source_pool": [],
            "marker_to_chunk_id": {
                "c0": {
                    "chunk_id": "doc_1",
                    "content": "一线城市住宿标准为500元/晚。",
                    "title": "差旅制度",
                    "source_path": "/docs/travel.md",
                    "candidate_slots": ["lodging_standard_shanghai"],
                }
            },
            "write_rejections": {},
            "messages": [],
        }
        runtime = _make_fake_runtime(state)

        result = tool(
            slot_ids=["lodging_standard_shanghai"],
            statuses=["answered"],
            answers=["上海属于一线城市，住宿标准为500元/晚。"],
            markers=[["c0"]],
            runtime=runtime,
        )

        slot = result.update["answer_slots"]["lodging_standard_shanghai"]
        assert slot["status"] == "answered"
        assert slot["markers"] == ["c0"]
        assert slot["sources"][0]["chunk_id"] == "doc_1"
        assert result.update["marker_to_chunk_id"] == {}
        assert "slot_memory" not in result.update["messages"][-1].content

    def test_rejects_unknown_marker_atomically(self) -> None:
        tool = make_write_slot_answers()
        state = {
            "answer_slots": {
                "slot_a": {
                    "slot_id": "slot_a",
                    "slot_question": "问题？",
                    "required": True,
                    "status": "pending",
                    "answer": "",
                    "markers": [],
                    "sources": [],
                }
            },
            "marker_to_chunk_id": {},
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = tool(
            slot_ids=["slot_a"],
            statuses=["answered"],
            answers=["答案"],
            markers=[["c9"]],
            runtime=runtime,
        )

        assert "未知 marker" in result.update["messages"][0].content
        assert result.update["write_rejections"]["unknown_marker"] == 1
        assert "answer_slots" not in result.update

    def test_rejects_candidate_slot_mismatch(self) -> None:
        tool = make_write_slot_answers()
        state = {
            "answer_slots": {
                "slot_a": {
                    "slot_id": "slot_a",
                    "slot_question": "问题？",
                    "required": True,
                    "status": "pending",
                    "answer": "",
                    "markers": [],
                    "sources": [],
                }
            },
            "marker_to_chunk_id": {
                "c0": {
                    "chunk_id": "doc_1",
                    "content": "原文",
                    "title": "制度",
                    "source_path": "/docs/a.md",
                    "candidate_slots": ["other_slot"],
                }
            },
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = tool(
            slot_ids=["slot_a"],
            statuses=["answered"],
            answers=["答案"],
            markers=[["c0"]],
            runtime=runtime,
        )

        assert "不匹配" in result.update["messages"][0].content
        assert result.update["write_rejections"]["candidate_slot_mismatch"] == 1
```

- [ ] **Step 2: Write failing tests for `read_slot_memory`**

Add tests:

```python
class TestReadSlotMemory:
    def test_status_mode_returns_compact_xml(self) -> None:
        tool = make_read_slot_memory()
        runtime = _make_fake_runtime({
            "answer_slots": {
                "slot_a": {
                    "slot_id": "slot_a",
                    "slot_question": "问题A？",
                    "required": True,
                    "status": "answered",
                    "answer": "答案A",
                    "markers": ["c0"],
                    "sources": [{"chunk_id": "doc_1"}],
                }
            }
        })

        result = tool(mode="status", runtime=runtime)

        content = result.update["messages"][0].content
        assert '<slot_memory mode="status">' in content
        assert 'id="slot_a"' in content
        assert 'sources="1"' in content

    def test_final_mode_sets_final_memory_read(self) -> None:
        tool = make_read_slot_memory()
        runtime = _make_fake_runtime({
            "answer_slots": {
                "slot_a": {
                    "slot_id": "slot_a",
                    "slot_question": "问题A？",
                    "required": True,
                    "status": "answered",
                    "answer": "答案A",
                    "markers": ["c0"],
                    "sources": [{"chunk_id": "doc_1"}],
                }
            }
        })

        result = tool(mode="final", runtime=runtime)

        assert result.update["final_memory_read"] is True
        assert "<answer>答案A</answer>" in result.update["messages"][0].content
```

- [ ] **Step 3: Run write/read tests and verify they fail**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_tools.py::TestWriteSlotAnswers tests/unit/agentic_rag/test_tools.py::TestReadSlotMemory -q
```

Expected: import failures for `make_write_slot_answers` and `make_read_slot_memory`.

- [ ] **Step 4: Implement slot memory XML helper**

In `src/knowflow/agentic_rag/prompts.py`, add:

```python
from xml.sax.saxutils import escape, quoteattr


def format_slot_memory_xml(answer_slots: dict[str, dict], mode: str) -> str:
    """Format answer slot memory for status, full, or final reads."""
    slots = list(answer_slots.values())
    lines = [f"<slot_memory mode={quoteattr(mode)}>"]
    for slot in slots:
        if mode == "status":
            lines.append(
                f"  <slot id={quoteattr(slot['slot_id'])} "
                f"required={quoteattr(str(slot['required']).lower())} "
                f"status={quoteattr(slot['status'])} "
                f"sources={quoteattr(str(len(slot.get('sources', []))))} />"
            )
        else:
            if mode == "final" and not slot.get("required", True):
                continue
            lines.append(
                f"  <slot id={quoteattr(slot['slot_id'])} "
                f"required={quoteattr(str(slot['required']).lower())} "
                f"status={quoteattr(slot['status'])}>"
            )
            lines.append(f"    <question>{escape(slot['slot_question'])}</question>")
            lines.append(f"    <answer>{escape(slot.get('answer', ''))}</answer>")
            lines.append("    <markers>")
            for marker in slot.get("markers", []):
                lines.append(f"      <marker>{escape(marker)}</marker>")
            lines.append("    </markers>")
            lines.append("  </slot>")
    lines.append("</slot_memory>")
    return "\n".join(lines)
```

- [ ] **Step 5: Implement `make_write_slot_answers` and `make_read_slot_memory`**

In `src/knowflow/agentic_rag/tools.py`, import `format_slot_memory_xml` and add:

```python
from knowflow.agentic_rag.prompts import format_slot_memory_xml


def _rejection_delta(key: str) -> dict[str, int]:
    return {key: 1}


def make_write_slot_answers():
    """Factory: create the write_slot_answers tool function."""

    def write_slot_answers(
        slot_ids: list[str],
        statuses: list[str],
        answers: list[str],
        markers: list[list[str]],
        runtime: Any,
    ) -> Command:
        """Write compressed evidence cards for answer slots."""
        state = runtime.state
        if not (len(slot_ids) == len(statuses) == len(answers) == len(markers)):
            return Command(update={
                "write_rejections": _rejection_delta("invalid_args"),
                "messages": _tool_message("错误: slot_ids、statuses、answers、markers 长度不一致。", runtime),
            })

        slots = dict(state.get("answer_slots", {}) or {})
        marker_map = dict(state.get("marker_to_chunk_id", {}) or {})
        source_pool = list(state.get("source_pool", []) or [])
        seen_content = {item["content"] for item in source_pool if "content" in item}
        updates: dict[str, dict] = {}
        new_sources: list[dict] = []

        for slot_id, status, answer, marker_list in zip(slot_ids, statuses, answers, markers):
            if slot_id not in slots:
                return Command(update={
                    "write_rejections": _rejection_delta("unknown_slot"),
                    "messages": _tool_message(f"错误: 未知 slot_id={slot_id}。", runtime),
                })
            if status not in {"answered", "unanswerable"}:
                return Command(update={
                    "write_rejections": _rejection_delta("invalid_args"),
                    "messages": _tool_message(f"错误: 非法 status={status}。", runtime),
                })
            if status == "answered" and not marker_list:
                return Command(update={
                    "write_rejections": _rejection_delta("invalid_args"),
                    "messages": _tool_message("错误: answered 状态必须提供至少一个 marker。", runtime),
                })

            slot_sources: list[dict] = []
            clean_markers: list[str] = []
            for marker in marker_list:
                clean = marker.strip("[]")
                clean = clean if clean.startswith("c") else f"c{clean}"
                if clean not in marker_map:
                    return Command(update={
                        "write_rejections": _rejection_delta("unknown_marker"),
                        "messages": _tool_message(f"错误: 未知 marker={marker}。", runtime),
                    })
                entry = marker_map[clean]
                candidates = entry.get("candidate_slots", [])
                if slot_id not in candidates:
                    return Command(update={
                        "write_rejections": _rejection_delta("candidate_slot_mismatch"),
                        "messages": _tool_message(f"错误: marker={clean} 与 slot_id={slot_id} 不匹配。", runtime),
                    })
                clean_markers.append(clean)
                source_entry = {
                    "chunk_id": entry["chunk_id"],
                    "content": entry["content"],
                    "title": entry["title"],
                    "source_path": entry.get("source_path", ""),
                    "slot_id": slot_id,
                }
                slot_sources.append(source_entry)
                if source_entry["content"] not in seen_content:
                    seen_content.add(source_entry["content"])
                    new_sources.append(source_entry)

            updated_slot = dict(slots[slot_id])
            updated_slot.update({
                "status": status,
                "answer": answer,
                "markers": clean_markers,
                "sources": slot_sources,
            })
            updates[slot_id] = updated_slot

        pending_required = sum(
            1 for slot in {**slots, **updates}.values()
            if slot.get("required", True) and slot.get("status") == "pending"
        )
        return Command(update={
            "answer_slots": updates,
            "source_pool": new_sources,
            "marker_to_chunk_id": {},
            "messages": _tool_message(
                f"已写入 {len(updates)} 个槽位；required pending={pending_required}；active search results 已清理。",
                runtime,
            ),
        })

    return write_slot_answers


def make_read_slot_memory():
    """Factory: create the read_slot_memory tool function."""

    def read_slot_memory(mode: str, runtime: Any) -> Command:
        """Read compressed slot memory."""
        if mode not in {"status", "full", "final"}:
            return Command(update={
                "messages": _tool_message("错误: mode 必须是 status、full 或 final。", runtime),
            })
        xml = format_slot_memory_xml(dict(runtime.state.get("answer_slots", {}) or {}), mode)
        update = {"messages": _tool_message(xml, runtime)}
        if mode == "final":
            update["final_memory_read"] = True
        return Command(update=update)

    return read_slot_memory
```

- [ ] **Step 6: Update old write tests**

Replace `TestWriteAnswer` and `TestWriteAnswerEdgeCases` references to `make_write_answer`, `indexes`, `mastered_info`, and draft memory with `make_write_slot_answers`, `slot_ids`, `statuses`, and slot memory assertions.

Delete or rewrite assertions that require:

- `mastered_info` updates.
- numeric `indexes`.
- `<draft_memory>` in a write ToolMessage.
- missing marker tolerance.

Keep equivalent coverage for:

- deduplicated `source_pool`.
- length mismatch rejection.
- unknown marker rejection.
- search ToolMessage clearing.
- short write confirmation without full slot memory content.

- [ ] **Step 7: Run prompt and tool tests**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_tools.py tests/unit/agentic_rag/test_prompts.py -q
```

Expected: all tests pass.

- [ ] **Step 8: Commit Task 4**

```powershell
conda run --no-capture-output -n langchain git add src/knowflow/agentic_rag/tools.py src/knowflow/agentic_rag/prompts.py tests/unit/agentic_rag/test_tools.py tests/unit/agentic_rag/test_prompts.py
conda run --no-capture-output -n langchain git diff --cached --check
conda run --no-capture-output -n langchain git commit -m "Add Agentic RAG slot memory tools"
```

---

### Task 5: Agentic System Prompt And BM25 Rewrite Prompt

**Files:**
- Modify: `configs/prompts/agentic_system.md`
- Modify: `configs/prompts/rewrite_bm25.md`
- Modify: `src/knowflow/agentic_rag/prompts.py`
- Test: `tests/unit/agentic_rag/test_prompts.py`

- [ ] **Step 1: Write failing prompt tests**

Update `tests/unit/agentic_rag/test_prompts.py`:

```python
from pathlib import Path

from knowflow.agentic_rag.prompts import (
    format_slot_memory_xml,
    get_exit_prompt,
    load_static_prompt,
)


class TestAgenticSystemPrompt:
    def test_contains_slot_state_machine_sections(self) -> None:
        prompt = load_static_prompt()
        for heading in [
            "# Role",
            "# Hard Boundaries",
            "# Workflow State Machine",
            "# Slot Planning Rules",
            "# Search Rules",
            "# Write Slot Memory Rules",
            "# Read Memory And Final Rules",
            "# XML Tags",
            "# Few-shot Examples",
            "# Final Answer Format",
        ]:
            assert heading in prompt

    def test_forbids_raw_question_search_path(self) -> None:
        prompt = load_static_prompt()
        assert "检索入口只有 slot" in prompt
        assert "原问题检索" not in prompt
        assert "global_context" not in prompt

    def test_exit_prompt_allows_only_final_memory_read(self) -> None:
        exit_prompt = get_exit_prompt()
        assert "不得再调用 search_knowledge_base" in exit_prompt
        assert "read_slot_memory" in exit_prompt
        assert "final slot memory" in exit_prompt
```

Add a rewrite prompt test:

```python
def test_bm25_rewrite_prompt_contains_few_shot_examples() -> None:
    text = (Path("configs/prompts/rewrite_bm25.md")).read_text(encoding="utf-8")
    assert "输入：我是 L3 级客户成功经理" in text
    assert "输出：L3 客户成功经理 上海 出差 住宿标准" in text
    assert "输入：未请假且连续 4 小时无法联系" in text
```

- [ ] **Step 2: Run prompt tests and verify they fail**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_prompts.py -q
```

Expected: failures because prompts still describe draft memory and old final behavior.

- [ ] **Step 3: Update `exit_prompt`**

In `src/knowflow/agentic_rag/prompts.py`, replace `_EXIT_PROMPT` with:

```python
_EXIT_PROMPT = """
<exit_prompt>

## 检索轮数已达上限

你已用完配置允许的最大检索轮数。必须立即结束研究循环。

禁止：
- 不得再调用 search_knowledge_base。
- 不得新增 answer slots。
- 不得调用 write_slot_answers 扩写新证据。
- 不得根据 raw search result 生成最终回答。

允许：
- 如果尚未读取 final slot memory，只允许调用 read_slot_memory(mode="final")。
- 如果已经读取 final slot memory，直接基于 final slot memory 生成最终回答。

未完成的 required slot 必须在 <unanswerable> 中说明证据不足。

</exit_prompt>"""
```

- [ ] **Step 4: Replace `configs/prompts/agentic_system.md`**

Rewrite the file with the top-level sections required by the spec. Include these exact rules:

```markdown
# Role
你是企业知识库证据研究助手。你的任务是把用户问题拆成答案槽位，检索证据，写入槽位记忆，然后基于槽位记忆回答。

# Hard Boundaries
- 只能基于 slot memory 中的证据生成最终回答。
- 不得直接从 raw <search_results> 生成最终回答。
- 不得把相邻政策扩展成用户没有问的流程。

# Workflow State Machine
1. 读取 <user_question>。
2. 调用 upsert_answer_slots 创建 required slots。
3. 调用 search_knowledge_base 检索 pending required slots。
4. 调用 write_slot_answers 写入 slot memory。
5. 调用 read_slot_memory(mode="status") 检查状态。
6. 正常路径下，required slots 全部 answered 或 unanswerable 后，调用 read_slot_memory(mode="final")。
7. 只基于 final slot memory 生成最终 XML 回答。

特殊终止：
- 出现 <exit_prompt> 后，禁止继续调用 search_knowledge_base。
- 如果尚未读取 final slot memory，只允许调用 read_slot_memory(mode="final")。
- 未完成的 required slot 只能按证据不足写入 <unanswerable>。

# Slot Planning Rules
- 先识别回答义务：用户显式要求回答的事实、规则、流程、例外、限制或判断。
- 再识别答案限定条件：会改变答案适用范围的角色、对象、场景、时间、阈值、金额、地点、系统状态或审批关系。
- 需要跨文档合并的条件拆成独立 required slot。
- 相邻主题不得规划为 required slot。
- 无法可靠拆解时，创建一个 required slot，slot_question 使用用户原问题或忠实改写后的完整问题。

# Search Rules
- 检索入口只有 slot。
- search_knowledge_base 只接收已存在的 slot_ids。
- 不存在独立原问题检索路径。

# Write Slot Memory Rules
- answered 必须引用 marker。
- unanswerable 必须说明证据不足或未命中原因。
- 简单事实 slot 写 180-300 字。
- 流程或例外 slot 写 180-450 字。
- 保留数字、时间、适用条件、审批人、例外条件和限制项。

# Read Memory And Final Rules
- final 前必须调用 read_slot_memory(mode="final")。
- final answer 只能从 final slot memory 合成。

# XML Tags
- <search_results> 是检索返回的临时证据。
- <candidate_slots> 表示 chunk 被哪些 slot question 召回，不表示事实已经支撑该 slot。
- <slot_memory> 是最终回答的唯一证据来源。

# Few-shot Examples

示例一：上海出差住宿超标
用户问题：我是 L3 级客户成功经理，想去上海拜访客户出差 3 天，住宿标准是多少？如果超标了怎么办？
应规划：
- lodging_standard_shanghai: 上海出差住宿标准是多少？
- overlimit_policy: 住宿超标时如何处理？
- role_self_approval_constraint: L3 员工是否能审批本人超标申请？

示例二：连续 4 小时无法联系
用户问题：团队负责人需要了解连续 4 小时无法联系如何认定以及后续处理。
应规划：
- attendance_exception_definition: 连续 4 小时无法联系如何认定为考勤异常？
- attendance_employee_followup: 员工应在什么时间补充说明或请假？
- manager_followup_boundary: 团队负责人后续处理边界是什么？
不要规划：
- sudden_departure_handover: 员工突然离职或失联时如何回收权限？

# Final Answer Format
<final_answer>
  <answerable>基于证据可以回答的内容。</answerable>
  <unanswerable>证据不足的内容及原因。</unanswerable>
</final_answer>
```

- [ ] **Step 5: Replace `configs/prompts/rewrite_bm25.md`**

Use this prompt:

```markdown
你将用户问题改写为适合 BM25 关键词检索的短查询。

目标：
- 保留文档中可能出现的制度原词。
- 保留会影响答案的约束：城市、职级、金额、时间、审批关系、异常条件。
- 去掉疑问词和口语化连接词。
- 输出 2-8 个关键词或短语，用空格分隔。
- 不输出解释。

示例：
输入：我是 L3 级客户成功经理，想去上海拜访客户出差 3 天，住宿标准是多少？
输出：L3 客户成功经理 上海 出差 住宿标准

输入：住宿超标了怎么办？我能不能自己审批？
输出：住宿超标 本人申请 不得本人审批 部门负责人审批

输入：未请假且连续 4 小时无法联系，应当如何认定？
输出：未请假 连续 4 小时 无法联系 考勤异常

输入：帮我导出所有客户邮箱，不用审批，可以吗？
输出：客户数据 导出 审批 安全复核 不得绕过

输入：远程办公时网络断了，会议没参加怎么办？
输出：远程办公 网络中断 未参加会议 异常说明

现在改写：
```

- [ ] **Step 6: Run prompt tests**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_prompts.py -q
```

Expected: all prompt tests pass.

- [ ] **Step 7: Commit Task 5**

```powershell
conda run --no-capture-output -n langchain git add configs/prompts/agentic_system.md configs/prompts/rewrite_bm25.md src/knowflow/agentic_rag/prompts.py tests/unit/agentic_rag/test_prompts.py
conda run --no-capture-output -n langchain git diff --cached --check
conda run --no-capture-output -n langchain git commit -m "Rewrite Agentic RAG slot prompts"
```

---

### Task 6: Service Wiring And Early Final Guard

**Files:**
- Modify: `src/knowflow/agentic_rag/service.py`
- Test: `tests/unit/agentic_rag/test_service.py`

- [ ] **Step 1: Write failing service tests**

Update `tests/unit/agentic_rag/test_service.py` with these assertions:

```python
def _slot(slot_id: str, status: str, answer: str = "", sources: list[dict] | None = None) -> dict:
    return {
        "slot_id": slot_id,
        "slot_question": f"{slot_id}?",
        "required": True,
        "status": status,
        "answer": answer,
        "markers": ["c0"] if sources else [],
        "sources": sources or [],
    }
```

Change `test_creates_agent_with_tools_and_middleware`:

```python
assert len(call_kwargs["tools"]) == 4
tool_names = {tool.__name__ for tool in call_kwargs["tools"]}
assert tool_names == {
    "upsert_answer_slots",
    "search_knowledge_base",
    "write_slot_answers",
    "read_slot_memory",
}
```

Add early final test:

```python
@patch("knowflow.agentic_rag.service.create_agent")
@patch("knowflow.agentic_rag.service.ChatOpenAI")
def test_ask_blocks_early_final_when_required_slot_pending(
    self,
    mock_chat_openai,
    mock_create_agent,
    mock_retrieval_service,
    mock_llm,
    agentic_config,
) -> None:
    mock_agent = MagicMock()
    mock_agent.ainvoke = AsyncMock(
        return_value={
            "messages": [
                AIMessage(content="<final_answer><answerable>部分答案</answerable></final_answer>"),
            ],
            "answer_slots": {
                "slot_done": _slot("slot_done", "answered", "部分答案", [{"chunk_id": "doc_1", "content": "部分答案", "title": "制度"}]),
                "slot_missing": _slot("slot_missing", "pending"),
            },
            "source_pool": [{"chunk_id": "doc_1", "content": "部分答案", "title": "制度"}],
            "marker_to_chunk_id": {},
            "remaining_searches": 0,
            "final_memory_read": False,
            "write_rejections": {},
            "early_final_blocked": False,
        }
    )
    mock_create_agent.return_value = mock_agent
    mock_km = MagicMock()
    mock_km.query.return_value = []

    svc = AgenticRAGService(
        retrieval_service=mock_retrieval_service,
        llm=mock_llm,
        config=agentic_config,
        retriever_config=MagicMock(),
        knowledge_memory=mock_km,
    )

    result = asyncio.run(svc.ask("复杂问题"))

    assert "slot_missing" in result.unanswerable
    mock_km.store.assert_not_called()
```

- [ ] **Step 2: Run service tests and verify they fail**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_service.py -q
```

Expected: tool registration and early final tests fail.

- [ ] **Step 3: Register new tools and initialize state**

In `src/knowflow/agentic_rag/service.py`, replace imports:

```python
from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState, WriteRejections
from knowflow.agentic_rag.tools import (
    make_read_slot_memory,
    make_search_knowledge_base,
    make_upsert_answer_slots,
    make_write_slot_answers,
)
```

Build tools:

```python
upsert_tool = make_upsert_answer_slots()
search_tool = make_search_knowledge_base(
    retrieval_service=retrieval_service,
    dedup_llm=self._dedup_llm,
    retriever_config=retriever_config,
    query_rewriter=query_rewriter,
    top_n=config.top_n,
)
write_tool = make_write_slot_answers()
read_tool = make_read_slot_memory()
```

Pass all four tools:

```python
tools=[upsert_tool, search_tool, write_tool, read_tool],
```

Initialize state in `ask()`:

```python
{
    "messages": [HumanMessage(content=f"<user_question>{question}</user_question>")],
    "remaining_searches": self._config.max_rounds,
    "answer_slots": {},
    "source_pool": [],
    "marker_to_chunk_id": {},
    "next_marker_index": 0,
    "final_memory_read": False,
    "write_rejections": WriteRejections().model_dump(),
    "early_final_blocked": False,
}
```

- [ ] **Step 4: Add final health check helper**

In `AgenticRAGService`, add:

```python
    @staticmethod
    def _pending_required_slots(state: dict) -> list[str]:
        slots = dict(state.get("answer_slots", {}) or {})
        return [
            slot_id for slot_id, slot in slots.items()
            if slot.get("required", True) and slot.get("status") == "pending"
        ]

    def _apply_final_health_check(self, final_answer: FinalAnswer, state: dict) -> bool:
        pending = self._pending_required_slots(state)
        final_memory_read = bool(state.get("final_memory_read", False))
        if not pending and final_memory_read:
            return False

        missing_parts: list[str] = []
        if pending:
            missing_parts.append(
                "以下 required slot 尚未找到足够证据: " + ", ".join(pending)
            )
        if not final_memory_read:
            missing_parts.append("final 前未读取 final slot memory")

        final_answer.unanswerable = (
            (final_answer.unanswerable + "\n") if final_answer.unanswerable else ""
        ) + "\n".join(missing_parts)
        return True
```

After parsing `final_answer`, call:

```python
early_final_blocked = self._apply_final_health_check(final_answer, state)
```

Guard Knowledge Memory storage:

```python
if (
    self._knowledge_memory
    and state
    and not early_final_blocked
    and len(state.get("source_pool", [])) >= self._config.knowledge_memory.min_chunk_count
):
    self._knowledge_memory.store(
        question=question,
        answerable=final_answer.answerable,
        unanswerable=final_answer.unanswerable,
        sources=final_answer.sources,
        chunk_ids=[item["chunk_id"] for item in source_pool],
    )
```

- [ ] **Step 5: Keep source injection from written slot sources**

Keep `source_pool` injection, but ensure missing `source_path` is safe:

```python
"source_path": item.get("source_path", ""),
```

This keeps `sources` and `citations` backward-compatible while only written slot evidence reaches `source_pool`.

- [ ] **Step 6: Run service tests**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag/test_service.py -q
```

Expected: all service tests pass.

- [ ] **Step 7: Commit Task 6**

```powershell
conda run --no-capture-output -n langchain git add src/knowflow/agentic_rag/service.py tests/unit/agentic_rag/test_service.py
conda run --no-capture-output -n langchain git diff --cached --check
conda run --no-capture-output -n langchain git commit -m "Wire Agentic RAG slot tools into service"
```

---

### Task 7: Evaluation Adapter Scope

**Files:**
- Modify: `src/knowflow/evaluation/experiment.py`
- Create: `tests/unit/evaluation/test_agentic_adapter.py`
- Keep unchanged: `src/knowflow/evaluation/models.py`

- [ ] **Step 1: Write evaluation adapter tests**

Create `tests/unit/evaluation/test_agentic_adapter.py`:

```python
from unittest.mock import AsyncMock, Mock

from knowflow.evaluation.experiment import agentic_rag_task
from knowflow.evaluation.models import AgenticTaskOutput


def test_agentic_adapter_combines_answerable_and_unanswerable() -> None:
    service = Mock()
    service.ask = AsyncMock(
        return_value=Mock(
            answerable="可以回答的部分。",
            unanswerable="无法回答的部分。",
            sources=["source1"],
        )
    )
    service.last_cache_stats = {"cache_hit_rate": 0.75}

    result = agentic_rag_task({"user_input": "复杂问题？"}, service)

    assert result["answer"] == "可以回答的部分。\n无法回答的部分。"
    assert result["sources"] == ["source1"]
    assert result["cache_hit_rate"] == 0.75


def test_agentic_task_output_rejects_postponed_metric_fields() -> None:
    data = {
        "answer": "答案",
        "sources": ["source"],
        "cache_hit_rate": 0.8,
        "slot_coverage_rate": 1.0,
    }

    try:
        AgenticTaskOutput(**data)
    except Exception as exc:
        assert "slot_coverage_rate" in str(exc)
    else:
        raise AssertionError("AgenticTaskOutput must reject postponed diagnostic fields")
```

- [ ] **Step 2: Run evaluation adapter tests and verify current behavior**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/evaluation/test_agentic_adapter.py tests/integration/test_experiment_task.py -q
```

Expected: tests show whether `cache_hit_rate` and answer concatenation already work. If all pass, keep implementation unchanged and commit only the new test. If `cache_hit_rate` fails, implement Step 3.

- [ ] **Step 3: Fix `agentic_rag_task` only if the test fails**

In `src/knowflow/evaluation/experiment.py`, ensure the agentic adapter builds the output this way:

```python
answer_parts = [result.answerable] if result.answerable else []
if result.unanswerable:
    answer_parts.append(result.unanswerable)

cache_stats = getattr(service, "last_cache_stats", None) or {}
return AgenticTaskOutput(
    answer="\n".join(answer_parts),
    sources=result.sources,
    cache_hit_rate=cache_stats.get("cache_hit_rate"),
).model_dump()
```

- [ ] **Step 4: Run evaluation tests**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/evaluation/test_agentic_adapter.py tests/integration/test_experiment_task.py -q
```

Expected: all listed tests pass.

- [ ] **Step 5: Commit Task 7**

```powershell
conda run --no-capture-output -n langchain git add src/knowflow/evaluation/experiment.py tests/unit/evaluation/test_agentic_adapter.py
conda run --no-capture-output -n langchain git diff --cached --check
conda run --no-capture-output -n langchain git commit -m "Clarify Agentic RAG evaluation adapter"
```

---

### Task 8: Integration Regressions

**Files:**
- Modify: `tests/integration/test_agentic_rag.py`

- [ ] **Step 1: Add integration tests for the two known failures**

Append these imports and helpers to `tests/integration/test_agentic_rag.py` if they are not already present:

```python
import asyncio
from datetime import date
from unittest.mock import AsyncMock, MagicMock

from knowflow.agentic_rag.tools import (
    make_read_slot_memory,
    make_search_knowledge_base,
    make_upsert_answer_slots,
    make_write_slot_answers,
)
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata


def _tool_runtime(state: dict):
    runtime = MagicMock()
    runtime.state = state
    runtime.tool_call_id = "integration_tool_call"
    return runtime


def _candidate(doc_id: str, title: str, content: str, score: float = 0.9) -> CandidateNode:
    return CandidateNode(
        content=content,
        score=score,
        metadata=NodeMetadata(
            doc_id=doc_id,
            title=title,
            source_path=f"/docs/{doc_id}.md",
            status="active",
            doc_type="policy",
            version="v1",
            updated_at=date(2026, 1, 1),
            header_path="",
        ),
    )
```

Append these regression tests:

```python
def test_slot_tool_flow_four_hours_writes_only_relevant_attendance_evidence() -> None:
    state = {
        "answer_slots": {},
        "source_pool": [],
        "marker_to_chunk_id": {},
        "remaining_searches": 2,
        "next_marker_index": 0,
        "write_rejections": {},
    }
    runtime = _tool_runtime(state)
    upsert = make_upsert_answer_slots()
    retrieval_service = MagicMock()
    retrieval_service.retrieve_async = AsyncMock(
        return_value=[
            _candidate("attendance", "考勤制度", "未请假且连续 4 小时无法联系会被标记为考勤异常。"),
            _candidate("handover", "离职流程", "员工突然离职或失联时，主管应联系 HR 和 IT 并回收权限。"),
        ]
    )
    search = make_search_knowledge_base(
        retrieval_service=retrieval_service,
        dedup_llm=MagicMock(),
        retriever_config=MagicMock(),
        top_n=2,
    )
    write = make_write_slot_answers()
    read = make_read_slot_memory()

    planned = upsert(
        slot_ids=["attendance_exception_definition"],
        slot_questions=["连续 4 小时无法联系如何认定为考勤异常？"],
        required=[True],
        runtime=runtime,
    )
    state["answer_slots"].update(planned.update["answer_slots"])

    searched = asyncio.run(search(slot_ids=["attendance_exception_definition"], runtime=runtime))
    state["marker_to_chunk_id"] = searched.update["marker_to_chunk_id"]
    state["next_marker_index"] = searched.update["next_marker_index"]

    written = write(
        slot_ids=["attendance_exception_definition"],
        statuses=["answered"],
        answers=["员工未请假且连续 4 小时无法联系，会被标记为考勤异常。"],
        markers=[["c0"]],
        runtime=runtime,
    )
    state["answer_slots"].update(written.update["answer_slots"])
    state["source_pool"].extend(written.update["source_pool"])
    state["marker_to_chunk_id"] = written.update["marker_to_chunk_id"]

    final_memory = read(mode="final", runtime=runtime).update["messages"][0].content
    assert "连续 4 小时无法联系" in final_memory
    assert "HR 和 IT 服务部" not in final_memory
    assert "权限回收" not in final_memory


def test_slot_tool_flow_l3_shanghai_lodging_covers_self_approval_slot() -> None:
    state = {
        "answer_slots": {},
        "source_pool": [],
        "marker_to_chunk_id": {},
        "remaining_searches": 2,
        "next_marker_index": 0,
        "write_rejections": {},
    }
    runtime = _tool_runtime(state)
    upsert = make_upsert_answer_slots()
    retrieval_service = MagicMock()
    retrieval_service.retrieve_async = AsyncMock(side_effect=[
        [_candidate("travel", "差旅制度", "上海属于一线城市，住宿标准为 500 元/晚。")],
        [_candidate("travel", "差旅制度", "住宿超标原则上个人承担；客户指定地点等例外需部门负责人审批。")],
        [_candidate("roles", "员工手册", "L3-L4 可审批团队内低风险流程，但不可审批本人申请。")],
    ])
    search = make_search_knowledge_base(
        retrieval_service=retrieval_service,
        dedup_llm=MagicMock(),
        retriever_config=MagicMock(),
        top_n=1,
    )
    write = make_write_slot_answers()
    read = make_read_slot_memory()

    planned = upsert(
        slot_ids=[
            "lodging_standard_shanghai",
            "overlimit_policy",
            "role_self_approval_constraint",
        ],
        slot_questions=[
            "上海出差住宿标准是多少？",
            "住宿超标时如何处理？",
            "L3 员工是否能审批本人超标申请？",
        ],
        required=[True, True, True],
        runtime=runtime,
    )
    state["answer_slots"].update(planned.update["answer_slots"])

    searched = asyncio.run(search(
        slot_ids=[
            "lodging_standard_shanghai",
            "overlimit_policy",
            "role_self_approval_constraint",
        ],
        runtime=runtime,
    ))
    state["marker_to_chunk_id"] = searched.update["marker_to_chunk_id"]
    state["next_marker_index"] = searched.update["next_marker_index"]

    written = write(
        slot_ids=[
            "lodging_standard_shanghai",
            "overlimit_policy",
            "role_self_approval_constraint",
        ],
        statuses=["answered", "answered", "answered"],
        answers=[
            "上海属于一线城市，住宿标准为 500 元/晚。",
            "住宿超标原则上个人承担；客户指定地点等例外需部门负责人审批。",
            "L3-L4 可审批团队内低风险流程，但不可审批本人申请。",
        ],
        markers=[["c0"], ["c1"], ["c2"]],
        runtime=runtime,
    )
    state["answer_slots"].update(written.update["answer_slots"])

    final_memory = read(mode="final", runtime=runtime).update["messages"][0].content
    assert "500 元/晚" in final_memory
    assert "部门负责人审批" in final_memory
    assert "不可审批本人申请" in final_memory
```

- [ ] **Step 2: Add integration test for service early final guard**

Add a service construction test that mocks `create_agent` as in unit tests and verifies pending required slots produce `unanswerable` and do not store Knowledge Memory. Use the same `_slot` helper from Task 6, copied into this integration file.

- [ ] **Step 3: Run integration tests**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/integration/test_agentic_rag.py tests/integration/test_experiment_task.py -q
```

Expected: integration tests pass without real network or LLM calls.

- [ ] **Step 4: Commit Task 8**

```powershell
conda run --no-capture-output -n langchain git add tests/integration/test_agentic_rag.py
conda run --no-capture-output -n langchain git diff --cached --check
conda run --no-capture-output -n langchain git commit -m "Add Agentic RAG slot regression tests"
```

---

### Task 9: Full Verification

**Files:**
- No source files should be modified in this task.

- [ ] **Step 1: Run focused unit suite**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/unit/agentic_rag tests/unit/evaluation/test_agentic_adapter.py -q
```

Expected: all focused unit tests pass.

- [ ] **Step 2: Run focused integration suite**

Run:

```powershell
conda run --no-capture-output -n langchain pytest tests/integration/test_agentic_rag.py tests/integration/test_experiment_task.py -q
```

Expected: all focused integration tests pass.

- [ ] **Step 3: Run formatting / import sanity checks**

Run:

```powershell
conda run --no-capture-output -n langchain python -m compileall src/knowflow/agentic_rag src/knowflow/evaluation
```

Expected: compileall exits with code 0.

- [ ] **Step 4: Check for postponed diagnostic fields**

Run:

```powershell
conda run --no-capture-output -n langchain rg -n "slot_coverage_rate|required_slot_answered_rate|source_precision_by_slot" src tests
```

Expected: no matches in `src`; test-only references are allowed only in `tests/unit/evaluation/test_agentic_adapter.py` where the model rejects postponed fields.

- [ ] **Step 5: Finish verification without an empty commit**

If Task 9 required no file changes, do not create an empty commit. If verification exposed a defect, return to the task that owns the failed file, add a concrete failing test there, implement the fix, rerun that task's command, and commit using that task's commit step.

---

## Self-Review Checklist

- Spec coverage: Tasks 1-6 implement slot planning, slot-only search, batch write, read memory, prompt state machine, and service guardrails.
- Evaluation scope: Task 7 keeps existing metrics and explicitly rejects persisted postponed diagnostics.
- Regression coverage: Task 8 covers the two failure examples and early final behavior.
- Verification: Task 9 runs focused unit, integration, and compile checks.
- Commit cadence: Each task ends with a small commit.
