# 检索策略优化方案

Status: Accepted
Created: 2026-06-16
Last Updated: 2026-07-03
Owner: KnowFlow

## 概要

在现有 Hybrid RRF 检索基础上（top_k=16, top_n=8），引入三阶段优化：

1. **查询重写** — Gemini 2.5 Flash 双路并行重写，分别适配 BM25 和向量检索
2. **重排序** — bge-reranker-base（ONNX）渠道内独立精排
3. **Top-K 扩容** — top_k: 16→20, top_n: 8→12

---

## 1. 架构变更

```
原流程:
  query → build_retriever(hybrid_rrf) → top_n=8 → LLM

新流程:
  query → [QueryRewriter: Gemini 2.5 Flash, asyncio.gather]
              ├── bm25_query   → BM25 Retriever (top_k=20)  → Reranker (bge-reranker-base) ─┐
              └── vector_query → Vector Retriever (top_k=20) → Reranker (bge-reranker-base) ─┤
                                                                                              ├── Merge & Dedup → top_n=12 → LLM
```

### 1.1 关键设计决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 双路独立检索 | BM25 / 向量各自用专用 query + 独立 retriever | BM25 对关键词敏感，向量对语义敏感，混用互相干扰 |
| 先重排后合并 | 各渠道内 Reranker 精排后再合并 | 提高原本分数低但价值高的 chunk，避免合并后被埋没 |
| 合并去重策略 | 同 chunk 保留 rerank 分高的 | 去重不丢信息 |
| Reranker 模型 | bge-reranker-base ONNX | 已有本地模型，CPU 推理即可，无需 API 调用 |

---

## 2. 阶段一：查询重写

### 2.1 QueryRewriter

- **模型**: Gemini 2.5 Flash（OpenAI 兼容 API）
- **并行策略**: `asyncio.gather` 同时发起两个重写请求，耗时约等于单次调用
- **Prompt 差异**:

| 渠道 | 重写方向 | 示例 |
|------|----------|------|
| BM25 | 提取/展开关键词、实体、术语，侧重精确匹配 | "加班费计算规则" → "加班费 加班工资 计算方法 工时制度 1.5倍 2倍" |
| 向量 | 自然语言语义描述，补充上下文和同义表达 | "加班费计算规则" → "员工在法定节假日或超出标准工时的加班应如何计算加班费用" |

### 2.2 后处理

- 从 LLM 响应中提取纯文本 query 字符串
- Trim 空白、去除 markdown 标记

### 2.3 检索链路改造

- 废除当前 `build_retriever()` 的统一混合检索
- BM25 侧: `bm25_query` → `ChineseBM25Retriever` 纯 BM25
- 向量侧: `vector_query` → `VectorIndexRetriever` 纯向量
- `RetrievalService.retrieve()` 改为双路异步

### 2.4 文件变更

| 文件 | 变更 |
|------|------|
| `src/knowflow/retrieval/service.py` | 新增 `QueryRewriter` 类；`retrieve()` 改造为双路 |
| `src/knowflow/config.py` | 新增 `QueryRewriterConfig` 配置模型 |
| `configs/config.yaml` | 新增 `query_rewriter` 配置段 |
| `configs/prompts/rewrite_bm25.md` | **新建** BM25 重写 prompt |
| `configs/prompts/rewrite_vector.md` | **新建** 向量重写 prompt |

---

## 3. 阶段二：重排序

### 3.1 OnnxReranker

- **模型**: `E:\E\projects\models\model\` (`bge-reranker-base`)
- **推理后端**: `optimum.onnxruntime` + `onnx/model.onnx`
- **CPU 推理**，无 GPU 依赖

### 3.2 接口

```python
class OnnxReranker:
    def __init__(self, model_path: str):
        """加载 ONNX 模型和 tokenizer"""

    def rerank(self, query: str, chunks: list[str]) -> list[tuple[int, float]]:
        """
        输入: query + chunk 文本列表
        输出: [(原始索引, 相关度分数), ...] 按分数降序
        内部: (query, chunk) pair 批量输入 cross-encoder，一次性推理
        """
```

### 3.3 合并逻辑

```
bm25_results (已精排, 20条)  +  vector_results (已精排, 20条)
  → 去重（同 chunk_id 保留分数高的）
  → 按 rerank_score 降序排列
  → 截断到 top_n=12
```

### 3.4 文件变更

| 文件 | 变更 |
|------|------|
| `src/knowflow/retrieval/reranker.py` | **新建** `OnnxReranker` 类 |
| `src/knowflow/retrieval/service.py` | 集成 Reranker 到双路检索后 |
| `src/knowflow/config.py` | 新增 `RerankerConfig` 配置模型 |
| `configs/config.yaml` | 新增 `reranker` 配置段 |

---

## 4. 阶段三：Top-K 扩容

### 4.1 配置变更

```yaml
# configs/config.yaml
retriever:
  top_k: 20    # 16 → 20
context:
  top_n: 12    # 8 → 12
```

### 4.2 影响评估

- 上下文 token 估算: 12 × 1024(chunk_size) ≈ 12K tokens
- LLM context_window: 128K，占用约 9%
- 合并前总共 40 条候选（20 BM25 + 20 向量），Reranker 批处理量可控

---

## 5. 验证计划

- 运行 `scripts/run_experiment.py` Phoenix 实验，对比优化前后 4 个指标：
  - Faithfulness
  - Answer Relevancy
  - Context Precision
  - NonLLM Context Recall
- 关注 Context Recall 提升（召回覆盖面）和 Answer Relevancy（精排效果）
