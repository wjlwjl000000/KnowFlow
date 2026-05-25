# 05 Retrieval

Status: Accepted
Last Updated: 2026-05-24
Owner: KnowFlow

## 职责

Retrieval 模块接收 query 和配置，返回排序后的 candidate nodes。

它只负责召回、过滤和候选排序。

## 策略

v1 支持：

```text
vector
bm25
hybrid_rrf
hybrid_weighted
```

策略含义：

- `vector`：使用 Chroma / LlamaIndex `VectorStoreIndex` 做 dense retrieval。
- `bm25`：使用 LlamaIndex `BM25Retriever` 做 sparse lexical retrieval。
- `hybrid_rrf`：分别执行 dense 和 sparse retrieval，再用 RRF 合并。
- `hybrid_weighted`：分别执行 dense 和 sparse retrieval，再按权重合并。

Chroma 不承担 BM25 检索。只启用 `vector` 时可以只依赖 Chroma；启用 `bm25` 或 hybrid 策略时，必须构建或加载 BM25 retriever。

配置字段：

```yaml
retriever:
  strategy: hybrid_rrf
  top_k: 16
  hybrid:
    dense_weight: 0.7
    sparse_weight: 0.3
```

## 过滤

过滤在 Retriever 阶段执行。不满足条件的 node 不能占用 `top_k` 候选位。

v1 默认过滤：

```text
status = active
```

可按配置扩展：

```text
doc_type
version
doc_id
```

v1 不做 `access_roles` 和真实权限过滤。

## 输出

Candidate node 至少包含：

```json
{
  "content": "...",
  "metadata": {
    "doc_id": "a1b2c3d4",
    "title": "差旅报销制度",
    "source_path": "documents/travel_policy.md",
    "status": "active",
    "doc_type": "policy",
    "version": "v1",
    "updated_at": "2026-05-24"
  },
  "score": 0.82
}
```

## 边界

Retrieval 不负责：

- response type 判断。
- context selection 之后的逻辑。
- prompt 构造。
- LLM 调用。
- citation 生成。
- token / latency 汇总。
