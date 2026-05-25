# 04 Indexing

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 职责

Indexing 模块把 Knowledge Base 中的源文档构建为可检索索引。

```text
Document Registry
  -> Loader
  -> LlamaIndex NodeParser
  -> Embedding
  -> Dense Vector Index: Chroma
  -> Sparse Lexical Retriever: BM25
```

Chroma 负责向量检索索引。BM25 是独立 sparse lexical retriever，需要基于同一批 nodes 单独构建、持久化或加载；它不是 Chroma 的检索模式。

## 更新单元

v1 以 document 为修改单元，通过 `doc_id` 管理其派生 chunks/nodes。

不维护自定义 chunk ID / node ID，基础 node 标识交给 LlamaIndex。

## Node Metadata

每个 node 必须写入：

```text
doc_id
title
source_path
status
doc_type
version
updated_at
```

其中 `source_path` 来自 `documents.json` 的 key，其余字段来自 registry value。

## 构建规则

```text
init:
  读取并解析 registry 中的所有 documents
  -> 构建 Chroma
  -> 从全部当前 nodes 构建并持久化 BM25

add:
  读取新文档
  -> 以 source_path 查找 registry metadata
  -> parse nodes
  -> 写入 metadata
  -> add 到 Chroma
  -> 重新读取并解析 registry 中的所有 documents
  -> 从全部当前 nodes 重建并持久化 BM25

update:
  根据 doc_id 删除 Chroma 中的旧 nodes
  -> 读取当前文档
  -> 以 source_path 查找 registry metadata
  -> parse nodes
  -> 写入 metadata
  -> add 新 nodes 到 Chroma
  -> 重新读取并解析 registry 中的所有 documents
  -> 从全部当前 nodes 重建并持久化 BM25

rebuild:
  清理 Chroma 与 BM25 派生索引
  -> 读取并解析 registry 中的所有 documents
  -> 重建 Chroma
  -> 从全部当前 nodes 重建并持久化 BM25
```

`status` 是 Retriever 阶段的过滤 metadata，不影响 Indexing 阶段是否构建文档索引。`inactive` 文档同样被索引，以支持历史版本查询和维护。

## BM25 更新策略

v1 使用 LlamaIndex `BM25Retriever`。该接口提供基于 nodes 构建、持久化和加载的能力，不依赖自定义 BM25 增量写入或删除机制。

因此 BM25 采用固定全量重建策略：

- `init` / `rebuild`：基于 registry 中全部 documents 的当前 nodes 构建 BM25。
- `add` / `update`：Chroma 完成 document 级增量变更后，BM25 基于 registry 中全部 documents 的当前 nodes 重建并持久化。
- BM25 的全量范围包括 `active` 与 `inactive` documents。

该策略使 BM25 的全量语料统计随文档集合和文档内容同步更新，并保持 v1 的索引维护路径可验证。

## Chroma 必须全量重建的情况

- parser 类型变化。
- `chunk_size` / `overlap` 变化。
- embedding model 变化。
- 索引结构变化。

以上变化触发 Chroma 与 BM25 一起全量重建。与之不同，普通 document `add` / `update` 只对 Chroma 做 document 级增量变更，但仍全量重建 BM25。

## 边界

Indexing 不调用 Ask API，不调用 Runtime RAG，不运行 Ragas，不写 Phoenix dataset。
