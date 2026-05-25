# 11 Storage and Errors

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 本地目录

```text
configs/
  config.yaml
  prompts/
    prompts.yaml
    answer_v1.md

knowledge_base/
  documents/
  documents.json
  ragas_dataset.csv

storage/
  chroma/
  bm25/
  knowflow.sqlite3
```

## 版本控制边界

```text
configs/          进入版本控制，但不得包含 secret
knowledge_base/   进入版本控制
storage/          不进入版本控制
```

Phoenix 负责存储：

```text
Trace
Span
Dataset
Experiment
Evaluator result
```

KnowFlow 本地不重复保存这些数据。

## 错误类型

v1 使用最小错误类型表：

```text
config_error
index_not_ready
retrieval_error
context_too_long
llm_error
llm_output_invalid
phoenix_error
dataset_error
ragas_error
unknown_error
```

## Error Payload

```json
{
  "request_id": "ask_123",
  "request_status": "failed",
  "stage": "retrieving",
  "error_type": "index_not_ready",
  "message": "Knowledge index is not initialized. Run kb init first.",
  "retryable": false
}
```

规则：

- 每个错误包含 `error_type`、`message`、`retryable`。
- Ask 请求错误包含 `request_status = failed` 和失败发生时的 `stage`。
- 前端展示脱敏后的 `message`。
- 不向前端返回 provider 原始错误、API key、完整请求体或敏感响应。
- Phoenix trace 和后端日志可记录更详细的脱敏调试信息。
