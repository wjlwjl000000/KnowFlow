# 08 Phoenix Integration

Status: Accepted
Last Updated: 2026-05-24
Owner: KnowFlow

## 职责

Phoenix Integration 是 KnowFlow 对 Phoenix / OpenInference 的薄封装。

Phoenix 是 v1 必需依赖，负责：

- Trace。
- Span。
- Dataset。
- Experiment。
- Evaluator result。
- Token / latency / input / output 展示。

KnowFlow 不重新定义 Phoenix Trace schema。

## 建议接口

```text
init_phoenix()
instrument_llamaindex()
instrument_langchain()
load_dataset()
run_experiment()
build_trace_url()
```

## Trace 记录

KnowFlow 依赖 Phoenix / OpenInference 记录：

- span hierarchy。
- LLM input / output。
- prompt / messages。
- retriever documents。
- chunk content。
- document metadata。
- retrieval score。
- model name。
- token usage。
- latency。

Retriever documents 通过 Phoenix / OpenInference 的 Retriever span attributes 记录，不在 KnowFlow 本地维护重复 schema。

## 边界

Phoenix Integration 不做：

- 本地 Trace schema。
- 本地 Evaluation result schema。
- T2E / E2T 映射。
- ChainMap / ExperimentMap。
- RAG 业务编排。
- evaluator 业务计算。
- 前端页面。

## 前端跳转

前端不 iframe 嵌入 Phoenix。

Ask 页面收到 SSE trace 事件后显示 Phoenix 外链；没有具体 trace URL 时跳转到 `phoenix.endpoint`。
