# 05 Retrieval

Status: Accepted
Last Updated: 2026-05-25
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
- `hybrid_rrf`：使用 LlamaIndex `QueryFusionRetriever`，传入 vector retriever 与 BM25 retriever，并设置 `mode="reciprocal_rerank"`、`num_queries=1`。
- `hybrid_weighted`：使用 LlamaIndex `QueryFusionRetriever`，传入 vector retriever 与 BM25 retriever，并设置 `mode="relative_score"`、`retriever_weights=[dense_weight, sparse_weight]`、`num_queries=1`。

Chroma 不承担 BM25 检索。只启用 `vector` 时可以只依赖 Chroma；启用 `bm25` 或 hybrid 策略时，必须构建或加载 BM25 retriever。

KnowFlow 不实现自定义 hybrid merge 算法。`num_queries=1` 表示 v1 不启用由 LLM 生成额外查询的 QueryFusion 能力。

## BM25 加载适配

BM25 持久化索引包含 registry 中全部 documents 的 nodes，包括 `active` 与 `inactive` 文档。运行时默认检索必须在召回 `top_k` 前应用 `status = active` filter。

LlamaIndex `BM25Retriever` 支持 metadata filters，但其持久化便捷加载入口不作为 v1 依赖的 filter 注入契约。因此 Retrieval 提供最小加载 adapter：

```text
load persisted bm25s.BM25
  -> construct BM25Retriever(existing_bm25=loaded_bm25, filters=active_filter)
  -> use as bm25 strategy or QueryFusionRetriever child retriever
```

该 adapter 只负责将持久化 BM25 与运行时 metadata filter 组合起来，不实现 BM25 算法、不重建 BM25，也不实现 hybrid merge。

配置字段：

```yaml
retriever:
  strategy: hybrid_rrf
  top_k: 16
  hybrid:
    dense_weight: 0.5
    sparse_weight: 0.5
```

- `hybrid_rrf` 可携带权重字段，但基于结果排名进行融合，运行时不读取 `dense_weight` / `sparse_weight`。
- `hybrid_weighted` 读取两个权重；两个值都必须处于 `[0, 1]` 且总和必须等于 `1.0`（允许浮点表示产生的极小误差），随后由 LlamaIndex `relative_score` fusion 归一化、加权排序。

## 过滤

过滤在 Retriever 阶段执行。不满足条件的 node 不能占用 `top_k` 候选位。

v1 默认过滤：

```text
status = active
```

实现规则：

- `vector`：通过 Chroma / LlamaIndex vector retriever 的 metadata filter 应用默认过滤。
- `bm25`：通过 BM25 加载 adapter 构造带 metadata filter 的 `BM25Retriever`。
- `hybrid_rrf` / `hybrid_weighted`：将已各自应用默认过滤的 vector retriever 与 BM25 retriever 传给 `QueryFusionRetriever`。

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

Hybrid 的最终 candidate nodes 是 Retrieval 对 Runtime RAG 的唯一业务输出。Phoenix 是否自动显示 vector / BM25 子 retriever spans 属于 instrumentation 展示能力，不改变 Retrieval 的返回契约。
