# KnowFlow v1 Specs Index

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 目的

本文维护 KnowFlow v1 正式 spec 目录。旧版设计已备份到 `docs_legacy_2026-05-23/`，当前 specs 只描述最新 v1 基线。

## 文档结构

| 文档 | 说明 |
|---|---|
| [01 Overall Spec](01_overall_spec.md) | 全局目标、边界、闭环、验收标准。 |
| [02 Config](02_config.md) | RuntimeConfig、prompt registry、配置边界。 |
| [03 Knowledge Base](03_knowledge_base.md) | `knowledge_base/`、`documents.json`、文档维护动作。 |
| [04 Indexing](04_indexing.md) | 文档到 Chroma / BM25 的索引构建与更新。 |
| [05 Retrieval](05_retrieval.md) | Retriever 策略、metadata filter、candidate nodes。 |
| [06 Runtime RAG](06_runtime_rag.md) | 问答主流程、response type、structured output、citations。 |
| [07 Ask API](07_ask_api.md) | `/api/ask`、SSE、Ask request 最小状态。 |
| [08 Phoenix Integration](08_phoenix_integration.md) | Phoenix / OpenInference 接入边界。 |
| [09 Evaluation](09_evaluation.md) | Ragas dataset、Phoenix dataset、run_experiment、evaluators。 |
| [10 Frontend](10_frontend.md) | Ask 页面 MVP 和 Phoenix 外链。 |
| [11 Storage and Errors](11_storage_and_errors.md) | 本地存储、版本控制边界、错误类型。 |
| [12 Data Contracts](12_data_contracts.md) | Pydantic 数据模型、校验时机与第三方实体边界。 |

## 模块依赖原则

```text
Frontend -> Ask API -> Runtime RAG -> Retrieval -> Index Storage
                         |
                         v
                    Phoenix Integration

Evaluation -> Runtime RAG
Evaluation -> Phoenix Integration

Indexing -> Knowledge Base
Indexing -> Index Storage
```

任何 spec 不得引入以下反向依赖：

```text
Retrieval -> Runtime RAG
Indexing -> Ask API
Knowledge Base -> Indexing
Phoenix Integration -> Runtime RAG
Frontend -> Phoenix SDK
Evaluation -> Ask API
```
