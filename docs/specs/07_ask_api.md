# 07 Ask API

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 职责

Ask API 是 HTTP 适配层，负责创建问答请求、推送状态、保存最小 request 状态。

它不直接实现检索、prompt、LLM 或 evaluator。

## API

### POST /api/ask

行为：

```text
创建 request
-> 启动后台 RAG task
-> 立即返回 request_id + request_status
```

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

`stage` 表示请求仍在执行时所处的 Runtime RAG 阶段：

```text
queued
retrieving
selecting_context
building_prompt
generating
```

SSE `status` 事件格式：

```json
{
  "request_id": "ask_123",
  "request_status": "running",
  "stage": "retrieving"
}
```

## SSE result

```json
{
  "request_id": "ask_123",
  "request_status": "completed",
  "response_type": "grounded_answer",
  "answer": "...",
  "citations": [
    {
      "doc_id": "a1b2c3d4",
      "title": "差旅报销制度",
      "version": "v1",
      "quote": "..."
    }
  ],
  "total_tokens": 1200,
  "latency_ms": 3200
}
```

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
  "phoenix_trace_id": "...",
  "phoenix_trace_url": "..."
}
```

## 本地状态

SQLite 只保存 Ask request 最小状态：

```text
request_id
request_status
stage
trace_ref_json
answer_json
error_json
created_at
updated_at
```

SQLite 不是 Ask 历史页面的数据源，不保存 Phoenix trace 或 evaluation result。
