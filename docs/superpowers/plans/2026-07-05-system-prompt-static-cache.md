# System Prompt 静态化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 Agentic RAG 的 system prompt 退化为纯静态文件，草稿记忆和 exit_prompt 移到 `write_answer` ToolMessage 返回中，同时 cache 统计改为 token 维度。

**Architecture:** 简化 `build_system_prompt()`（仅保留 knowledge_memories），`write_answer` ToolMessage 尾部追加 `<draft_memory>` XML + `<exit_prompt>` XML。`prompts.py` 中两个函数加 XML 包裹。

**Tech Stack:** Python 3.10+, LangChain/LangGraph, pytest

---

### Task 1: `prompts.py` — 更新 `format_draft_memory()` 和 `get_exit_prompt()`

**Files:**
- Modify: `src/knowflow/agentic_rag/prompts.py`

- [ ] **Step 1: 更新 `format_draft_memory()` 为 XML 包裹 markdown table**

将函数体内 markdown table 用 `<draft_memory>` XML 标签包裹：

```python
def format_draft_memory(
    sub_queries: list[str], mastered_info: list[str]
) -> str:
    """Format draft memory as <draft_memory> wrapping a markdown table."""
    if not sub_queries:
        return ""

    lines = ["<draft_memory>", ""]
    lines.append("| # | 子问题 | 掌握情况 |")
    lines.append("|---|--------|---------|")
    for i, (sq, mi) in enumerate(zip(sub_queries, mastered_info)):
        lines.append(f"| {i} | {sq} | {mi} |")
    lines.append("")
    lines.append("</draft_memory>")
    return "\n".join(lines)
```

- [ ] **Step 2: 更新 `get_exit_prompt()` 为 XML 包裹**

在 `_EXIT_PROMPT` 外层加 `<exit_prompt>` 标签：

```python
_EXIT_PROMPT = """
<exit_prompt>

## ⚠️ 检索轮数已达上限

你已用完配置允许的最大检索轮数。请**立即**基于当前草稿记忆中的掌握信息，
生成 FinalAnswer 并结束。**不得再调用任何 tool**。未解决的待查证项在 unanswerable 中如实告知用户。

</exit_prompt>"""
```

- [ ] **Step 3: 运行 prompts 单元测试，确认失败（旧格式断言不匹配）**

```bash
conda activate langchain && pytest tests/unit/agentic_rag/test_prompts.py -v
```

Expected: `TestFormatDraftMemory` 测试 FAIL（仍在检查 `## 草稿记忆`）；`TestExitPrompt` 测试可能 PASS（仍在检查关键字 `检索轮数已达上限`）

---

### Task 2: `test_prompts.py` — 更新测试断言

**Files:**
- Modify: `tests/unit/agentic_rag/test_prompts.py`

- [ ] **Step 1: 更新 `TestFormatDraftMemory` 三个测试**

将 markdown header 断言改为 XML 标签断言：

```python
class TestFormatDraftMemory:
    def test_empty_returns_empty_string(self) -> None:
        result = format_draft_memory([], [])
        assert result == ""

    def test_formats_table_with_rows(self) -> None:
        result = format_draft_memory(
            sub_queries=["差旅报销上限？", "审批人是谁？"],
            mastered_info=["住宿500元/晚", "[待查证]"],
        )
        assert "<draft_memory>" in result
        assert "</draft_memory>" in result
        assert "| # | 子问题 | 掌握情况 |" in result
        assert "| 0 | 差旅报销上限？ | 住宿500元/晚 |" in result
        assert "| 1 | 审批人是谁？ | [待查证] |" in result

    def test_shows_unanswerable_entry(self) -> None:
        result = format_draft_memory(
            sub_queries=["审批人"],
            mastered_info=["无法回答此问题：知识库中未找到相关信息"],
        )
        assert "无法回答此问题" in result
        assert "<draft_memory>" in result
```

- [ ] **Step 2: 更新 `TestExitPrompt` 测试**

```python
class TestExitPrompt:
    def test_contains_key_instructions(self) -> None:
        exit_prompt = get_exit_prompt()
        assert "<exit_prompt>" in exit_prompt
        assert "</exit_prompt>" in exit_prompt
        assert "检索轮数已达上限" in exit_prompt
        assert "FinalAnswer" in exit_prompt
        assert "不得再调用任何 tool" in exit_prompt
```

- [ ] **Step 3: 运行测试确认通过**

```bash
conda activate langchain && pytest tests/unit/agentic_rag/test_prompts.py -v
```

Expected: all PASS

- [ ] **Step 4: Commit**

```bash
git add src/knowflow/agentic_rag/prompts.py tests/unit/agentic_rag/test_prompts.py
git commit -m "feat(prompts): format_draft_memory + get_exit_prompt 改用 XML 包裹"
```

---

### Task 3: `middleware.py` — 简化 `build_system_prompt()`

**Files:**
- Modify: `src/knowflow/agentic_rag/middleware.py`

- [ ] **Step 1: 简化函数，移除草稿记忆和 exit_prompt 逻辑**

保留 knowledge_memories 拼接，移除对 `format_draft_memory` 和 `get_exit_prompt` 的 import：

```python
from langchain.agents.middleware import dynamic_prompt

from knowflow.agentic_rag.prompts import format_memories_xml


def build_system_prompt(base_prompt: str, state: dict, context: dict) -> str:
    """Append knowledge_memories to the static system prompt.

    Draft memory and exit prompt are no longer injected here — they
    are returned by write_answer as part of ToolMessage content.
    """
    result = base_prompt

    memories = context.get("knowledge_memories")
    if memories:
        result += "\n\n" + format_memories_xml(memories)

    return result


@dynamic_prompt
def inject_draft_memory(request):
    """Middleware that appends knowledge_memories before each LLM call."""
    return build_system_prompt(
        base_prompt=request.system_prompt,
        state=request.state,
        context=request.runtime.context,
    )
```

- [ ] **Step 2: 运行中间件测试，确认旧测试失败**

```bash
conda activate langchain && pytest tests/unit/agentic_rag/test_middleware.py -v
```

Expected: `test_appends_draft_memory_*`、`test_exit_prompt_*` 测试 FAIL；knowledge_memories 测试 PASS

---

### Task 4: `test_middleware.py` — 更新测试

**Files:**
- Modify: `tests/unit/agentic_rag/test_middleware.py`

- [ ] **Step 1: 删除草稿记忆和 exit_prompt 相关测试**

删除以下 4 个测试方法：
- `test_appends_draft_memory_when_state_has_sub_queries`
- `test_no_draft_memory_when_empty_state`
- `test_exit_prompt_when_remaining_searches_zero`
- `test_exit_prompt_when_remaining_searches_negative`
- `test_no_exit_prompt_when_remaining_searches_positive`

- [ ] **Step 2: 更新 `test_bare_case_no_state_no_exit_no_km`**

移除对 `## 草稿记忆` 和 `检索轮数已达上限` 的断言：

```python
def test_bare_case_no_state_no_exit_no_km(self) -> None:
    state = _make_state(
        sub_queries=[], mastered_info=[],
        remaining_searches=1,
    )
    result = build_system_prompt("BASE_PROMPT", state, _make_context())
    assert "BASE_PROMPT" in result
    assert "<knowledge_memories>" not in result
```

保留两个 test（knowledge_memories 相关）不变：
- `test_injects_knowledge_memory_when_query_hits`
- `test_no_knowledge_memory_xml_when_none_provided`

- [ ] **Step 3: 运行测试确认通过**

```bash
conda activate langchain && pytest tests/unit/agentic_rag/test_middleware.py -v
```

Expected: 3 PASS（2 knowledge_memory + 1 bare_case）

- [ ] **Step 4: Commit**

```bash
git add src/knowflow/agentic_rag/middleware.py tests/unit/agentic_rag/test_middleware.py
git commit -m "refactor(middleware): 简化 build_system_prompt 仅保留 knowledge_memories"
```

---

### Task 5: `tools.py` — `write_answer` 尾部追加草稿记忆 + exit_prompt

**Files:**
- Modify: `src/knowflow/agentic_rag/tools.py`

- [ ] **Step 1: 在 `write_answer` 中拼接草稿记忆和 exit_prompt**

在 `make_write_answer()` 函数内，构建最终 ToolMessage content 时，拼接 `<draft_memory>` 和 `<exit_prompt>`。

定位到当前构建 `message_updates` 的位置（`ToolMessage(content=f"已记录 {len(indexes)} 个子问题的掌握情况。", ...)`），修改 content：

```python
# 构建当前 ToolMessage 内容：确认信息 + 草稿记忆 + (可选)退出提示
content = f"已记录 {len(indexes)} 个子问题的掌握情况。"

# 追加草稿记忆
draft_xml = format_draft_memory(
    state_dict.get("sub_queries", []),
    master_info,
)
if draft_xml:
    content += f"\n\n{draft_xml}"

# remaining_searches 已达上限时，追加退出提示
if state_dict.get("remaining_searches", 0) <= 0:
    content += get_exit_prompt()

message_updates.append(ToolMessage(
    content=content,
    tool_call_id=runtime.tool_call_id,
))
```

同时在文件顶部新增 import：

```python
from knowflow.agentic_rag.prompts import format_draft_memory, get_exit_prompt
```

---

### Task 6: `test_tools.py` — 新增 write_answer 返回内容测试

**Files:**
- Modify: `tests/unit/agentic_rag/test_tools.py`

- [ ] **Step 1: 新增测试 — verify draft_memory in write_answer ToolMessage**

在 `TestWriteAnswerEdgeCases` 类中新增：

```python
    def test_tool_message_includes_draft_memory(self) -> None:
        """write_answer ToolMessage should include <draft_memory>."""
        state: dict = {
            "sub_queries": ["q0", "q1"],
            "mastered_info": ["[待查证]", "[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "c0", "title": "t0", "source_path": ""},
                "[c1]": {"chunk_id": "id_b", "content": "c1", "title": "t1", "source_path": ""},
            },
            "remaining_searches": 2,
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0, 1],
            answers=["答0", "答1"],
            markers=[["[c0]"], ["[c1]"]],
            runtime=runtime,
        )

        assert isinstance(result, Command)
        msgs = result.update["messages"]
        # Find the summary ToolMessage
        summary_msgs = [
            m for m in msgs
            if isinstance(m, ToolMessage) and "已记录" in str(m.content)
        ]
        assert len(summary_msgs) == 1
        content = summary_msgs[0].content
        assert "<draft_memory>" in content
        assert "| 0 | q0 | 答0 |" in content
        assert "| 1 | q1 | 答1 |" in content
        assert "</draft_memory>" in content
```

- [ ] **Step 2: 新增测试 — verify exit_prompt in write_answer when remaining==0**

```python
    def test_tool_message_includes_exit_prompt_when_no_remaining(self) -> None:
        """write_answer ToolMessage should include <exit_prompt> when remaining_searches == 0."""
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "c0", "title": "t0", "source_path": ""},
            },
            "remaining_searches": 0,
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0],
            answers=["答0"],
            markers=[["[c0]"]],
            runtime=runtime,
        )

        msgs = result.update["messages"]
        summary_msgs = [
            m for m in msgs
            if isinstance(m, ToolMessage) and "已记录" in str(m.content)
        ]
        assert len(summary_msgs) == 1
        content = summary_msgs[0].content
        assert "<exit_prompt>" in content
        assert "检索轮数已达上限" in content
```

- [ ] **Step 3: 新增测试 — verify no exit_prompt when remaining > 0**

```python
    def test_tool_message_no_exit_prompt_when_remaining_positive(self) -> None:
        """write_answer ToolMessage should NOT include <exit_prompt> when remaining_searches > 0."""
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "c0", "title": "t0", "source_path": ""},
            },
            "remaining_searches": 2,
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0],
            answers=["答0"],
            markers=[["[c0]"]],
            runtime=runtime,
        )

        msgs = result.update["messages"]
        summary_msgs = [
            m for m in msgs
            if isinstance(m, ToolMessage) and "已记录" in str(m.content)
        ]
        assert len(summary_msgs) == 1
        assert "检索轮数已达上限" not in summary_msgs[0].content
```

- [ ] **Step 4: 运行测试确认通过**

```bash
conda activate langchain && pytest tests/unit/agentic_rag/test_tools.py -v
```

Expected: 全部 PASS（包括新增 3 个 + 已有 13 个）

- [ ] **Step 5: Commit**

```bash
git add src/knowflow/agentic_rag/tools.py tests/unit/agentic_rag/test_tools.py
git commit -m "feat(tools): write_answer 返回追加 <draft_memory> + <exit_prompt>"
```

---

### Task 7: `service.py` — Cache 统计改为 token 维度

**Files:**
- Modify: `src/knowflow/agentic_rag/service.py`
- Modify: `src/knowflow/evaluation/experiment.py`

- [ ] **Step 1: 修改 `_log_cache_summary()` 方法**

删除 `hit_calls` 变量及相关逻辑。将 `hit_rate` 改为 token 维度：

```python
    def _log_cache_summary(self, messages: list) -> None:
        """Aggregate usage_metadata across all AIMessages, print token-level cache stats."""
        total_calls = 0
        total_input = 0
        total_cached = 0
        total_output = 0

        for msg in messages:
            usage = getattr(msg, "usage_metadata", None)
            if not usage:
                continue
            total_calls += 1
            inp = usage.get("input_tokens", 0)
            out = usage.get("output_tokens", 0)
            details = usage.get("input_token_details", {}) or {}
            cached = details.get("cache_read", 0)

            total_input += inp
            total_cached += cached
            total_output += out

        if total_calls == 0:
            self._last_cache_stats = None
            return

        cache_hit_rate = (
            total_cached / total_input * 100 if total_input > 0 else 0
        )
        print(
            f"[cache] {total_calls} LLM calls | "
            f"tokens: in={total_input} cached={total_cached} out={total_output} "
            f"({cache_hit_rate:.0f}%)"
        )

        self._last_cache_stats = {
            "calls": total_calls,
            "input_tokens": total_input,
            "cached_tokens": total_cached,
            "output_tokens": total_output,
            "cache_hit_rate": cache_hit_rate,
        }
```

- [ ] **Step 2: 更新 `experiment.py` 读取 key**

```python
# 之前
hit_rate = (stats["hit_rate"] / 100) if stats else None

# 之后
hit_rate = (stats["cache_hit_rate"] / 100) if stats else None
```

- [ ] **Step 3: 运行测试确认通过**

```bash
conda activate langchain && pytest tests/unit/agentic_rag/test_service.py -v
```

Expected: all PASS

- [ ] **Step 4: Commit**

```bash
git add src/knowflow/agentic_rag/service.py src/knowflow/evaluation/experiment.py
git commit -m "refactor(service): cache 统计从调用次数维度改为 token 维度"
```

---

### Task 8: `agentic_system.md` — 文档同步

**Files:**
- Modify: `configs/prompts/agentic_system.md`

- [ ] **Step 1: XML 标签参考表格新增两行**

在 `<knowledge_memories>` 行之后新增：

```markdown
| `<draft_memory>` | write_answer 返回中的草稿记忆，包含所有子问题及其掌握状态，格式为 markdown table |
| `<exit_prompt>` | write_answer 返回中的终止提示，仅检索轮数耗尽时出现 |
```

- [ ] **Step 2: 规则文字调整**

三处替换：
- `查看草稿记忆中的缺口` → `查看 write_answer 返回中 <draft_memory> 的缺口`
- `草稿记忆中存在 [待查证] 占位符时` → `<draft_memory> 中存在 [待查证] 时`
- `当 system prompt 中出现"检索轮数已达上限"提示时` → `当 write_answer 返回中出现 <exit_prompt> 时`

- [ ] **Step 3: 新增格式说明 section**

在 `## knowledge_memories 格式` 之后新增：

```markdown
## draft_memory 格式（write_answer 返回末尾）

```xml
<draft_memory>

| # | 子问题 | 掌握情况 |
|---|--------|---------|
| 0 | 员工差旅报销上限是多少？ | 根据政策，国内住宿上限 500 元/晚 |
| 1 | 超出上限由谁审批？ | [待查证] |

</draft_memory>
```

## exit_prompt 格式（write_answer 返回末尾，remaining==0 时）

```xml
<exit_prompt>

⚠️ 检索轮数已达上限

你已用完配置允许的最大检索轮数。请**立即**基于当前草稿记忆中的掌握信息，
生成 FinalAnswer 并结束。**不得再调用任何 tool**。

</exit_prompt>
```
```

- [ ] **Step 4: Commit**

```bash
git add configs/prompts/agentic_system.md
git commit -m "docs(prompt): 同步 <draft_memory> <exit_prompt> 标签说明及规则"
```

---

### Task 9: 全量回归测试

- [ ] **Step 1: 运行全部 unit tests**

```bash
conda activate langchain && pytest tests/unit/agentic_rag/ -v
```

Expected: all PASS

- [ ] **Step 2: 运行 integration tests（如有）**

```bash
conda activate langchain && pytest tests/integration/ -v
```

- [ ] **Step 3: 最终 commit（如有遗漏）**

```bash
git status
git add <any remaining files>
git commit -m "test: 全量回归通过"
```
