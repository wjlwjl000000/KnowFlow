# 检索策略优化 — 实施计划

Status: Completed
Created: 2026-06-16
Last Updated: 2026-07-03
Spec: docs/superpowers/specs/2026-06-16-retrieval-strategy-optimization-design.md

## 实施顺序

按 spec 定义的三阶段依次实施，每阶段独立验证后再进入下一阶段。

---

## 阶段一：查询重写

### Step 1.1: 配置模型

**`src/knowflow/config.py`** — 新增 `QueryRewriterConfig`

```python
class QueryRewriterConfig(BaseModel):
    enabled: bool = True
    provider: str = "openai"
    model: str = "gemini-2.5-flash"
    api_key: str = ""
    base_url: str = ""
```

**`configs/config.yaml`** — 新增配置段

```yaml
query_rewriter:
  enabled: true
  provider: openai
  model: gemini-2.5-flash
```

API key / base_url 复用现有 LLM 配置的 env 解析逻辑。

### Step 1.2: Prompt 模板

**`configs/prompts/rewrite_bm25.md`** — 新建

```
你是一个搜索查询优化器。给定用户的原始问题，将其改写为更适合关键词检索（BM25）的查询。

要求：
- 提取核心关键词、实体、专业术语
- 展开缩写和同义词
- 输出纯文本查询字符串，不要解释
```

**`configs/prompts/rewrite_vector.md`** — 新建

```
你是一个搜索查询优化器。给定用户的原始问题，将其改写为更适合语义检索（向量相似度）的查询。

要求：
- 用自然语言完整描述用户意图
- 补充上下文信息和同义表达
- 保持简洁但语义完整
- 输出纯文本查询字符串，不要解释
```

### Step 1.3: QueryRewriter 类

**`src/knowflow/retrieval/service.py`** — 新增 `QueryRewriter` 类

```python
class QueryRewriter:
    """使用 LLM 生成 BM25 和向量两路改写查询。"""

    def __init__(self, config: QueryRewriterConfig):
        self._config = config
        self._llm: ChatOpenAI | None = None  # lazy init

    async def rewrite(self, question: str) -> tuple[str, str]:
        """并行生成 (bm25_query, vector_query)。"""
        ...
```

- `rewrite()` 内部使用 `asyncio.gather` 同时调用两个 prompt
- `_llm` lazy 初始化，读取 api_key/base_url 时从 env 解析

### Step 1.4: 改造 RetrievalService

**`src/knowflow/retrieval/service.py`**

- `retrieve()` 方法拆分为：
  - `_retrieve_bm25(query, top_k)` — 纯 BM25
  - `_retrieve_vector(query, top_k)` — 纯向量
  - `retrieve()` 改为 async，整合 QueryRewriter + 双路检索

- `build_retriever()` 保留但重构接口，支持指定 strategy（"bm25" / "vector"）

### Step 1.5: 上游适配

**`src/knowflow/runtime/service.py`** — `ask()` 中 `self._retrieval.retrieve()` 改为 `await`

**`src/knowflow/ask/service.py`** — `run()` 中 await retrieve

### Step 1.6: 验证

```bash
conda activate langchain
python -m pytest tests/ -x -q --tb=short
```

---

## 阶段二：重排序

### Step 2.1: OnnxReranker

**`src/knowflow/retrieval/reranker.py`** — 新建

```python
class OnnxReranker:
    def __init__(self, model_path: str):
        # 加载 tokenizer + ONNX 模型
        self._tokenizer = AutoTokenizer.from_pretrained(model_path)
        self._model = ORTModelForSequenceClassification.from_pretrained(
            model_path, file_name="onnx/model.onnx"
        )

    @torch.no_grad()
    def rerank(self, query: str, chunks: list[str]) -> list[tuple[int, float]]:
        pairs = [[query, chunk] for chunk in chunks]
        inputs = self._tokenizer(pairs, padding=True, truncation=True,
                                 return_tensors="pt", max_length=512)
        scores = self._model(**inputs).logits.view(-1).float()
        ranked = sorted(enumerate(scores.tolist()), key=lambda x: x[1], reverse=True)
        return ranked
```

### Step 2.2: 配置

**`src/knowflow/config.py`** — 新增 `RerankerConfig`

```python
class RerankerConfig(BaseModel):
    enabled: bool = True
    model_path: str = "E:/E/projects/models/model"
```

**`configs/config.yaml`** — 新增配置段

```yaml
reranker:
  enabled: true
  model_path: E:/E/projects/models/model
```

### Step 2.3: 集成到检索流程

**`src/knowflow/retrieval/service.py`**

- 在双路检索后，各自调用 `reranker.rerank(query, chunks)` 精排
- 合并 + 去重 + 按精排分排序 + 截断到 top_n

```python
def _merge_ranked_results(
    bm25_ranked: list[CandidateNode],
    vector_ranked: list[CandidateNode],
    top_n: int,
) -> list[CandidateNode]:
    """合并双路精排结果，去重，截断。"""
    seen: dict[str, CandidateNode] = {}
    for node in bm25_ranked + vector_ranked:
        cid = node.metadata.get("chunk_id", node.content[:64])
        if cid not in seen or node.score > seen[cid].score:
            seen[cid] = node
    merged = sorted(seen.values(), key=lambda n: n.score, reverse=True)
    return merged[:top_n]
```

### Step 2.4: 验证

```bash
python -m pytest tests/ -x -q --tb=short
```

---

## 阶段三：Top-K 扩容

### Step 3.1: 配置变更

**`configs/config.yaml`**

```yaml
retriever:
  top_k: 20    # 16 → 20
context:
  top_n: 12    # 8 → 12
```

纯配置改动，无代码变更。

### Step 3.2: 验证

```bash
conda activate langchain
python scripts/run_experiment.py
```

对比 Phoenix UI 中实验结果的 Context Recall / Answer Relevancy 变化。

---

## 依赖关系

```
阶段一（查询重写） → 阶段二（重排序） → 阶段三（扩容）
```

阶段三可在阶段二合并逻辑就位后独立调整配置值。
