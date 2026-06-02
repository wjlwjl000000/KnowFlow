# KnowFlow v1 检索问题汇总报告

Status: Resolved
Created: 2026-06-02

## 概述

Chunking 优化完成后，检索效果仍然不理想。用户通过 Phoenix Trace 观察到三个异常现象：

1. **BM25 检索召回的全是 FAQ 文档节点，且 score=0**
2. **向量检索召回的节点也以 FAQ 为主，所有节点 score 不超过 0.4**
3. **两种方式召回均未命中目标节点**

经诊断，确认三个独立根因。以下逐一记录。

---

## 问题 1: BM25 tokenizer 对中文完全失效

### 现象

- BM25 返回的所有节点中，仅 FAQ 文档节点有 score>0（约 2.51），其余全部 score=0.000
- 非 FAQ 查询（如"年假怎么申请"）全部 score=0.000，BM25 完全不可用
- 向量检索不受影响（仍能返回结果）

### 根因

`bm25s.tokenization.tokenize()` 默认使用 `token_pattern=r"(?u)\b\w\w+\b"`。

此正则表达式对中文无效，原因有二：

1. **`\b`（word boundary）对中文无效**：中文文本中字符之间没有"词边界"（只有空格/标点前后有），`\b` 匹配不到任何位置
2. **`\w\w+` 要求至少 2 个字符**：即使 `\b` 正确匹配，单个中文字符（如"是""的"）也会被丢弃

结果：整个中文句子被当成 **1 个 token**。

```
索引端: "一线城市住宿标准是650元" → 1 个 token (整个句子)
查询端: "一线城市住宿标准是多少"      → 1 个 token (整个查询)
匹配:   两个 token 必须完全相同 → 几乎不可能匹配
```

FAQ 节点侥幸命中是因为 breadcrumb 中的问题文本恰好与查询有字符重叠（如 `Q6：一线城市住宿标准是多少？` 包含完整查询文本），在单 token 匹配中碰巧对上。

### 解决方案

**BM25 索引端**（`BM25Adapter.rebuild_and_persist`）：

1. 用 `jieba.cut()` 对中文文本进行分词
2. 用空格连接分词结果：`"一线 城市 住宿 标准 是 多少"`
3. 修改 `token_pattern=r"\S+"`（匹配任意非空白字符序列，避免 `\w\w+` 丢弃单字词）
4. 设置 `stopwords=None`（关闭对中文无效的英文停用词）

**BM25 检索端**（新增 `ChineseBM25Retriever`）：

- 继承 `BM25Retriever`，重写 `_retrieve()` 方法
- 对查询字符串同样用 jieba 分词后再传给底层 BM25
- 使用 `token_pattern=r"\S+"` 与索引端保持一致

**影响范围**：

| 文件 | 变更 |
|------|------|
| `pyproject.toml` | 新增 `jieba` 依赖 |
| `src/knowflow/indexing/service.py` | `BM25Adapter.rebuild_and_persist()` — jieba 预分词 |
| `src/knowflow/retrieval/bm25_loader.py` | 新增 `ChineseBM25Retriever`；`load_filtered()` 使用新类 |

---

## 问题 2: FAQ 节点在向量检索中排名虚高（breadcrumb 注入污染）

### 现象

- 向量检索 top-8 中 50%+ 是 FAQ 节点，即使查询与 FAQ 主题无关
- FAQ 文档中的面包屑 `[FAQ > 差旅与报销 > Q6：一线城市住宿标准是多少？]` 含完整问题文本
- 查询 `一线城市住宿标准是多少` → FAQ Q6 score=0.3769，v2 policy（含住宿标准表格）score=0.3401
- 虽然两者都相关，但 FAQ 因面包屑与查询完全一致而得到虚高分数

### 根因

`_postprocess_nodes` 的 Step 3 将 breadcrumb 注入到 content 最前面：

```
[Breadcrumb: 文档标题 > H2 > H3]
原始 chunk 正文...
```

这个 breadcrumb 被一起送入 embedding 和 BM25 索引中：

- **FAQ 节点**：H3 标题就是 Q&A 的问题文本（如 `Q6：一线城市住宿标准是多少？`），breadcrumb 天然包含查询关键词
- **Policy 节点**：breadcrumb 只含章节名（如 `差旅与报销制度 > 3. 住宿标准`），与自然语言查询的语义重叠度低

效果：FAQ 节点在嵌入空间中"离查询更近"，挤占了 policy 文档的排名位置。

### 解决方案

**去掉 content 注入，改为 metadata 传递。**

1. **`_postprocess_nodes` Step 3 改为**：计算 breadcrumb → 存入 `node.metadata["header_path"]` → **不修改 content**
2. **`NodeMetadata` 新增 `header_path: str` 字段**：breadcrumb 作为结构化元数据传递
3. **`build_contexts_xml` 读取 `ctx.metadata.header_path`**：在 `<context>` 标签中添加 `section` 属性

LLM 收到的上下文从：
```xml
<context index="0" doc_id="xxx" title="xxx">
[差旅与报销 > Q6：一线城市住宿标准是多少？]
### Q6：一线城市住宿标准是多少？
...
</context>
```

变为：
```xml
<context index="0" doc_id="xxx" title="xxx" section="差旅与报销 > Q6：一线城市住宿标准是多少？">
### Q6：一线城市住宿标准是多少？
...
</context>
```

**效果**：
- Embedding 只编码正文内容，FAQ 和 policy 文档在检索时公平竞争
- LLM 依然通过 `section` 属性获取文档层级上下文
- BM25 不再被 breadcrumb 中的重复问题文本污染

**影响范围**：

| 文件 | 变更 |
|------|------|
| `src/knowflow/contracts/retrieval.py` | `NodeMetadata` 新增 `header_path: str` 字段 |
| `src/knowflow/indexing/service.py` | `_postprocess_nodes` Step 3 — breadcrumb 存入 metadata 而非 content |
| `src/knowflow/runtime/prompt.py` | `build_contexts_xml` — 输出 `section` 属性 |

---

## 问题 3: ZhipuAI embedding-3 语义区分度不足

### 现象

- 向量检索最高分仅 0.4519（查询 `出差报销需要哪些材料` vs FAQ Q5）
- 大部分查询的 top-1 score 在 0.3-0.4 区间
- 非 FAQ 查询（如 `试用期多久`）的 top-8 结果完全不相关

### 根因

ZhipuAI `embedding-3`（2048 维）对中文短文本的语义区分度不够理想。查询和文档之间的余弦相似度集中在 0.3-0.45 的窄区间，难以有效区分配相关和不相关文档。

### 解决方案

**切换到 BAAI `bge-large-zh-v1.5`（1024 维）**，通过 SiliconFlow API 服务。

`.env` 中已预配置：
```
EMBEDDINGS_MODEL="BAAI/bge-large-zh-v1.5"
EMBEDDINGS_API_KEY="sk-..."
EMBEDDINGS_BASE_URL="https://api.siliconflow.cn/v1"
```

`config.yaml` 变更：
```yaml
# 变更前
embedding:
  provider: zhipuai
  model: embedding-3

# 变更后
embedding:
  provider: embeddings
  model: BAAI/bge-large-zh-v1.5
```

`resolve_embedding_env` 的 `else` 分支将 `provider: embeddings` 映射到 `EMBEDDINGS_API_KEY` / `EMBEDDINGS_BASE_URL` 环境变量。

现有 `OpenAIEmbedding` + `model_name` override 模式对 SiliconFlow 的 OpenAI 兼容 API 同样适用，`main.py` 和 `cli.py` 无需修改。

**影响范围**：

| 文件 | 变更 |
|------|------|
| `configs/config.yaml` | `embedding.provider` 和 `embedding.model` 更新 |

---

## 修复前后对比

| 维度 | 修复前 | 修复后（预期） |
|------|--------|---------------|
| BM25 召回率 | 0%（仅少数 FAQ 侥幸命中） | 正常（jieba 分词提供词汇级匹配） |
| BM25 score | 0.000 或 2.5（二值化） | 连续分布，反映真实相关性 |
| 向量检索 FAQ 偏置 | FAQ 节点因 breadcrumb 虚高 1-2 位 | 消除（content 不含问题文本） |
| 嵌入区分度 | 0.3-0.45 窄区间 | bge-large-zh 预期改善 |
| LLM 层级上下文 | content 中的 `[ ]` 面包屑 | XML `section` 属性传递 |

---

## 后续验证要点

- [ ] `knowflow-kb rebuild` 重建全部索引（必须 — 内容/嵌入维度/tokenization 全部变更）
- [ ] 关键查询端到端测试：`一线城市住宿标准是多少`、`年假怎么申请`、`试用期多久`、`报销需要哪些材料`
- [ ] Phoenix Trace 确认 BM25 score 不再恒为 0、向量检索 top-8 含目标节点
- [ ] 确认 bge-large-zh-v1.5 的 1024 维嵌入与 Chroma 兼容
