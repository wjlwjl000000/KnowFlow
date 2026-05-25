# 04 Indexing

Status: Accepted
Last Updated: 2026-05-24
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

Chroma 负责向量检索索引。BM25 是独立 sparse lexical retriever，需要基于同一批 nodes 单独构建或加载；它不是 Chroma 的检索模式。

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
  构建所有 active documents

add:
  读取新文档
  -> 以 source_path 查找 registry metadata
  -> parse nodes
  -> 写入 metadata
  -> add 到 Chroma
  -> 更新或重建 BM25

update:
  根据 doc_id 删除旧 nodes
  -> 读取当前文档
  -> 以 source_path 查找 registry metadata
  -> parse nodes
  -> 写入 metadata
  -> add 新 nodes
  -> 更新或重建 BM25

rebuild:
  清理派生索引
  -> 重新构建所有 active documents
```

## 必须全量重建的情况

- parser 类型变化。
- `chunk_size` / `overlap` 变化。
- embedding model 变化。
- 索引结构变化。

如果 v1 的 BM25 实现不支持可靠局部更新，则 document add/update 后可以从当前 active nodes 快照重建 BM25。

## 边界

Indexing 不调用 Ask API，不调用 Runtime RAG，不运行 Ragas，不写 Phoenix dataset。
