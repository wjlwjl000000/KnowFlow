# System Prompt 静态化：Agentic RAG Prompt Cache 优化

**日期**: 2026-07-05
**状态**: 已实现

---

## 1. 背景

### 1.1 问题

Agentic RAG 的 `build_system_prompt()` 在 system prompt 中动态拼接以下内容：

- **草稿记忆表** — 每轮 search/write_answer 后变化
- **knowledge_memories XML** — 每个问题不同
- **exit_prompt** — 最后一轮出现

导致每次 LLM 调用的 system prompt 都不同，DeepSeek KV Cache 无法命中 system prompt 部分。

### 1.2 DeepSeek 前缀缓存规则

- 前缀逐 token 精确匹配，任何差异（空格、换行、标点）均导致 cache miss
- 系统自动检测多次请求的公共前缀并独立缓存
- best-effort，不保证 100% 命中

### 1.3 现状

```
Round 1: [agentic_system.md] [草稿表 r1] [knowledge_memories]  → miss
Round 2: [agentic_system.md] [草稿表 r2] [knowledge_memories]  → miss
Round 3: [agentic_system.md] [草稿表 r3] [knowledge_memories + exit_prompt]  → miss
```

---

## 2. 目标

将 system prompt 退化为纯静态文件 `configs/prompts/agentic_system.md`，所有动态内容移出 system prompt，使 DeepSeek 公共前缀缓存 100% 命中 system prompt 部分。

同时将 cache 统计从**调用次数维度**改为 **token 维度**，更精确反映成本节省。

---

## 3. 设计方案

### 3.1 变更矩阵

| 动态元素 | 变更 | 说明 |
|----------|------|------|
| 草稿记忆表 | ✅ 改 | 从 system prompt 移到 `write_answer` ToolMessage 尾部，格式从 markdown table 改为 `<draft_memory>` XML |
| knowledge_memories | ❌ 不动 | 单次调用内不变，保留 system prompt 末尾拼接 |
| exit_prompt | ✅ 改 | 从 system prompt 移到 `write_answer` ToolMessage 尾部，`remaining == 0` 时追加 |

### 3.2 变更后 Cache 效果

```
Round 1: [agentic_system.md] [knowledge_memories]  → hit (公共前缀)
Round 2: [agentic_system.md] [knowledge_memories]  → hit
Round 3: [agentic_system.md] [knowledge_memories]  → hit
```

knowledge_memories 在单次 agent 调用内不变，跨问题之间 DeepSeek 公共前缀检测也能独立缓存 `agentic_system.md` 部分。

---

## 4. 详细变更

### 4.1 `middleware.py` — 简化动态拼接逻辑

**变更**：
- `build_system_prompt()` 只保留 knowledge_memories 拼接，移除草稿记忆表和 exit_prompt 逻辑
- `inject_draft_memory` 中间件保留，继续通过 `@dynamic_prompt` 注入 knowledge_memories
- 移除对 `format_draft_memory`、`get_exit_prompt` 的 import（`format_memories_xml` 保留）

简化后的 `build_system_prompt`：

```python
def build_system_prompt(base_prompt: str, state: dict, context: dict) -> str:
    """仅拼接 knowledge_memories（单次调用内不变，不影响 cache）。"""
    result = base_prompt
    memories = context.get("knowledge_memories")
    if memories:
        result += "\n\n" + format_memories_xml(memories)
    return result
```

**影响**：`tests/unit/agentic_rag/test_middleware.py` 中测试草稿记忆和 exit_prompt 拼接的用例需要调整。

### 4.2 `service.py` — 移除 middleware 注册 + 调整 cache 统计

**a) `create_agent()` 保持不变**：

middleware 注册不动，`inject_draft_memory` 继续工作，只是功能简化为仅拼接 knowledge_memories。

**b) `_log_cache_summary()` 改为 token 维度**：

删除 `hit_calls` 变量及相关逻辑。`hit_rate` 从「命中调用次数 / 总调用次数」改为「缓存命中 tokens / 总输入 tokens」。

```python
# 之前
hit_rate = hit_calls / total_calls * 100
print(f"hits={hit_calls}/{total_calls} ({hit_rate:.0f}%)")
# _last_cache_stats = {..., "hits": hit_calls, "hit_rate": hit_rate, ...}

# 之后
cache_hit_rate = total_cached / total_input * 100 if total_input > 0 else 0
print(f"cache: {total_cached}/{total_input} input tokens ({cache_hit_rate:.0f}%)")
```

`_last_cache_stats` 结构调整为：

```python
{
    "calls": total_calls,
    "input_tokens": total_input,
    "cached_tokens": total_cached,
    "output_tokens": total_output,
    "cache_hit_rate": cache_hit_rate,  # token 维度，0-100
}
```

去掉了旧的 `hits`（调用次数命中）字段。

### 4.3 `tools.py` — `write_answer` 追加动态内容 + `prompts.py` 格式变更

**a) `prompts.py` — `format_draft_memory()` 改为 XML 包裹 markdown table**：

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

外层 `<draft_memory>` 提供语义边界，内层复用原有 markdown table 格式，紧凑省 token。

**b) `prompts.py` — `get_exit_prompt()` 改为 XML 包裹**：

```python
_EXIT_PROMPT = """
<exit_prompt>

## ⚠️ 检索轮数已达上限

你已用完配置允许的最大检索轮数。请**立即**基于当前草稿记忆中的掌握信息，
生成 FinalAnswer 并结束。**不得再调用任何 tool**。未解决的待查证项在 unanswerable 中如实告知用户。

</exit_prompt>"""
```

与 `<draft_memory>` 一致：XML 标签提供语义边界，内层保留 markdown 文本。

**c) `write_answer` 尾部追加草稿记忆 + exit_prompt**：

```python
state_dict = runtime.state
master_info = list(state_dict.get("mastered_info", []))
# ... 处理 indexes/answers/markers，更新 master_info ...

draft_xml = format_draft_memory(
    state_dict.get("sub_queries", []),
    master_info,
)
content = f"已记录 {len(indexes)} 个子问题的掌握情况。"
if draft_xml:
    content += f"\n\n{draft_xml}"

# remaining_searches 已达上限时，追加退出提示
if state_dict.get("remaining_searches", 0) <= 0:
    content += get_exit_prompt()
```

在 ToolMessage 构建时使用此 content。

### 4.4 `agentic_system.md` — 文档同步

**XML 标签参考表格新增两条：**

```markdown
| `<draft_memory>` | write_answer 返回中的草稿记忆，包含所有子问题及其掌握状态 |
| `<exit_prompt>` | write_answer 返回中的终止提示，仅检索轮数耗尽时出现 |
```

**格式示例新增：**

````markdown
## draft_memory 格式（write_answer 返回末尾）

```xml
<draft_memory>

| # | 子问题 | 掌握情况 |
|---|--------|---------|
| 0 | 员工差旅报销上限是多少？ | 根据政策，国内住宿上限 500 元/晚 |
| 1 | 超出上限由谁审批？ | [待查证] |

</draft_memory>
```
````

## exit_prompt 格式（write_answer 返回末尾，remaining==0 时）

```xml
<exit_prompt>
⚠️ 检索轮数已达上限
...
</exit_prompt>
```

**规则文字调整：**

- Workflow 第 4 步「查看草稿记忆中的缺口」→「查看 write_answer 返回中 `<draft_memory>` 的缺口」
- 强制记录规则「草稿记忆中存在 `[待查证]` 占位符时」→「`<draft_memory>` 中存在 `[待查证]` 时」
- 终止规则「当 system prompt 中出现"检索轮数已达上限"提示时」→「当 write_answer 返回中出现"检索轮数已达上限"提示时」

---

## 5. 涉及文件

| 文件 | 操作 | 风险等级 |
|------|------|---------|
| `src/knowflow/agentic_rag/middleware.py` | 简化 `build_system_prompt()`，仅保留 knowledge_memories | 低 |
| `src/knowflow/agentic_rag/service.py` | 调整 `_log_cache_summary` | 低 |
| `src/knowflow/agentic_rag/tools.py` | `write_answer` 附加 `<draft_memory>` + exit_prompt | 中 |
| `src/knowflow/agentic_rag/prompts.py` | `format_draft_memory()` + `get_exit_prompt()` 加 XML 包裹 | 低 |
| `configs/prompts/agentic_system.md` | 新增 `<draft_memory>`、`<exit_prompt>` 标签说明 + 规则文字更新 | 低 |
| `tests/unit/agentic_rag/test_middleware.py` | 同步删除或迁移 | 低 |

---

## 6. 验证计划

1. **单元测试**：`tools.py` 新增测试 — 验证 write_answer ToolMessage 包含草稿表、remaining==0 时 ToolMessage 包含 exit_prompt
2. **中间件测试**：删除 `test_middleware.py` 中测试 `build_system_prompt` 的用例
3. **集成测试**：运行现有 `tests/integration/` 确保端到端行为不变
4. **Cache 统计**：检查 `_log_cache_summary` 输出格式正确，token 维度占比准确
5. **手动验证**：实际调用 DeepSeek API，观察 `prompt_cache_hit_tokens` 指标

---

## 7. 不变项

- `prompts.py` 中三大函数保留：`format_draft_memory`（加 `<draft_memory>` 包裹）、`format_memories_xml`（不变）、`get_exit_prompt`（加 `<exit_prompt>` 包裹）
- knowledge_memories 的查询、格式化、注入方式完全不变
- Agent loop 行为不变（LLM 收到的信息内容等价，仅位置变化）
- Runtime RAG 管线不受影响
