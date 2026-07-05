# System Prompt 静态化：Agentic RAG Prompt Cache 优化

**日期**: 2026-07-05
**状态**: 设计中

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
| 草稿记忆表 | ✅ 改 | 从 system prompt 移到 `write_answer` ToolMessage 尾部 |
| knowledge_memories | ❌ 不动 | 单次调用内不变，保留 system prompt 末尾拼接 |
| exit_prompt | ✅ 改 | 从 system prompt 移到 `search_knowledge_base` ToolMessage 尾部，`remaining == 0` 时追加 |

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

### 4.3 `tools.py` — 两个 tool 追加动态内容

**a) `write_answer` 尾部追加草稿记忆表**：

```python
draft_table = format_draft_memory(
    state.get("sub_queries", []),
    master_info,  # 已更新的 mastered_info
)
content = f"已记录 {len(indexes)} 个子问题的掌握情况。"
if draft_table:
    content += f"\n\n{draft_table}"
```

在 ToolMessage 构建时使用此 content。

**b) `search_knowledge_base` 尾部追加 exit_prompt**：

```python
content = xml  # search_results XML
if new_remaining == 0:
    content += get_exit_prompt()
```

边界情况：如果 `remaining` 一开始就是 0（LLM 在耗尽后仍尝试搜索），直接返回错误提示 + exit_prompt，不执行检索。

### 4.4 `agentic_system.md` — 文档同步

- 草稿记忆描述从「system prompt 中的 ## 草稿记忆区域」改为「write_answer 返回结果末尾的草稿记忆表」
- 终止规则从「当 system prompt 中出现"检索轮数已达上限"提示时」改为「当 search_knowledge_base 返回中出现"检索轮数已达上限"提示时」
- `<knowledge_memories>` 部分保持不变

---

## 5. 涉及文件

| 文件 | 操作 | 风险等级 |
|------|------|---------|
| `src/knowflow/agentic_rag/middleware.py` | 简化 `build_system_prompt()`，仅保留 knowledge_memories | 低 |
| `src/knowflow/agentic_rag/service.py` | 调整 `_log_cache_summary` | 低 |
| `src/knowflow/agentic_rag/tools.py` | `write_answer` 附加草稿表；`search_knowledge_base` 附加 exit_prompt | 中 |
| `configs/prompts/agentic_system.md` | 文档更新 | 低 |
| `tests/unit/agentic_rag/test_middleware.py` | 同步删除或迁移 | 低 |

---

## 6. 验证计划

1. **单元测试**：`tools.py` 新增测试 — 验证 write_answer ToolMessage 包含草稿表、search ToolMessage 在 remaining==0 时包含 exit_prompt
2. **中间件测试**：删除 `test_middleware.py` 中测试 `build_system_prompt` 的用例
3. **集成测试**：运行现有 `tests/integration/` 确保端到端行为不变
4. **Cache 统计**：检查 `_log_cache_summary` 输出格式正确，token 维度占比准确
5. **手动验证**：实际调用 DeepSeek API，观察 `prompt_cache_hit_tokens` 指标

---

## 7. 不变项

- `prompts.py` 中 `format_draft_memory`、`format_memories_xml`、`get_exit_prompt` 函数保留，调用方从 middleware 变为 tools/service
- knowledge_memories 的查询、格式化、注入方式完全不变
- Agent loop 行为不变（LLM 收到的信息内容等价，仅位置变化）
- Runtime RAG 管线不受影响
