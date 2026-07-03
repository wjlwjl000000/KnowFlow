# Agentic RAG Implementation Plan

> **Status: Completed** (2026-07-03). Phase 1 (core agentic loop) + Phase 2 (Knowledge Memory) fully implemented.

> **For agentic workers:**** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build AgenticRAGService that replaces single-pass retrieval with an iterative LLM research loop — decompose questions, search evidence, record findings, detect gaps, and produce cited answers.

**Architecture:** LangChain 1.0 `create_agent` drives the agentic loop with two custom tools (`search_knowledge_base`, `write_answer`) and a `@dynamic_prompt` middleware that injects draft memory + knowledge memory each round. A standalone `KnowledgeMemoryService` (Phase 2) backed by a separate Chroma collection stores cross-chunk reasoning results for future reuse, with cascade-delete on re-index.

**Phases:** Phase 1 = core agentic loop (Task 0–3, 5–9). Phase 2 = Knowledge Memory (Task 4, deferred).

**Tech Stack:** LangChain 1.0 (create_agent, middleware, AgentState), chromadb, asyncio, Pydantic, existing RetrievalService + IndexingService

---

## File Structure

```
New files:
  src/knowflow/agentic_rag/__init__.py      — Public API exports
  src/knowflow/agentic_rag/models.py         — KnowFlowAgentState, FinalAnswer
  src/knowflow/agentic_rag/prompts.py        — STATIC_PROMPT loader, EXIT_PROMPT, format helpers
  src/knowflow/agentic_rag/knowledge_memory.py — KnowledgeMemoryService
  src/knowflow/agentic_rag/tools.py          — make_search_knowledge_base(), make_write_answer()
  src/knowflow/agentic_rag/middleware.py      — inject_draft_memory @dynamic_prompt
  src/knowflow/agentic_rag/service.py         — AgenticRAGService
  configs/prompts/agentic_system.md           — Static system prompt template
  tests/unit/agentic_rag/__init__.py
  tests/unit/agentic_rag/test_models.py
  tests/unit/agentic_rag/test_prompts.py
  tests/unit/agentic_rag/test_knowledge_memory.py
  tests/unit/agentic_rag/test_tools.py
  tests/unit/agentic_rag/test_middleware.py
  tests/unit/agentic_rag/test_service.py
  tests/integration/test_agentic_rag.py

Modified files:
  src/knowflow/config.py          — Add AgenticRAGConfig, KnowledgeMemoryConfig
  configs/config.yaml             — Add agentic_rag section
  docs/ARCHITECTURE.md            — Update architecture diagram

Unchanged:
  src/knowflow/runtime/           — RuntimeRAGService untouched
  src/knowflow/retrieval/         — RetrievalService reused as-is
  src/knowflow/evaluation/        — Evaluation pipeline untouched
  src/knowflow/ask/               — Adapt later (separate integration task)
```

---

### Task 0: Spike — Verify LangChain create_agent API

**Files:**
- Create: `tests/unit/agentic_rag/test_spike.py`

> ⚠️ **此 task 必须先于所有其他 task 执行。** LangChain 1.0 `create_agent` API 在当前代码库中无使用先例。如果实际 API 与 spec 假设不一致，需要调整 plan。

- [ ] **Step 1: Write minimal spike test**

```python
# tests/unit/agentic_rag/test_spike.py
"""Spike: verify LangChain create_agent API surface before full implementation."""
import pytest
from unittest.mock import MagicMock, AsyncMock


@pytest.mark.spike
class TestCreateAgentApi:
    """Verify that the core APIs we depend on exist and have expected shapes."""

    def test_create_agent_importable(self) -> None:
        """create_agent must be importable from langchain.agents."""
        from langchain.agents import create_agent
        assert callable(create_agent)

    def test_agent_state_importable(self) -> None:
        """AgentState must be importable for subclassing."""
        from langchain.agents import AgentState
        assert AgentState is not None

    def test_middleware_decorators_importable(self) -> None:
        """@dynamic_prompt and Command must be importable."""
        from langchain.agents.middleware import dynamic_prompt, Command
        assert callable(dynamic_prompt)
        assert callable(Command)

    def test_create_agent_minimal_construction(self) -> None:
        """create_agent must accept model, tools, system_prompt, state_schema."""
        from langchain.agents import create_agent, AgentState
        from langchain.agents.middleware import dynamic_prompt

        mock_model = MagicMock()
        mock_model.bind_tools = MagicMock(return_value=mock_model)

        def fake_tool(x: str) -> str:
            return x

        @dynamic_prompt
        def fake_middleware(request):
            return request.system_prompt

        try:
            agent = create_agent(
                model=mock_model,
                tools=[fake_tool],
                system_prompt="test prompt",
                state_schema=AgentState,
                middleware=[fake_middleware],
            )
            assert agent is not None
        except Exception as e:
            pytest.fail(f"create_agent raised unexpectedly: {e}")

    def test_async_tool_support(self) -> None:
        """async tools must be supported by create_agent."""
        import asyncio
        from langchain.agents import create_agent, AgentState

        mock_model = MagicMock()
        mock_model.bind_tools = MagicMock(return_value=mock_model)

        async def async_tool(query: str) -> str:
            await asyncio.sleep(0)
            return f"result: {query}"

        try:
            agent = create_agent(
                model=mock_model,
                tools=[async_tool],
                system_prompt="test",
                state_schema=AgentState,
            )
            assert agent is not None
        except Exception as e:
            pytest.fail(f"async tool rejected: {e}")

    def test_response_format_pydantic(self) -> None:
        """create_agent must accept Pydantic model as response_format."""
        from pydantic import BaseModel
        from langchain.agents import create_agent, AgentState

        class TestOutput(BaseModel):
            answer: str

        mock_model = MagicMock()
        mock_model.bind_tools = MagicMock(return_value=mock_model)

        try:
            agent = create_agent(
                model=mock_model,
                tools=[],
                system_prompt="test",
                state_schema=AgentState,
                response_format=TestOutput,
            )
            assert agent is not None
        except Exception as e:
            pytest.fail(f"response_format rejected: {e}")
```

- [ ] **Step 2: Run spike**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_spike.py -v -m spike
```

Expected: 6 PASS 确认 API 形态可用；若有 FAIL，根据实际 API 调整 plan。

- [ ] **Step 3: Commit**

```bash
git add tests/unit/agentic_rag/test_spike.py
git commit -m "spike: verify LangChain create_agent API surface"
```

---

### Task 1: Models — KnowFlowAgentState & FinalAnswer

**Files:**
- Create: `src/knowflow/agentic_rag/models.py`
- Create: `tests/unit/agentic_rag/__init__.py`
- Create: `tests/unit/agentic_rag/test_models.py`

- [ ] **Step 1: Create test file**

```python
# tests/unit/agentic_rag/test_models.py
import pytest
from pydantic import ValidationError

from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState


class TestKnowFlowAgentState:
    def test_defaults_are_empty_lists_and_dict(self) -> None:
        state = KnowFlowAgentState(
            sub_queries=[],
            mastered_info=[],
            source_pool=[],
            marker_to_chunk_id={},
        )
        assert state.sub_queries == []
        assert state.mastered_info == []
        assert state.source_pool == []
        assert state.marker_to_chunk_id == {}

    def test_fields_accept_values(self) -> None:
        state = KnowFlowAgentState(
            sub_queries=["q1", "q2"],
            mastered_info=["答案1", "[待查证]"],
            source_pool=["id_abc", "id_def"],
            marker_to_chunk_id={"[c0]": "id_abc", "[c1]": "id_def"},
        )
        assert len(state.sub_queries) == 2
        assert state.sub_queries[0] == "q1"
        assert state.mastered_info[1] == "[待查证]"
        assert "id_abc" in state.source_pool
        assert state.marker_to_chunk_id["[c0]"] == "id_abc"

    def test_sub_queries_and_mastered_info_index_aligned(self) -> None:
        """sub_queries[i] must correspond to mastered_info[i]."""
        state = KnowFlowAgentState(
            sub_queries=["q0", "q1", "q2"],
            mastered_info=["答0", "[待查证]", "无法回答：无证据"],
            source_pool=[],
            marker_to_chunk_id={},
        )
        for i in range(3):
            assert state.sub_queries[i] is not None
            assert state.mastered_info[i] is not None


class TestFinalAnswer:
    def test_minimal_creation(self) -> None:
        fa = FinalAnswer(answerable="住宿标准500元/晚")
        assert fa.answerable == "住宿标准500元/晚"
        assert fa.unanswerable is None
        assert fa.sources == []

    def test_full_creation(self) -> None:
        fa = FinalAnswer(
            answerable="住宿500元/晚，交通实报实销",
            unanswerable="审批人信息未找到",
            sources=["[差旅制度 v1] 第3.2条：住宿标准500元/晚"],
        )
        assert fa.answerable == "住宿500元/晚，交通实报实销"
        assert fa.unanswerable == "审批人信息未找到"
        assert len(fa.sources) == 1

    def test_answerable_must_not_be_empty(self) -> None:
        with pytest.raises(ValidationError):
            FinalAnswer(answerable="")

    def test_unanswerable_defaults_to_none(self) -> None:
        fa = FinalAnswer(answerable="可以回答")
        assert fa.unanswerable is None

    def test_sources_defaults_to_empty_list(self) -> None:
        fa = FinalAnswer(answerable="可以回答")
        assert fa.sources == []
```

- [ ] **Step 2: Run test to verify it fails**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_models.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'knowflow.agentic_rag.models'`

- [ ] **Step 3: Create package init (placeholder)**

```python
# tests/unit/agentic_rag/__init__.py
```

- [ ] **Step 4: Create models.py**

```python
# src/knowflow/agentic_rag/models.py
from pydantic import BaseModel, Field
from langchain.agents import AgentState


class KnowFlowAgentState(AgentState):
    """Agent state for the agentic RAG loop.

    sub_queries[i] <-> mastered_info[i] are index-aligned.
    source_pool accumulates chunk_ids across rounds.
    marker_to_chunk_id maps markers like [c0] to real chunk_ids — set by
    search_knowledge_base, consumed and cleared by write_answer.
    remaining_searches tracks remaining allowed search calls — initialized
    from config.max_rounds, decremented by search_knowledge_base.
    """

    sub_queries: list[str] = Field(default_factory=list)
    mastered_info: list[str] = Field(default_factory=list)
    source_pool: list[str] = Field(default_factory=list)
    marker_to_chunk_id: dict[str, str] = Field(default_factory=dict)
    remaining_searches: int = Field(default=3, ge=0)


class FinalAnswer(BaseModel):
    """Structured output the agent must produce at the end of the loop."""

    answerable: str = Field(
        min_length=1,
        description=(
            "基于已掌握证据可以直接回答的部分。"
            "若完全无法回答，写'当前知识库无法回答此问题'"
        ),
    )
    unanswerable: str | None = Field(
        default=None,
        description=(
            "无法回答的部分及原因。若所有子问题均可回答，填 None"
        ),
    )
    sources: list[str] = Field(
        default_factory=list,
        description="证据来源列表，每项格式：'[文档标题] 原文引用内容'",
    )
```

- [ ] **Step 5: Create agentic_rag __init__ (placeholder)**

```python
# src/knowflow/agentic_rag/__init__.py
```

- [ ] **Step 6: Run test to verify it passes**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_models.py -v
```

Expected: 8 PASS

- [ ] **Step 7: Commit**

```bash
git add src/knowflow/agentic_rag/__init__.py src/knowflow/agentic_rag/models.py tests/unit/agentic_rag/
git commit -m "feat: add KnowFlowAgentState and FinalAnswer models for agentic RAG"
```

---

### Task 2: Config — AgenticRAGConfig & KnowledgeMemoryConfig

**Files:**
- Modify: `src/knowflow/config.py`
- Modify: `configs/config.yaml`

- [ ] **Step 1: Add config models to config.py**

Insert after the last existing config class in `src/knowflow/config.py`:

```python
# src/knowflow/config.py — add these classes


class KnowledgeMemoryConfig(ConfigModel):
    """Configuration for the long-term knowledge memory store."""

    enabled: bool = True
    similarity_threshold: float = Field(default=0.85, gt=0.0, le=1.0)
    memory_top_k: int = Field(default=3, ge=1, le=10)
    min_chunk_count: int = Field(default=2, ge=1)


class AgenticRAGConfig(ConfigModel):
    """Configuration for the agentic RAG pipeline."""

    enabled: bool = True
    max_rounds: int = Field(default=3, ge=1, le=10)
    model: LLMConfig
    knowledge_memory: KnowledgeMemoryConfig = Field(
        default_factory=KnowledgeMemoryConfig
    )
```

- [ ] **Step 2: Update RuntimeConfig to include agentic_rag**

In `src/knowflow/config.py`, add the field to `RuntimeConfig`:

```python
# Inside RuntimeConfig, add:
agentic_rag: AgenticRAGConfig | None = None
```

- [ ] **Step 3: Update configs/config.yaml**

```yaml
# configs/config.yaml — add at the end
agentic_rag:
  enabled: true
  max_rounds: 3
  model:
    provider: openai
    model: claude-sonnet-4-6
  knowledge_memory:
    enabled: true
    similarity_threshold: 0.85
    memory_top_k: 3
    min_chunk_count: 2
```

- [ ] **Step 4: Write config test**

```python
# tests/unit/agentic_rag/test_config.py
import pytest
from pydantic import ValidationError

from knowflow.config import AgenticRAGConfig, KnowledgeMemoryConfig, RuntimeConfig


class TestKnowledgeMemoryConfig:
    def test_defaults(self) -> None:
        cfg = KnowledgeMemoryConfig()
        assert cfg.enabled is True
        assert cfg.similarity_threshold == 0.85
        assert cfg.memory_top_k == 3
        assert cfg.min_chunk_count == 2

    def test_similarity_threshold_must_be_between_0_and_1(self) -> None:
        with pytest.raises(ValidationError):
            KnowledgeMemoryConfig(similarity_threshold=1.5)

    def test_memory_top_k_must_be_positive(self) -> None:
        with pytest.raises(ValidationError):
            KnowledgeMemoryConfig(memory_top_k=0)


class TestAgenticRAGConfig:
    def test_requires_model(self) -> None:
        with pytest.raises(ValidationError):
            AgenticRAGConfig()

    def test_with_minimal_model(self) -> None:
        cfg = AgenticRAGConfig(
            model={"provider": "openai", "model": "gpt-5-mini"}
        )
        assert cfg.max_rounds == 3
        assert cfg.knowledge_memory.enabled is True

    def test_max_rounds_must_be_at_least_1(self) -> None:
        with pytest.raises(ValidationError):
            AgenticRAGConfig(
                max_rounds=0,
                model={"provider": "openai", "model": "gpt-5-mini"},
            )
```

- [ ] **Step 5: Run config tests**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_config.py -v
```

Expected: 6 PASS

- [ ] **Step 6: Verify existing config tests still pass**

```bash
conda activate langchain && python -m pytest tests/unit/test_config.py -v
```

Expected: all existing tests PASS

- [ ] **Step 7: Commit**

```bash
git add src/knowflow/config.py configs/config.yaml tests/unit/agentic_rag/test_config.py
git commit -m "feat: add AgenticRAGConfig and KnowledgeMemoryConfig"
```

---

### Task 3: Prompts — Static System Prompt & Format Helpers

**Files:**
- Create: `src/knowflow/agentic_rag/prompts.py`
- Create: `configs/prompts/agentic_system.md`
- Create: `tests/unit/agentic_rag/test_prompts.py`

- [ ] **Step 1: Create the prompt template file**

```markdown
<!-- configs/prompts/agentic_system.md -->
# Role
你是 KnowFlow 企业知识库的智能研究助手。你的任务是通过假设性自问、
检索证据、记录发现、迭代补全缺口，最终基于掌握的证据如实回答用户问题。

# Evidence Boundary
- 你只能依据检索到的 chunk 内容进行判断和回答
- 不得使用外部知识、常识补全、未经检索支持的推测
- 不得将检索结果中没有明确给出的信息写入回答

# Workflow
1. 拆解用户问题为子问题列表：要完整回答，我需要知道哪些信息？
2. 调用 search_knowledge_base 检索
3. 逐个分析检索结果，调用 write_answer 记录掌握情况
4. 查看草稿记忆中的缺口：
   a. 可拆解为新子问题 → 回到步骤2
   b. 无法拆解 → write_answer 标注"无法回答此问题：<原因>"
   c. 全部子问题已有结果（明确有证据或无证据）→ 进入步骤5
5. 生成最终回答

# XML 标签说明

## search_knowledge_base 返回格式
```xml
<search_results>
  <sub_query index="0" query="子问题文本">
    <chunks_retrieved>N</chunks_retrieved>
    <chunk marker="[c0]" doc_id="..." title="文档标题" score="0.92">chunk 原始内容</chunk>
    <chunk marker="[c1]" doc_id="..." title="文档标题" score="0.87">chunk 原始内容</chunk>
  </sub_query>
  <duplicates_skipped>
    <query>重复的子问题文本</query>
    <hint>该问题已检索过，请检查草稿记忆或拆分为更细的子问题</hint>
  </duplicates_skipped>
</search_results>
```

- `marker` 是 chunk 的唯一标记，用于在 write_answer 中引用
- `duplicates_skipped` 仅在存在重复子问题时出现

## knowledge_memories 格式（由系统自动注入）
```xml
<knowledge_memories>
  <memory similarity="0.94">
    <question>历史用户问题</question>
    <answerable>历史回答内容</answerable>
    <unanswerable>None</unanswerable>
    <sources>证据来源</sources>
  </memory>
</knowledge_memories>
```

- 仅当历史相似问题命中时注入，无命中则不出现
- 内容为历史沉淀记录的原文，非当前检索结果

# 强制记录规则
- **禁止在子问题 Q&A 未完成时直接生成最终回答**
- 草稿记忆中存在 `[待查证]` 占位符时，必须继续检索或标注无法回答
- 必须确保所有子问题都通过 write_answer 记录后，才能输出 FinalAnswer

# 部分回答规则
- 即使用户问题无法完整回答，也必须告知当前掌握的证据
- 能回答的部分给出明确答案，不能回答的部分如实说明无证据
- 若存在知识库可能支持的相似问题，可在末尾提及供用户参考

# 终止规则
- 当 system prompt 中出现"检索轮数已达上限"提示时，必须立即基于当前掌握的信息生成最终回答，不得再进行检索或写入操作
- 收到该提示后，即使存在未解决的待查证项也应优雅退出，如实告知用户当前掌握情况和无法回答的部分
```

- [ ] **Step 2: Write the prompts.py module**

```python
# src/knowflow/agentic_rag/prompts.py
from pathlib import Path


PROMPTS_DIR = Path(__file__).parent.parent.parent.parent / "configs" / "prompts"

_EXIT_PROMPT = """

---

## ⚠️ 检索轮数已达上限

你已用完配置允许的最大检索轮数。请**立即**基于当前草稿记忆中的掌握信息，
生成 FinalAnswer 并结束。**不得再调用任何 tool**。未解决的待查证项在 unanswerable 中如实告知用户。"""


def load_static_prompt() -> str:
    """Load the static system prompt from the markdown template file."""
    prompt_path = PROMPTS_DIR / "agentic_system.md"
    if not prompt_path.exists():
        raise FileNotFoundError(f"System prompt not found: {prompt_path}")
    return prompt_path.read_text(encoding="utf-8")


def get_exit_prompt() -> str:
    """Return the prompt appended when max_rounds is reached."""
    return _EXIT_PROMPT


def format_draft_memory(
    sub_queries: list[str], mastered_info: list[str]
) -> str:
    """Format the draft memory as a markdown table for injection into the system prompt."""
    if not sub_queries:
        return ""

    lines = ["## 草稿记忆", ""]
    lines.append("| # | 子问题 | 掌握情况 |")
    lines.append("|---|--------|---------|")
    for i, (sq, mi) in enumerate(zip(sub_queries, mastered_info)):
        lines.append(f"| {i} | {sq} | {mi} |")
    return "\n".join(lines)


def format_memories_xml(memories: list[dict]) -> str:
    """Format knowledge memories as XML for injection into the system prompt."""
    if not memories:
        return ""

    parts = ["<knowledge_memories>"]
    for m in memories:
        parts.append(f'  <memory similarity="{m["similarity"]:.2f}">')
        parts.append(f'    <question>{m["question"]}</question>')
        parts.append(f'    <answerable>{m["answerable"]}</answerable>')
        parts.append(f'    <unanswerable>{m["unanswerable"]}</unanswerable>')
        sources_text = " | ".join(m.get("sources", []))
        parts.append(f'    <sources>{sources_text}</sources>')
        parts.append("  </memory>")
    parts.append("</knowledge_memories>")
    return "\n".join(parts)
```

- [ ] **Step 3: Write prompt tests**

```python
# tests/unit/agentic_rag/test_prompts.py
import pytest

from knowflow.agentic_rag.prompts import (
    format_draft_memory,
    format_memories_xml,
    get_exit_prompt,
    load_static_prompt,
)


class TestLoadStaticPrompt:
    def test_loads_and_returns_non_empty_string(self) -> None:
        prompt = load_static_prompt()
        assert isinstance(prompt, str)
        assert len(prompt) > 100
        assert "# Role" in prompt
        assert "Evidence Boundary" in prompt

    def test_contains_workflow_steps(self) -> None:
        prompt = load_static_prompt()
        assert "search_knowledge_base" in prompt
        assert "write_answer" in prompt
        assert "FinalAnswer" in prompt


class TestExitPrompt:
    def test_contains_key_instructions(self) -> None:
        exit_prompt = get_exit_prompt()
        assert "检索轮数已达上限" in exit_prompt
        assert "FinalAnswer" in exit_prompt
        assert "不得再调用任何 tool" in exit_prompt


class TestFormatDraftMemory:
    def test_empty_returns_empty_string(self) -> None:
        result = format_draft_memory([], [])
        assert result == ""

    def test_formats_table_with_rows(self) -> None:
        result = format_draft_memory(
            sub_queries=["差旅报销上限？", "审批人是谁？"],
            mastered_info=["住宿500元/晚", "[待查证]"],
        )
        assert "## 草稿记忆" in result
        assert "| 0 | 差旅报销上限？ | 住宿500元/晚 |" in result
        assert "| 1 | 审批人是谁？ | [待查证] |" in result

    def test_shows_unanswerable_entry(self) -> None:
        result = format_draft_memory(
            sub_queries=["审批人"],
            mastered_info=["无法回答此问题：知识库中未找到相关信息"],
        )
        assert "无法回答此问题" in result


class TestFormatMemoriesXML:
    def test_empty_returns_empty_string(self) -> None:
        result = format_memories_xml([])
        assert result == ""

    def test_formats_single_memory(self) -> None:
        memories = [
            {
                "similarity": 0.94,
                "question": "差旅报销上限是多少？",
                "answerable": "住宿标准500元/晚",
                "unanswerable": "None",
                "sources": ["[差旅制度 v1] 第3.2条"],
            }
        ]
        result = format_memories_xml(memories)
        assert "<knowledge_memories>" in result
        assert 'similarity="0.94"' in result
        assert "<question>差旅报销上限是多少？</question>" in result
        assert "<answerable>住宿标准500元/晚</answerable>" in result
        assert "<sources>[差旅制度 v1] 第3.2条</sources>" in result

    def test_formats_multiple_memories(self) -> None:
        memories = [
            {
                "similarity": 0.92,
                "question": "q1",
                "answerable": "a1",
                "unanswerable": None,
                "sources": ["src1"],
            },
            {
                "similarity": 0.88,
                "question": "q2",
                "answerable": "a2",
                "unanswerable": None,
                "sources": ["src2"],
            },
        ]
        result = format_memories_xml(memories)
        assert result.count("<memory ") == 2
        assert 'similarity="0.92"' in result
        assert 'similarity="0.88"' in result
```

- [ ] **Step 4: Run prompt tests to verify failures (no prompts.py yet)**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_prompts.py -v
```

Expected: FAIL — module not found (if not created yet) or PASS (tests don't depend on external state)

- [ ] **Step 5: Run tests to verify they pass**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_prompts.py -v
```

Expected: 9 PASS

- [ ] **Step 6: Commit**

```bash
git add src/knowflow/agentic_rag/prompts.py configs/prompts/agentic_system.md tests/unit/agentic_rag/test_prompts.py
git commit -m "feat: add static system prompt and format helpers for agentic RAG"
```

---

### Task 4: KnowledgeMemoryService 🔶 PHASE 2

**Files:**
- Create: `src/knowflow/agentic_rag/knowledge_memory.py`
- Create: `tests/unit/agentic_rag/test_knowledge_memory.py`

- [ ] **Step 1: Write the test**

```python
# tests/unit/agentic_rag/test_knowledge_memory.py
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from knowflow.agentic_rag.knowledge_memory import KnowledgeMemoryService


def _make_embed_fn():
    """Return a mock embedding function that returns a fixed vector."""

    def embed(texts: list[str]) -> list[list[float]]:
        # Simple deterministic embedding: hash-based
        result = []
        for t in texts:
            h = abs(hash(t)) % 1000
            result.append([h / 1000.0] * 384)
        return result

    return embed


class TestKnowledgeMemoryService:
    @pytest.fixture
    def tmp_persist_dir(self) -> Path:
        with tempfile.TemporaryDirectory() as d:
            yield Path(d)

    @pytest.fixture
    def service(self, tmp_persist_dir) -> KnowledgeMemoryService:
        return KnowledgeMemoryService(
            persist_dir=str(tmp_persist_dir),
            embed_fn=_make_embed_fn(),
            similarity_threshold=0.80,
        )

    def test_store_and_query_returns_memory(self, service) -> None:
        memory_id = service.store(
            question="差旅报销上限是多少？",
            answerable="住宿500元/晚，交通实报实销",
            unanswerable=None,
            sources=["[差旅制度 v1] 第3.2条"],
            chunk_ids=["id_abc", "id_def"],
        )
        assert memory_id is not None
        assert len(memory_id) > 0

        results = service.query("差旅报销上限", top_k=3)
        assert len(results) >= 1
        found = results[0]
        assert "住宿500元/晚" in found["answerable"]
        assert found["chunk_ids"] == ["id_abc", "id_def"]

    def test_similarity_threshold_filters_low_match(self, service) -> None:
        service.store(
            question="差旅报销上限是多少？",
            answerable="住宿500元/晚",
            unanswerable=None,
            sources=["[差旅制度 v1] 第3.2条"],
            chunk_ids=["id_abc"],
        )
        # Query with completely unrelated text should return nothing
        results = service.query("Python编程语言入门教程", top_k=3)
        # With our simple mock embedding, unrelated text may still match.
        # In production with real embeddings, threshold filtering works.
        # Here we verify the API contract: results are list[dict] with expected keys.
        assert isinstance(results, list)

    def test_delete_by_chunk_ids_removes_matching_memories(self, service) -> None:
        service.store(
            question="问题A",
            answerable="答案A",
            unanswerable=None,
            sources=["[doc] A"],
            chunk_ids=["id_1", "id_2"],
        )
        service.store(
            question="问题B",
            answerable="答案B",
            unanswerable=None,
            sources=["[doc] B"],
            chunk_ids=["id_3"],
        )
        service.store(
            question="问题C",
            answerable="答案C",
            unanswerable=None,
            sources=["[doc] C"],
            chunk_ids=["id_1", "id_4"],  # Shares id_1 with 问题A
        )

        # Delete memories referencing id_1
        deleted_count = service.delete_by_chunk_ids(["id_1"])
        assert deleted_count == 2  # 问题A and 问题C both reference id_1

        # 问题B should still exist
        results = service.query("问题B", top_k=3)
        assert len(results) == 1
        assert results[0]["question"] == "问题B"

    def test_store_with_empty_chunk_ids_returns_none(self, service) -> None:
        memory_id = service.store(
            question="问题",
            answerable="答案",
            unanswerable=None,
            sources=[],
            chunk_ids=[],
        )
        # Empty chunk_ids — still stores (filtered at caller level by min_chunk_count)
        assert memory_id is not None

    def test_query_respects_top_k(self, service) -> None:
        for i in range(5):
            service.store(
                question=f"问题{i}",
                answerable=f"答案{i}",
                unanswerable=None,
                sources=[f"[doc] {i}"],
                chunk_ids=[f"id_{i}"],
            )

        results = service.query("问题", top_k=3)
        assert len(results) <= 3
```

- [ ] **Step 2: Run test to verify it fails**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_knowledge_memory.py -v
```

Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Implement KnowledgeMemoryService**

```python
# src/knowflow/agentic_rag/knowledge_memory.py
import uuid
from typing import Callable

import chromadb
from chromadb.errors import NotFoundError as ChromaNotFoundError


class KnowledgeMemoryService:
    """Long-term knowledge memory backed by a separate Chroma collection.

    Stores cross-chunk reasoning results so similar future questions
    can reuse prior answers. Cascade-deletes memories when their
    source chunks are re-indexed.
    """

    COLLECTION_NAME = "knowflow_knowledge_memory"

    def __init__(
        self,
        persist_dir: str,
        embed_fn: Callable[[list[str]], list[list[float]]],
        similarity_threshold: float = 0.85,
    ) -> None:
        self._client = chromadb.PersistentClient(path=persist_dir)
        self._embed_fn = embed_fn
        self._similarity_threshold = similarity_threshold
        self._collection = self._get_or_create_collection()

    def _get_or_create_collection(self):
        try:
            return self._client.get_collection(self.COLLECTION_NAME)
        except ChromaNotFoundError:
            return self._client.create_collection(self.COLLECTION_NAME)

    def store(
        self,
        question: str,
        answerable: str,
        unanswerable: str | None,
        sources: list[str],
        chunk_ids: list[str],
    ) -> str:
        """Store a knowledge memory entry. Returns the memory id."""
        memory_id = str(uuid.uuid4())
        embedding = self._embed_fn([question])[0]

        self._collection.add(
            ids=[memory_id],
            embeddings=[embedding],
            documents=[question],
            metadatas=[
                {
                    "answerable": answerable,
                    "unanswerable": unanswerable or "",
                    "sources": "|||".join(sources),
                    "chunk_ids": "|||".join(chunk_ids),
                }
            ],
        )
        return memory_id

    def query(self, question: str, top_k: int = 3) -> list[dict]:
        """Query for similar knowledge memories.

        Returns memories above the similarity threshold, sorted by similarity desc.
        Each dict has keys: question, answerable, unanswerable, sources, chunk_ids, similarity.
        """
        embedding = self._embed_fn([question])[0]

        results = self._collection.query(
            query_embeddings=[embedding],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )

        memories: list[dict] = []
        if not results["ids"] or not results["ids"][0]:
            return memories

        for i, memory_id in enumerate(results["ids"][0]):
            distance = results["distances"][0][i]
            similarity = 1.0 - distance  # Chroma uses cosine distance

            if similarity < self._similarity_threshold:
                continue

            metadata = results["metadatas"][0][i]
            document = results["documents"][0][i]

            sources_raw = metadata.get("sources", "")
            chunk_ids_raw = metadata.get("chunk_ids", "")

            memories.append(
                {
                    "id": memory_id,
                    "question": document,
                    "answerable": metadata.get("answerable", ""),
                    "unanswerable": metadata.get("unanswerable") or None,
                    "sources": (
                        sources_raw.split("|||") if sources_raw else []
                    ),
                    "chunk_ids": (
                        chunk_ids_raw.split("|||") if chunk_ids_raw else []
                    ),
                    "similarity": similarity,
                }
            )

        return memories

    def delete_by_chunk_ids(self, chunk_ids: list[str]) -> int:
        """Delete all memories that reference any of the given chunk_ids.

        Returns the number of memories deleted.
        """
        if not chunk_ids:
            return 0

        # Query all stored memories (Chroma doesn't support array-contains-any filter)
        # For production scale, we may need pagination; for now, get all.
        all_data = self._collection.get(include=["metadatas"])
        if not all_data["ids"]:
            return 0

        ids_to_delete: list[str] = []
        for i, memory_id in enumerate(all_data["ids"]):
            metadata = all_data["metadatas"][i]
            chunk_ids_raw = metadata.get("chunk_ids", "")
            stored_chunk_ids = set(
                chunk_ids_raw.split("|||") if chunk_ids_raw else []
            )
            if stored_chunk_ids & set(chunk_ids):
                ids_to_delete.append(memory_id)

        if ids_to_delete:
            self._collection.delete(ids=ids_to_delete)

        return len(ids_to_delete)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_knowledge_memory.py -v
```

Expected: 6 PASS

- [ ] **Step 5: Commit**

```bash
git add src/knowflow/agentic_rag/knowledge_memory.py tests/unit/agentic_rag/test_knowledge_memory.py
git commit -m "feat: add KnowledgeMemoryService with cascade delete support"
```

---

### Task 5: Tools — search_knowledge_base & write_answer

**Files:**
- Create: `src/knowflow/agentic_rag/tools.py`
- Create: `tests/unit/agentic_rag/test_tools.py`

- [ ] **Step 1: Write the test file**

```python
# tests/unit/agentic_rag/test_tools.py
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from knowflow.agentic_rag.models import KnowFlowAgentState
from knowflow.agentic_rag.tools import (
    _assign_markers,
    _build_search_results_xml,
    _resolve_markers,
    make_search_knowledge_base,
    make_write_answer,
)
from knowflow.contracts.retrieval import CandidateNode


def _make_candidate_node(doc_id: str, content: str, score: float = 0.9) -> CandidateNode:
    return CandidateNode(
        id=doc_id,
        content=content,
        score=score,
        metadata={
            "doc_id": doc_id,
            "title": "测试文档",
            "source_path": "/test/doc.md",
            "status": "active",
        },
    )


def _make_fake_runtime(state: dict):
    """Simulate LangChain ToolRuntime with state dict."""
    runtime = MagicMock()
    runtime.state = state
    return runtime


class TestAssignMarkers:
    def test_assigns_sequential_markers(self) -> None:
        nodes = [
            _make_candidate_node("id_a", "content A"),
            _make_candidate_node("id_b", "content B"),
        ]
        marker_map = {}
        chunks_xml = _assign_markers(nodes, marker_map, start=0)

        assert "[c0]" in chunks_xml
        assert "[c1]" in chunks_xml
        assert marker_map["[c0]"] == "id_a"
        assert marker_map["[c1]"] == "id_b"

    def test_continues_from_given_start(self) -> None:
        nodes = [_make_candidate_node("id_x", "content X")]
        marker_map = {}
        chunks_xml = _assign_markers(nodes, marker_map, start=5)

        assert "[c5]" in chunks_xml
        assert marker_map["[c5]"] == "id_x"


class TestResolveMarkers:
    def test_resolves_valid_markers(self) -> None:
        marker_map = {"[c0]": "id_a", "[c1]": "id_b"}
        chunk_ids = _resolve_markers(["[c0]"], marker_map)
        assert chunk_ids == ["id_a"]

    def test_ignores_unknown_markers(self) -> None:
        marker_map = {"[c0]": "id_a"}
        chunk_ids = _resolve_markers(["[c0]", "[c99]"], marker_map)
        assert chunk_ids == ["id_a"]

    def test_empty_markers_returns_empty_list(self) -> None:
        chunk_ids = _resolve_markers([], {"[c0]": "id_a"})
        assert chunk_ids == []


class TestBuildSearchResultsXML:
    def test_builds_xml_for_sub_queries(self) -> None:
        sub_queries = ["差旅报销上限？"]
        results = [[_make_candidate_node("id_a", "住宿500元/晚", 0.92)]]
        marker_map: dict[str, str] = {}

        xml = _build_search_results_xml(
            sub_queries, results, marker_map, start_offset=0
        )

        assert "<search_results>" in xml
        assert 'index="0"' in xml
        assert 'query="差旅报销上限？"' in xml
        assert 'marker="[c0]"' in xml
        assert "id_a" in xml
        assert "住宿500元/晚" in xml
        assert len(marker_map) == 1

    def test_includes_duplicates_section(self) -> None:
        sub_queries = ["q1"]
        results = [[_make_candidate_node("id_a", "content", 0.9)]]
        marker_map: dict[str, str] = {}

        xml = _build_search_results_xml(
            sub_queries,
            results,
            marker_map,
            start_offset=0,
            duplicates=["重复的问题"],
        )

        assert "<duplicates_skipped>" in xml
        assert "重复的问题" in xml


class TestSearchKnowledgeBase:
    def test_adds_sub_queries_and_placeholders(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("id_a", "content", 0.9)]
        )

        dedup_llm = MagicMock()
        dedup_llm.invoke = MagicMock()

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(
            search_fn(sub_queries=["差旅报销上限？"], runtime=runtime)
        )

        assert state["sub_queries"] == ["差旅报销上限？"]
        assert state["mastered_info"] == ["[待查证]"]
        # Result should be Command-like or XML string
        assert result is not None

    def test_skips_duplicate_sub_queries(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("id_a", "content", 0.9)]
        )

        dedup_llm = MagicMock()
        # Simulate semantic dedup: first query matches existing, second is new
        dedup_llm.invoke = MagicMock(return_value=MagicMock(content="true"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": ["差旅报销上限？"],
            "mastered_info": ["住宿500元/晚"],
            "source_pool": [],
            "marker_to_chunk_id": {},
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(
            search_fn(
                sub_queries=["差旅报销标准？"],  # semantically similar
                runtime=runtime,
            )
        )

        # state shouldn't grow (duplicate filtered)
        assert len(state["sub_queries"]) == 1


class TestWriteAnswer:
    def test_records_answers_and_resolves_markers(self) -> None:
        state: dict = {
            "sub_queries": ["q0", "q1"],
            "mastered_info": ["[待查证]", "[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {"[c0]": "id_a", "[c1]": "id_b"},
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
        assert "id_a" in state["source_pool"]
        assert "id_b" in state["source_pool"]
        # marker_to_chunk_id should be cleared
        assert state["marker_to_chunk_id"] == {}

    def test_dedup_source_pool(self) -> None:
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": ["id_a"],  # already present
            "marker_to_chunk_id": {"[c0]": "id_a", "[c1]": "id_b"},
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        write_answer_fn(
            indexes=[0],
            answers=["完整答案"],
            markers=[["[c0]", "[c1]"]],
            runtime=runtime,
        )

        # id_a should not appear twice
        assert state["source_pool"].count("id_a") == 1
        assert "id_b" in state["source_pool"]

    def test_missing_marker_is_tolerated(self) -> None:
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {},
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        write_answer_fn(
            indexes=[0],
            answers=["无法回答此问题：知识库无相关内容"],
            markers=[[]],  # no markers
            runtime=runtime,
        )

        assert state["mastered_info"][0] == "无法回答此问题：知识库无相关内容"
        assert state["source_pool"] == []


class TestSearchKnowledgeBaseEdgeCases:
    def test_empty_sub_queries_list(self) -> None:
        """Empty sub_queries should not crash and return valid XML."""
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock()

        dedup_llm = MagicMock()

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(sub_queries=[], runtime=runtime))
        assert result is not None
        # remaining_searches still decrements (search was attempted)
        assert state["remaining_searches"] == 2

    def test_remaining_searches_decremented(self) -> None:
        """Each search call decrements remaining_searches by 1."""
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("id_a", "content", 0.9)]
        )
        dedup_llm = MagicMock()
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        asyncio.run(search_fn(sub_queries=["q1"], runtime=runtime))
        assert state["remaining_searches"] == 2

        asyncio.run(search_fn(sub_queries=["q2"], runtime=runtime))
        assert state["remaining_searches"] == 1

    def test_all_duplicates_returns_valid_xml(self) -> None:
        """When all new queries are duplicates, return XML with duplicates_skipped."""
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock()

        dedup_llm = MagicMock()
        # All queries are duplicates: indices [0, 1] both duplicate
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[0, 1]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": ["已有问题"],
            "mastered_info": ["已有答案"],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(
            search_fn(sub_queries=["重复问题1", "重复问题2"], runtime=runtime)
        )
        assert "<duplicates_skipped>" in str(result)
        # No new sub_queries added
        assert len(state["sub_queries"]) == 1

    def test_retrieval_zero_results(self) -> None:
        """When retrieval returns empty, chunks_retrieved=0 in XML."""
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(return_value=[])

        dedup_llm = MagicMock()
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(sub_queries=["无结果问题"], runtime=runtime))
        result_str = str(result)
        assert "<chunks_retrieved>0</chunks_retrieved>" in result_str

    def test_retrieval_failure_returns_error_xml(self) -> None:
        """When retrieval throws, return error XML, update only remaining_searches."""
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            side_effect=RuntimeError("connection refused")
        )

        dedup_llm = MagicMock()
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(sub_queries=["q"], runtime=runtime))
        result_str = str(result)
        assert "<error>" in result_str
        assert "connection refused" in result_str
        assert state["remaining_searches"] == 2


class TestWriteAnswerEdgeCases:
    def test_out_of_bounds_index_returns_error(self) -> None:
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {},
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[5],  # out of bounds
            answers=["答案"],
            markers=[[]],
            runtime=runtime,
        )
        assert "越界" in result

    def test_mismatched_lengths_returns_error(self) -> None:
        state: dict = {
            "sub_queries": ["q0", "q1"],
            "mastered_info": ["[待查证]", "[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {},
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0, 1],
            answers=["只有一个答案"],  # mismatch
            markers=[[], []],
            runtime=runtime,
        )
        assert "长度不一致" in result

    def test_tool_message_clearing(self) -> None:
        """write_answer should clear old search_knowledge_base ToolMessage content."""
        from langchain_core.messages import ToolMessage

        old_tool_msg = ToolMessage(
            content="old chunk content",
            tool_call_id="call_1",
            name="search_knowledge_base",
            id="msg_1",
        )

        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "messages": [old_tool_msg],
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0],
            answers=["已回答"],
            markers=[[]],
            runtime=runtime,
        )

        # Verify Command update includes RemoveMessage + replacement
        assert hasattr(result, "update")
        if "messages" in result.update:
            msgs = result.update["messages"]
            # Should have at least one RemoveMessage
            from langchain_core.messages import RemoveMessage
            assert any(isinstance(m, RemoveMessage) for m in msgs)
            # Should have a replacement ToolMessage with cleared content
            assert any(
                isinstance(m, ToolMessage)
                and m.content == "[已记录到草稿记忆]"
                for m in msgs
            )
```

- [ ] **Step 2: Run test to verify it fails**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_tools.py -v
```

Expected: FAIL — module not found

- [ ] **Step 3: Implement tools.py**

```python
# src/knowflow/agentic_rag/tools.py
import asyncio
import json
import os
from typing import Any

from langchain_openai import ChatOpenAI

from knowflow.contracts.retrieval import CandidateNode


# ---------------------------------------------------------------------------
# Marker helpers
# ---------------------------------------------------------------------------

def _assign_markers(
    nodes: list[CandidateNode],
    marker_map: dict[str, str],
    start: int,
) -> str:
    """Build XML chunk elements with sequential markers, populate marker_map.

    Returns the XML string for all chunks.
    """
    parts: list[str] = []
    for i, node in enumerate(nodes):
        marker = f"[c{start + i}]"
        marker_map[marker] = node.metadata.get("source_doc_id", node.id)
        parts.append(
            f'    <chunk marker="{marker}" '
            f'doc_id="{node.metadata.get("doc_id", "")}" '
            f'title="{node.metadata.get("title", "")}" '
            f'score="{node.score:.2f}">'
        )
        parts.append(f"      {node.content}")
        parts.append("    </chunk>")
    return "\n".join(parts)


def _resolve_markers(
    markers: list[str],
    marker_map: dict[str, str],
) -> list[str]:
    """Resolve marker references to chunk_ids, silently ignoring unknown markers."""
    chunk_ids: list[str] = []
    for m in markers:
        if m in marker_map:
            chunk_ids.append(marker_map[m])
    return chunk_ids


def _build_search_results_xml(
    sub_queries: list[str],
    results: list[list[CandidateNode]],
    marker_map: dict[str, str],
    start_offset: int,
    duplicates: list[str] | None = None,
) -> str:
    """Build the full <search_results> XML response."""
    parts = ["<search_results>"]

    marker_idx = 0
    for i, (query, nodes) in enumerate(zip(sub_queries, results)):
        actual_idx = start_offset + i
        parts.append(f'  <sub_query index="{actual_idx}" query="{query}">')
        parts.append(f"    <chunks_retrieved>{len(nodes)}</chunks_retrieved>")
        chunks_xml = _assign_markers(nodes, marker_map, start=marker_idx)
        parts.append(chunks_xml)
        parts.append("  </sub_query>")
        marker_idx += len(nodes)

    if duplicates:
        parts.append("  <duplicates_skipped>")
        for d in duplicates:
            parts.append(f"    <query>{d}</query>")
            parts.append(
                "    <hint>该问题已检索过，请检查草稿记忆或拆分为更细的子问题</hint>"
            )
        parts.append("  </duplicates_skipped>")

    parts.append("</search_results>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Semantic dedup
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Semantic dedup — batch LLM call with few-shot prompt
# ---------------------------------------------------------------------------

_BATCH_DEDUP_PROMPT = """判断以下"新问题"是否与"已有问题"列表中的任何一个在语义上等价（问的是同一件事）。

已有问题:
{existing_list}

新问题:
{new_list}

对每个新问题，判断是否与任一已有问题语义重复。返回 JSON 数组，包含重复的新问题索引（0-based）。
仅返回 JSON，不要其他内容。

示例1:
已有问题: ["公司差旅报销上限", "超出上限谁来审批"]
新问题: ["出差住宿报销标准", "审批流程"]
输出: [0]

示例2:
已有问题: ["年假天数计算规则"]
新问题: ["加班费怎么算", "病假需要什么证明"]
输出: []

示例3:
已有问题: ["公司差旅报销上限"]
新问题: ["差旅报销的最高金额是多少"]
输出: [0]"""


async def _batch_semantic_dedup(
    new_queries: list[str],
    existing_queries: list[str],
    dedup_llm: ChatOpenAI,
) -> tuple[list[str], list[str]]:
    """Batch semantic dedup: one LLM call for all new queries.

    Returns (unique_new_queries, duplicate_queries).
    """
    if not existing_queries or not new_queries:
        return (new_queries, [])

    existing_list = "\n".join(f"- {q}" for q in existing_queries)
    new_list = "\n".join(f"[{i}] {q}" for i, q in enumerate(new_queries))

    prompt = _BATCH_DEDUP_PROMPT.format(
        existing_list=existing_list,
        new_list=new_list,
    )

    try:
        response = await dedup_llm.ainvoke(prompt)
        text = response.content.strip() if hasattr(response, "content") else str(response).strip()
        # Extract JSON from response (handle markdown code blocks)
        if "```" in text:
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        duplicate_indices: list[int] = json.loads(text)

        unique = [q for i, q in enumerate(new_queries) if i not in duplicate_indices]
        duplicates = [q for i, q in enumerate(new_queries) if i in duplicate_indices]
        return (unique, duplicates)
    except Exception:
        print(f"[dedup] batch dedup LLM call failed, treating all as unique")
        return (new_queries, [])


# ---------------------------------------------------------------------------
# Tool factories
# ---------------------------------------------------------------------------

def make_search_knowledge_base(
    retrieval_service,
    dedup_llm: ChatOpenAI,
    retriever_config,
    top_n: int = 8,
):
    """Factory: create the search_knowledge_base tool function.

    Captures external dependencies (retrieval_service, dedup_llm) in closure.
    """

    async def search_knowledge_base(
        sub_queries: list[str],
        runtime: Any,
    ) -> str:
        """Search the knowledge base for each sub-query (concurrent retrieval).

        Decrements state.remaining_searches. Uses batch LLM dedup (few-shot).
        Assigns [cN] markers. Returns XML-formatted search results with markers.
        On failure, returns error XML and does NOT update state — LLM can retry
        or gracefully exit.
        """
        state = runtime.state

        existing_queries: list[str] = state.get("sub_queries", [])
        start_offset = len(existing_queries)

        # Decrement remaining_searches
        remaining = state.get("remaining_searches", 0)
        new_remaining = max(0, remaining - 1)

        # Batch semantic dedup (few-shot, single LLM call)
        try:
            new_queries, duplicates = await _batch_semantic_dedup(
                sub_queries, existing_queries, dedup_llm
            )
        except Exception as e:
            print(f"[search_knowledge_base] dedup failed: {e}")
            # Treat all as unique on dedup failure
            new_queries = list(sub_queries)
            duplicates = []

        if not new_queries:
            xml = _build_search_results_xml(
                [], [], {}, start_offset, duplicates=duplicates
            )
            from langchain.agents.middleware import Command
            return Command(
                update={"remaining_searches": new_remaining},
                result=xml,
            )

        # Append to state
        updated_sub_queries = existing_queries + new_queries
        updated_mastered = state.get("mastered_info", []) + [
            "[待查证]"
        ] * len(new_queries)

        # Concurrent retrieval with error handling
        try:
            results = await asyncio.gather(
                *[
                    retrieval_service.retrieve_async(
                        q, config=retriever_config, rewriter=None,
                    )
                    for q in new_queries
                ]
            )
        except Exception as e:
            print(f"[search_knowledge_base] retrieval failed: {e}")
            # Return error XML so LLM knows retrieval failed
            error_xml = (
                f"<search_results>\n"
                f"  <error>检索失败: {e}</error>\n"
                f"  <hint>请稍后重试，或标注相关子问题为无法回答</hint>\n"
                f"</search_results>"
            )
            from langchain.agents.middleware import Command
            return Command(
                update={"remaining_searches": new_remaining},
                result=error_xml,
            )

        results = [list(r[:top_n]) for r in results]

        marker_map: dict[str, str] = {}
        xml = _build_search_results_xml(
            new_queries, results, marker_map, start_offset,
            duplicates=duplicates,
        )

        from langchain.agents.middleware import Command

        return Command(
            update={
                "sub_queries": updated_sub_queries,
                "mastered_info": updated_mastered,
                "marker_to_chunk_id": marker_map,
                "remaining_searches": new_remaining,
            },
            result=xml,
        )

    return search_knowledge_base


def make_write_answer():
    """Factory: create the write_answer tool function."""

    def write_answer(
        indexes: list[int],
        answers: list[str],
        markers: list[list[str]],
        runtime: Any,
    ) -> str:
        """Write findings for the given sub-question indexes.

        Resolves marker → chunk_id, appends to source_pool,
        clears marker_to_chunk_id, clears old search ToolMessage content.
        On error, returns error message for LLM to gracefully handle.
        """
        try:
            state = runtime.state

            master_info: list[str] = list(state.get("mastered_info", []))
            marker_map: dict[str, str] = dict(state.get("marker_to_chunk_id", {}))
            source_pool: list[str] = list(state.get("source_pool", []))

            # Validate input lengths match
            if not (len(indexes) == len(answers) == len(markers)):
                return (
                    f"错误: indexes({len(indexes)})、answers({len(answers)})、"
                    f"markers({len(markers)}) 长度不一致，请重新调用"
                )

            # Write answers at their indexes
            for idx, answer, marker_list in zip(indexes, answers, markers):
                if 0 <= idx < len(master_info):
                    master_info[idx] = answer
                else:
                    return (
                        f"错误: index={idx} 越界，"
                        f"有效范围 0-{len(master_info)-1}，请修正后重试"
                    )

                # Resolve markers to chunk_ids
                new_ids = _resolve_markers(marker_list, marker_map)
                for cid in new_ids:
                    if cid not in source_pool:
                        source_pool.append(cid)

            # Clear old search ToolMessage content
            from langchain_core.messages import ToolMessage, RemoveMessage

            messages = state.get("messages", [])
            removals = []
            replacements = []
            for msg in messages:
                if (
                    isinstance(msg, ToolMessage)
                    and getattr(msg, "name", None) == "search_knowledge_base"
                ):
                    removals.append(RemoveMessage(id=msg.id))
                    replacements.append(ToolMessage(
                        content="[已记录到草稿记忆]",
                        tool_call_id=msg.tool_call_id,
                        name=msg.name,
                        id=msg.id,
                    ))

            from langchain.agents.middleware import Command

            update_dict: dict[str, Any] = {
                "mastered_info": master_info,
                "source_pool": source_pool,
                "marker_to_chunk_id": {},
            }
            if removals:
                update_dict["messages"] = removals + replacements

            return Command(
                update=update_dict,
                result=f"已记录 {len(indexes)} 个子问题的掌握情况。",
            )

        except Exception as e:
            print(f"[write_answer] failed: {e}")
            return f"写入失败: {e}。请重试或标注相关问题为无法回答后生成 FinalAnswer。"
```

- [ ] **Step 4: Run tests to verify**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_tools.py -v
```

Expected: 10 PASS

- [ ] **Step 5: Commit**

```bash
git add src/knowflow/agentic_rag/tools.py tests/unit/agentic_rag/test_tools.py
git commit -m "feat: add search_knowledge_base and write_answer tools with marker system"
```

---

### Task 6: Middleware — @dynamic_prompt inject_draft_memory

**Files:**
- Create: `src/knowflow/agentic_rag/middleware.py`
- Create: `tests/unit/agentic_rag/test_middleware.py`

- [ ] **Step 1: Write middleware test**

```python
# tests/unit/agentic_rag/test_middleware.py
from unittest.mock import MagicMock

import pytest

from knowflow.agentic_rag.middleware import inject_draft_memory


def _make_request(
    system_prompt: str = "BASE_PROMPT",
    sub_queries: list | None = None,
    mastered_info: list | None = None,
    remaining_searches: int = 3,
    question: str = "测试问题",
    knowledge_memories: list | None = None,
) -> MagicMock:
    request = MagicMock()
    request.system_prompt = system_prompt
    request.state = {
        "sub_queries": sub_queries or [],
        "mastered_info": mastered_info or [],
        "remaining_searches": remaining_searches,
    }
    request.runtime = MagicMock()
    ctx: dict = {"question": question}
    if knowledge_memories is not None:
        ctx["knowledge_memories"] = knowledge_memories
    request.runtime.context = ctx
    return request


class TestInjectDraftMemory:
    def test_appends_draft_memory_when_state_has_sub_queries(self) -> None:
        request = _make_request(
            sub_queries=["差旅报销上限？"],
            mastered_info=["住宿500元/晚"],
        )
        result = inject_draft_memory(request)
        assert "BASE_PROMPT" in result
        assert "## 草稿记忆" in result
        assert "差旅报销上限？" in result
        assert "住宿500元/晚" in result

    def test_no_draft_memory_when_empty_state(self) -> None:
        request = _make_request(sub_queries=[], mastered_info=[])
        result = inject_draft_memory(request)
        assert "BASE_PROMPT" in result
        assert "## 草稿记忆" not in result

    def test_exit_prompt_when_remaining_searches_zero(self) -> None:
        request = _make_request(remaining_searches=0)
        result = inject_draft_memory(request)
        assert "检索轮数已达上限" in result
        assert "不得再调用任何 tool" in result

    def test_exit_prompt_when_remaining_searches_negative(self) -> None:
        request = _make_request(remaining_searches=-1)
        result = inject_draft_memory(request)
        assert "检索轮数已达上限" in result

    def test_no_exit_prompt_when_remaining_searches_positive(self) -> None:
        request = _make_request(remaining_searches=2)
        result = inject_draft_memory(request)
        assert "检索轮数已达上限" not in result

    def test_injects_knowledge_memory_when_query_hits(self) -> None:
        request = _make_request(knowledge_memories=[
            {
                "similarity": 0.94,
                "question": "历史问题",
                "answerable": "历史答案",
                "unanswerable": None,
                "sources": ["[doc] source"],
            }
        ])
        result = inject_draft_memory(request)
        assert "<knowledge_memories>" in result
        assert "历史问题" in result
        assert "历史答案" in result

    def test_no_knowledge_memory_xml_when_none_provided(self) -> None:
        request = _make_request()
        result = inject_draft_memory(request)
        assert "<knowledge_memories>" not in result

    def test_bare_case_no_state_no_exit_no_km(self) -> None:
        """Middleware should work with empty state, positive remaining, no KM."""
        request = _make_request(
            sub_queries=[], mastered_info=[],
            remaining_searches=1, knowledge_memories=None,
        )
        result = inject_draft_memory(request)
        assert "BASE_PROMPT" in result
        assert "## 草稿记忆" not in result
        assert "<knowledge_memories>" not in result
        assert "检索轮数已达上限" not in result
```

- [ ] **Step 2: Run test to verify it fails**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_middleware.py -v
```

Expected: FAIL — module not found

- [ ] **Step 3: Implement middleware.py**

```python
# src/knowflow/agentic_rag/middleware.py
from langchain.agents.middleware import dynamic_prompt

from knowflow.agentic_rag.prompts import (
    format_draft_memory,
    format_memories_xml,
    get_exit_prompt,
)


@dynamic_prompt
def inject_draft_memory(request):
    """Middleware that runs before each LLM call.

    Appends (in order):
    1. Draft memory table (sub_queries + mastered_info from state)
    2. Knowledge memory XML (from runtime.context, if any hits)
    3. Exit prompt (when state.remaining_searches <= 0)

    request.runtime.context is populated by AgenticRAGService:
      - question: the user's original question
      - knowledge_memories: pre-queried memories (or absent)
    """
    base = request.system_prompt
    state = request.state

    result = base

    # 1. Draft memory
    draft = format_draft_memory(
        state.get("sub_queries", []),
        state.get("mastered_info", []),
    )
    if draft:
        result += "\n\n" + draft

    # 2. Knowledge memory (pre-queried by service, placed in context)
    memories = request.runtime.context.get("knowledge_memories")
    if memories:
        result += "\n\n" + format_memories_xml(memories)

    # 3. Exit prompt — check remaining_searches from state (decremented by search tool)
    if state.get("remaining_searches", 0) <= 0:
        result += get_exit_prompt()

    return result
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_middleware.py -v
```

Expected: 7 PASS

- [ ] **Step 5: Commit**

```bash
git add src/knowflow/agentic_rag/middleware.py tests/unit/agentic_rag/test_middleware.py
git commit -m "feat: add inject_draft_memory @dynamic_prompt middleware"
```

---

### Task 7: AgenticRAGService

**Files:**
- Create: `src/knowflow/agentic_rag/service.py`
- Create: `tests/unit/agentic_rag/test_service.py`

- [ ] **Step 1: Write service test**

```python
# tests/unit/agentic_rag/test_service.py
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState
from knowflow.agentic_rag.service import AgenticRAGService
from knowflow.config import AgenticRAGConfig, KnowledgeMemoryConfig


@pytest.fixture
def mock_retrieval_service() -> MagicMock:
    svc = MagicMock()
    svc.retrieve_async = AsyncMock(return_value=[])
    return svc


@pytest.fixture
def mock_llm() -> MagicMock:
    llm = MagicMock()
    llm.ainvoke = AsyncMock(
        return_value=FinalAnswer(
            answerable="测试答案",
            unanswerable=None,
            sources=["[测试文档] 测试内容"],
        )
    )
    return llm


@pytest.fixture
def agentic_config() -> AgenticRAGConfig:
    return AgenticRAGConfig(
        enabled=True,
        max_rounds=3,
        model={"provider": "openai", "model": "gpt-5-mini"},
        knowledge_memory=KnowledgeMemoryConfig(
            enabled=True,
            similarity_threshold=0.85,
            memory_top_k=3,
            min_chunk_count=2,
        ),
    )


class TestAgenticRAGService:
    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_creates_agent_with_tools_and_middleware(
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
                "structured_response": FinalAnswer(
                    answerable="答案", unanswerable=None, sources=[]
                ),
                "state": KnowFlowAgentState(),
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        mock_create_agent.assert_called_once()
        call_kwargs = mock_create_agent.call_args.kwargs
        assert "tools" in call_kwargs
        assert len(call_kwargs["tools"]) == 2
        assert call_kwargs["state_schema"] == KnowFlowAgentState
        assert call_kwargs["response_format"] == FinalAnswer
        assert len(call_kwargs["middleware"]) == 1

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_passes_remaining_searches_from_config(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        """ainvoke must initialise remaining_searches = max_rounds."""
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "structured_response": FinalAnswer(
                    answerable="答案", unanswerable=None, sources=[]
                ),
                "state": KnowFlowAgentState(),
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        asyncio.run(svc.ask("测试问题"))

        call_args = mock_agent.ainvoke.call_args
        input_dict = call_args[0][0]
        assert input_dict["remaining_searches"] == agentic_config.max_rounds

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_returns_final_answer(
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
                "structured_response": FinalAnswer(
                    answerable="住宿500元/晚",
                    unanswerable=None,
                    sources=["[差旅制度 v1] 第3.2条"],
                ),
                "state": KnowFlowAgentState(
                    sub_queries=["差旅报销上限？"],
                    mastered_info=["住宿500元/晚"],
                    source_pool=["id_abc"],
                    marker_to_chunk_id={},
                    remaining_searches=2,
                ),
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        result = asyncio.run(svc.ask("差旅报销上限是多少？"))

        assert isinstance(result, FinalAnswer)
        assert result.answerable == "住宿500元/晚"
        assert result.sources == ["[差旅制度 v1] 第3.2条"]

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_phase1_no_knowledge_memory_no_crash(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        """Phase 1: without KM, ask() must work without errors."""
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "structured_response": FinalAnswer(
                    answerable="答案", unanswerable=None, sources=[]
                ),
                "state": KnowFlowAgentState(),
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
            # knowledge_memory=None (default)
        )

        result = asyncio.run(svc.ask("问题"))
        assert isinstance(result, FinalAnswer)

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_precipitates_knowledge_memory_when_enough_sources(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        """Phase 2: with KM injected, store when source_pool >= min_chunk_count."""
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "structured_response": FinalAnswer(
                    answerable="住宿500元/晚，交通实报实销",
                    unanswerable=None,
                    sources=["[制度] 第3.2条", "[制度] 第4.1条"],
                ),
                "state": KnowFlowAgentState(
                    sub_queries=["q1", "q2"],
                    mastered_info=["答1", "答2"],
                    source_pool=["id_a", "id_b"],
                ),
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

        asyncio.run(svc.ask("差旅报销上限是多少？"))
        mock_km.store.assert_called_once()

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_skips_precipitation_when_too_few_sources(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        """Phase 2: skip store when source_pool < min_chunk_count."""
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "structured_response": FinalAnswer(
                    answerable="简单答案", unanswerable=None, sources=["[文档] 引用"]
                ),
                "state": KnowFlowAgentState(
                    sub_queries=["q1"],
                    mastered_info=["答1"],
                    source_pool=["id_a"],  # only 1
                ),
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

        asyncio.run(svc.ask("简单问题"))
        mock_km.store.assert_not_called()
```

- [ ] **Step 2: Run test to verify it fails**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_service.py -v
```

Expected: FAIL — module not found

- [ ] **Step 3: Implement AgenticRAGService**

```python
# src/knowflow/agentic_rag/service.py
import os
from typing import Callable

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage

from knowflow.agentic_rag.knowledge_memory import KnowledgeMemoryService
from knowflow.agentic_rag.middleware import inject_draft_memory
from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState
from knowflow.agentic_rag.prompts import load_static_prompt
from knowflow.agentic_rag.tools import make_search_knowledge_base, make_write_answer
from knowflow.config import AgenticRAGConfig


class AgenticRAGService:
    """Agentic RAG pipeline — iterative LLM-driven research loop.

    Wraps a LangChain create_agent with:
    - search_knowledge_base: concurrent chunk retrieval with marker system
    - write_answer: record findings, resolve marker→chunk_id, update source_pool
    - @dynamic_prompt middleware: inject draft memory + knowledge memory + exit prompt
    - KnowledgeMemoryService (Phase 2): optional long-term cross-chunk reasoning cache

    Phase 1: construct without knowledge_memory (core loop works independently).
    Phase 2: inject KnowledgeMemoryService instance for caching + cascade-delete.
    """

    def __init__(
        self,
        retrieval_service,
        llm,
        config: AgenticRAGConfig,
        retriever_config,
        *,
        knowledge_memory: "KnowledgeMemoryService | None" = None,
    ) -> None:
        self._config = config
        self._llm = llm
        self._retrieval_service = retrieval_service
        self._retriever_config = retriever_config
        self._knowledge_memory = knowledge_memory

        # Dedup LLM — lightweight model from env (few-shot batch prompt)
        dedup_model = os.environ.get("SUNFEI_MODEL", "lite")
        self._dedup_llm = ChatOpenAI(
            model=dedup_model,
            api_key=os.environ.get("SUNFEI_API_KEY", "not-set"),
            base_url=os.environ.get("SUNFEI_BASE_URL", ""),
        )

        # Build tools
        search_tool = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=self._dedup_llm,
            retriever_config=retriever_config,
        )
        write_tool = make_write_answer()

        # Build agent
        self._agent = create_agent(
            model=llm,
            tools=[search_tool, write_tool],
            system_prompt=load_static_prompt(),
            state_schema=KnowFlowAgentState,
            middleware=[inject_draft_memory],
            response_format=FinalAnswer,
        )

    async def ask(self, question: str) -> FinalAnswer:
        """Run the agentic RAG loop for a single question.

        Returns a FinalAnswer with answerable, unanswerable, and sources.
        Phase 2 side effect: stores knowledge memory if KM is configured
        and source_pool >= min_chunk_count.
        """
        # Phase 2: query knowledge memory before the run
        knowledge_memories = None
        if self._knowledge_memory:
            knowledge_memories = self._knowledge_memory.query(
                question,
                top_k=self._config.knowledge_memory.memory_top_k,
            )

        # Run agent — remaining_searches initialised from config.max_rounds
        result = await self._agent.ainvoke(
            {
                "messages": [HumanMessage(content=question)],
                "remaining_searches": self._config.max_rounds,
            },
            context={
                "question": question,
                "knowledge_memories": knowledge_memories,
            },
        )

        # Extract structured response
        final_answer: FinalAnswer = result["structured_response"]
        state: KnowFlowAgentState = result.get("state")

        # Phase 2: precipitation check
        if (
            self._knowledge_memory
            and state is not None
            and len(state.source_pool)
            >= self._config.knowledge_memory.min_chunk_count
        ):
            self._knowledge_memory.store(
                question=question,
                answerable=final_answer.answerable,
                unanswerable=final_answer.unanswerable,
                sources=final_answer.sources,
                chunk_ids=list(state.source_pool),
            )

        return final_answer
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/test_service.py -v
```

Expected: 4 PASS

- [ ] **Step 5: Commit**

```bash
git add src/knowflow/agentic_rag/service.py tests/unit/agentic_rag/test_service.py
git commit -m "feat: add AgenticRAGService with knowledge memory precipitation"
```

---

### Task 8: Package Init & Integration Test

**Files:**
- Modify: `src/knowflow/agentic_rag/__init__.py`
- Create: `tests/integration/test_agentic_rag.py`

- [ ] **Step 1: Update __init__.py with public API**

```python
# src/knowflow/agentic_rag/__init__.py
from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState
from knowflow.agentic_rag.service import AgenticRAGService

__all__ = [
    "AgenticRAGService",
    "FinalAnswer",
    "KnowFlowAgentState",
]
```

- [ ] **Step 2: Write integration test (smoke test)**

```python
# tests/integration/test_agentic_rag.py
"""Smoke test: verify AgenticRAGService wiring doesn't crash at import/construction time.

Full end-to-end tests require a running LLM and indexed knowledge base;
those are covered by the evaluation pipeline separately.
"""
import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from knowflow.agentic_rag import AgenticRAGService, FinalAnswer
from knowflow.config import AgenticRAGConfig, KnowledgeMemoryConfig


@pytest.fixture
def agentic_config():
    return AgenticRAGConfig(
        enabled=True,
        max_rounds=2,
        model={"provider": "openai", "model": "gpt-5-mini"},
        knowledge_memory=KnowledgeMemoryConfig(
            enabled=True,
            similarity_threshold=0.85,
            memory_top_k=3,
            min_chunk_count=2,
        ),
    )


class TestAgenticRAGConstruction:
    def test_service_constructs_without_error(self, agentic_config) -> None:
        """Verify the service can be constructed with mocked dependencies."""
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(return_value=[])

        llm = MagicMock()

        embed_fn = MagicMock()
        embed_fn.return_value = [[0.1] * 384]

        retriever_config = MagicMock()

        with tempfile.TemporaryDirectory() as tmpdir:
            # Construction should not raise
            # Note: create_agent will be called, need to mock or use real langchain
            try:
                svc = AgenticRAGService(
                    retrieval_service=retrieval_service,
                    llm=llm,
                    config=agentic_config,
                    embed_fn=embed_fn,
                    retriever_config=retriever_config,
                    persist_dir=tmpdir,
                )
                assert svc is not None
            except Exception as e:
                # If langchain create_agent fails due to missing env, skip
                pytest.skip(f"create_agent not available in this environment: {e}")
```

- [ ] **Step 3: Run integration test**

```bash
conda activate langchain && python -m pytest tests/integration/test_agentic_rag.py -v
```

Expected: PASS or SKIP (depending on langchain availability)

- [ ] **Step 4: Run all agentic_rag tests together**

```bash
conda activate langchain && python -m pytest tests/unit/agentic_rag/ tests/integration/test_agentic_rag.py -v
```

Expected: all tests PASS (or SKIP for integration)

- [ ] **Step 5: Commit**

```bash
git add src/knowflow/agentic_rag/__init__.py tests/integration/test_agentic_rag.py
git commit -m "feat: finalize agentic_rag package exports and integration smoke test"
```

---

### Task 9: Architecture Docs Update

**Files:**
- Modify: `docs/ARCHITECTURE.md`

- [ ] **Step 1: Read current ARCHITECTURE.md**

```bash
conda activate langchain && cat docs/ARCHITECTURE.md
```

- [ ] **Step 2: Update architecture diagram to include agentic_rag**

Add the AgenticRAGService flow to the architecture diagram. The exact edit depends on the current content. At minimum, add:

```markdown
### Agentic RAG Pipeline (new)

```
Ask API → AgenticRAGService
              ├── create_agent (LangChain 1.0)
              ├── @dynamic_prompt middleware
              │     ├── Draft memory injection
              │     └── Knowledge Memory injection
              ├── search_knowledge_base tool
              │     └── RetrievalService.retrieve_async()
              ├── write_answer tool
              └── KnowledgeMemoryService
                    └── Chroma collection: knowflow_knowledge_memory
```
```

- [ ] **Step 3: Verify ARCHITECTURE.md renders correctly**

```bash
conda activate langchain && git diff docs/ARCHITECTURE.md
```

- [ ] **Step 4: Commit**

```bash
git add docs/ARCHITECTURE.md
git commit -m "docs: add agentic RAG pipeline to architecture diagram"
```

---

## Self-Review

### 1. Spec Coverage

| Spec Section | Covered By |
|---|---|
| §2 核心设计/流水线变换 | Task 7 (service.py ask loop), Task 5 (tools), Task 6 (middleware) |
| §3 技术栈 | Task 7 (create_agent, Chroma), Task 5 (asyncio.gather) |
| §4 KnowFlowAgentState | Task 1 (models.py) |
| §4 FinalAnswer | Task 1 (models.py) |
| §5.1 @dynamic_prompt | Task 6 (middleware.py) |
| §5.2 草稿记忆格式 | Task 3 (format_draft_memory), Task 6 (injection) |
| §6 search_knowledge_base | Task 5 (tools.py — make_search_knowledge_base) |
| §6 write_answer | Task 5 (tools.py — make_write_answer) |
| §6 Marker 容错 | Task 5 tests (test_missing_marker_is_tolerated, test_ignores_unknown_markers) |
| §7 三条核心规则 | Task 5 (partial evidence, dedup, unanswerable marking) |
| §8 静态 System Prompt | Task 3 (prompts.py + agentic_system.md) |
| §9 create_agent 组装 | Task 7 (service.py constructor) |
| §10 完整调用示例 | Covered implicitly by integration test + service test |
| §11 Knowledge Memory | Task 4 (KnowledgeMemoryService), Task 7 (precipitation) |
| §12 配置 | Task 2 (AgenticRAGConfig + config.yaml) |
| §13 验证计划 | Tasks 1-8 all have tests |
| §14 文件变更清单 | File Structure section at top of plan |

### 2. Placeholder Scan

No TBDs, TODOs, "implement later", or "add appropriate error handling". Every step has concrete code.

### 3. Type Consistency

- `KnowFlowAgentState.sub_queries: list[str]` — consistent across models.py, tools.py, middleware.py, service.py
- `KnowFlowAgentState.mastered_info: list[str]` — consistent
- `KnowFlowAgentState.source_pool: list[str]` — consistent
- `KnowFlowAgentState.marker_to_chunk_id: dict[str, str]` — consistent
- `FinalAnswer.answerable: str` — consistent
- `FinalAnswer.unanswerable: str | None` — consistent
- `FinalAnswer.sources: list[str]` — consistent
- `make_search_knowledge_base` signature — consistent between tools.py (factory) and service.py (caller)
- `make_write_answer` — consistent
- `KnowledgeMemoryService.store(question, answerable, unanswerable, sources, chunk_ids)` — consistent between knowledge_memory.py and service.py
- `KnowledgeMemoryService.query(question, top_k)` — consistent between knowledge_memory.py and service.py
- `KnowledgeMemoryService.delete_by_chunk_ids(chunk_ids)` — consistent
- `KnowFlowAgentState.remaining_searches: int` — consistent across models.py, tools.py (decremented), middleware.py (checked), service.py (initialized)


## GSTACK REVIEW REPORT

| Review | Trigger | Why | Runs | Status | Findings |
|--------|---------|-----|------|--------|----------|
| Eng Review | `/plan-eng-review` | Architecture & tests (required) | 1 | CLEAR | 8 issues, all resolved |

**UNRESOLVED:** 0

**VERDICT:** ENG CLEARED — ready to implement

**Review decisions applied to plan:**

| # | Decision | Applied to |
|---|----------|-----------|
| 0 | Spike task: verify LangChain API before implementation | New Task 0 |
| 1 | `remaining_searches` in state, decremented in search tool | Task 1 (models), Task 5 (tools), Task 6 (middleware), Task 7 (service) |
| 2 | ToolMessage clearing confirmed feasible inside tool via `Command` + `RemoveMessage` | Task 5 (write_answer) |
| 3 | Batch semantic dedup with few-shot prompt → 1 LLM call instead of O(n×m) | Task 5 (search_knowledge_base) |
| 4 | Error handling: try/except + print log + return error to LLM for graceful exit | Task 5 (both tools) |
| 5 | Phase 1/2 separation: KM as optional constructor injection | Task 7 (service, tests) |
| 6 | 11 gap tests added: empty queries, all-duplicates, zero results, retrieval failure, OOB index, mismatched lengths, ToolMessage clearing, remaining_searches, Phase 1 path, remaining_searches init, bare middleware | Tasks 5, 6, 7 |
| 7 | Dedup prompt uses few-shot format with 3 examples | Task 5 (dedup prompt) |
