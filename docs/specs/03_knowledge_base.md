# 03 Knowledge Base

Status: Accepted
Last Updated: 2026-05-24
Owner: KnowFlow

## 职责

Knowledge Base 模块管理人工维护资产：

```text
knowledge_base/
  documents/
  documents.json
  ragas_dataset.csv
```

它不负责构建索引，也不输出 LlamaIndex nodes。

## Document Registry

`knowledge_base/documents.json` 是文档元数据 source of truth。

Registry 使用 `source_path` 作为 key，因为 indexing pipeline 会按文件路径读取文档，再查 registry，把 metadata 写入 node。

结构：

```json
{
  "documents/travel_policy.md": {
    "doc_id": "a1b2c3d4",
    "title": "差旅报销制度",
    "status": "active",
    "doc_type": "policy",
    "version": "v1",
    "updated_at": "2026-05-24"
  }
}
```

## Metadata 字段

v1 文档 metadata 只保留：

```text
doc_id
title
status
doc_type
version
updated_at
```

规则：

- JSON key 是相对 `knowledge_base/` 的文档路径，例如 `documents/travel_policy.md`。
- value 中不重复保存 `source_path`，写入 node metadata 时由 key 生成。
- `doc_id` 使用 8 位短 UUID 风格标识，例如 `uuid4().hex[:8]`。
- `doc_id` 必须全局唯一。
- registry key 必须全局唯一。
- `status` 只能是 `active` 或 `inactive`。
- `doc_type` 只能是 `policy`、`process`、`faq`、`api_reference`、`other`。
- 不使用 `access_roles`。

## 文档维护动作

v1 通过 CLI/脚本显式维护，不做前端管理 UI。

动作：

- `init`：初始化索引。
- `add`：新增文档并更新 registry。
- `update`：更新文档并保留 `doc_id`。
- `rebuild`：全量重建索引。
- `list`：查看 registry。
- `show`：查看单个文档 metadata。

active 和 inactive 文档都必须可管理。默认检索只使用 active 文档，但 inactive 文档仍用于历史查询和维护。
