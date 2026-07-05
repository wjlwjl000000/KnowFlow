# 07 Ask API

Status: Accepted
Last Updated: 2026-07-03
Owner: KnowFlow

## 职责

Ask API 是 HTTP 适配层，负责创建问答请求、推送状态、保存最小 request 状态。

它不直接实现检索、prompt、LLM 或 evaluator。

支持双模式：
- `runtime_rag`：单线检索 → 生成（RuntimeRAGService）
- `agentic_rag`：LLM 驱动的迭代研究循环（AgenticRAGService）

## API

### POST /api/ask

行为：

```text
创建 request
-> 按 mode 选择执行管线
-> 启动后台 RAG / AgenticRAG task
-> 立即返回 request_id + request_status
```

请求体：

```json
{
  "question": "请描述公司的差旅报销流程",
  "mode": "runtime_rag"
}
```

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `question` | string | 是 | 用户问题 |
| `mode` | `runtime_rag` \| `agentic_rag` | 否 | 问答模式，默认 `runtime_rag` |

响应示例：

```json
{
  "request_id": "ask_123",
  "request_status": "running"
}
```

### GET /api/ask/{request_id}/events

使用 SSE 推送：

```text
status
trace
result
error
```

## 请求状态与处理阶段

`request_status` 表示 Ask request 整体生命周期：

```text
running
completed
failed
```

### RuntimeRAG 阶段

`stage` 表示请求仍在执行时所处的 Runtime RAG 阶段：

```text
queued
retrieving
selecting_context
building_prompt
generating
```

### AgenticRAG 阶段

AgenticRAG 模式使用不同的阶段描述，反映迭代研究过程：

```text
queued
researching     ← 拆解子问题、检索、记录发现（可能多轮）
synthesizing    ← 生成最终回答
```

> **注意**：AgenticRAG 的 `researching` 阶段可能持续较长时间（多轮 tool calling），前端应显示可变的进度状态而非固定步骤。

SSE `status` 事件格式：

```json
{
  "request_id": "ask_123",
  "request_status": "running",
  "stage": "researching",
  "mode": "agentic_rag"
}
```

## SSE result

### RuntimeRAG 结果

```json
{
  "request_id": "ask_123",
  "request_status": "completed",
  "mode": "runtime_rag",
  "response_type": "grounded_answer",
  "answer": "...",
  "citations": [
    {
      "doc_id": "a1b2c3d4",
      "title": "差旅报销制度",
      "quote": "..."
    }
  ],
  "total_tokens": 1200,
  "latency_ms": 3200
}
```

### AgenticRAG 结果

```json
{
  "request_id": "ask_456",
  "request_status": "completed",
  "mode": "agentic_rag",
  "answer": "基于已掌握证据可以直接回答的内容...",
  "unanswerable": "关于XX部分，当前知识库中未找到相关信息...",
  "sources": [
    "差旅报销制度第3.2条规定：员工出差住宿费用...",
    "财务审批流程第1.5条..."
  ],
  "total_tokens": 4500,
  "latency_ms": 8200
}
```

| 字段 | 模式 | 说明 |
|------|------|------|
| `response_type` | RuntimeRAG | `grounded_answer` / `partial_evidence` / `no_evidence` |
| `citations` | RuntimeRAG | 后端生成的引用列表 |
| `unanswerable` | AgenticRAG | 无法回答的部分及原因，全部可回答时为 `null` |
| `sources` | AgenticRAG | LLM 主动引用的原文 chunk 内容列表 |

## SSE error

```json
{
  "request_id": "ask_123",
  "request_status": "failed",
  "stage": "generating",
  "error_type": "llm_error",
  "message": "Unable to generate an answer.",
  "retryable": true
}
```

失败事件中的 `stage` 表示失败发生时的处理阶段。

## SSE trace

Trace info 不要求 `POST /api/ask` 立即返回。后台任务创建 Phoenix trace 后，通过 SSE 推送：

```json
{
  "request_id": "ask_123",
  "trace_url": "..."
}
```

## 本地状态

SQLite 只保存 Ask request 最小状态：

```text
request_id
request_status
stage
mode
trace_ref_json
answer_json
error_json
created_at
updated_at
```

SQLite 不是 Ask 历史页面的数据源，不保存 Phoenix trace 或 evaluation result。
