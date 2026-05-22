# 检索设计

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 KnowFlow v1 的检索实现要求，包括查询输入、候选召回、分数归一化、权限过滤、权威排序、上下文选择和 Trace 记录。

本文档不选择具体全文检索库、向量库或 embedding model。具体技术栈将在后续统一选型时确定。

## 当前决策

v1 使用 Hybrid Retrieval：

```text
关键词/全文检索 + 向量检索 + 元数据过滤 + 规则化权威排序
```

目标不是追求最复杂的重排能力，而是优先保证：

- 可解释
- 可调试
- 适合 Trace 展示
- 适合 Ragas 评估和 Pareto 优化

## 查询输入

Ask 和 Evaluate 进入检索时使用：

```json
{
  "question": "...",
  "user_role": "employee",
  "config": {
    "retriever_type": "hybrid",
    "top_k": 5,
    "embedding_model": "text-embedding-xxx",
    "vector_weight": 0.5,
    "keyword_weight": 0.5,
    "retrieval_weight": 0.7,
    "authority_weight": 0.3
  }
}
```

Trace 中的 `retrieval.queries` 使用数组：

```json
[
  {
    "type": "original",
    "text": "我去上海出差，住宿标准是多少？"
  }
]
```

v1 只允许 `original` query。`rewrite`、`keyword`、`multi_query` 等类型是后续版本能力，不属于 v1 model 枚举，不能在 v1 Trace 中出现。

## 候选召回

Retriever 应支持三种模式：

- `keyword`：只使用关键词/全文检索。
- `vector`：只使用向量检索。
- `hybrid`：同时使用关键词/全文检索和向量检索。

每个候选 chunk 至少记录：

```json
{
  "chunk_id": "...",
  "doc_id": "...",
  "title": "...",
  "section_path": "...",
  "content": "...",
  "keyword_score": 0.82,
  "vector_score": 0.76,
  "retrieval_score": 0.79
}
```

`content` 是已通过权限过滤的候选 chunk 完整内容，用于 Trace 展示和可选 Ragas `retrieved_contexts`。前端可以从 `content` 现场截断生成展示摘要，后端不额外维护候选摘要字段。

## 分数归一化

关键词分和向量分的原始范围可能不同。v1 要求进入 hybrid 组合前先归一化到 `0.0 - 1.0`。

推荐规则：

```text
normalized_score = score / max_score_in_current_query
```

如果某一检索通道没有返回某个 chunk，则该通道分数为 `0.0`。

hybrid 分数：

```text
retrieval_score =
  keyword_score * keyword_weight
  + vector_score * vector_weight
```

要求：

- `keyword_weight + vector_weight` 应等于 `1.0`。
- 如果配置不满足，应在加载 run preset 时校验失败。
- 单通道模式下，未使用通道权重应为 `0.0`。
- 使用 LlamaIndex `QueryFusionRetriever` 时，它只负责检索阶段的 relative score fusion。`retrieval_score` 可以来自该 fusion 结果，但 `keyword_score` 和 `vector_score` 仍必须能从对应子 retriever 结果中追踪并写入 `RetrievalCandidate`。
- 如果某个 chunk 只被单一通道召回，另一个通道的分数记为 `0.0`，不得因为 fusion 后只有总分而丢失分通道 Trace。

## 角色权限过滤

v1 不做真实账号权限系统，但必须做角色模拟过滤。

规则：

```text
如果 user_role 不在 chunk.access_roles 中，则该 chunk 不允许进入候选池和最终上下文。
```

`user_role` 必须属于 [配置管理](08_configuration_management.md) 中定义的 v1 固定角色集合。无效 `user_role` 是 API 输入校验错误，不是 `no_evidence`。

权限过滤必须前置到检索阶段：

- 向量检索必须在 Chroma 查询条件中下沉角色过滤，不得先取回权限外 chunk 再过滤。
- 关键词检索必须使用同一角色过滤约束。使用 BM25 时，应按角色构建可访问 node 集合或 per-role BM25 检索器，不得让权限外 chunk 占用 BM25 top_k 候选位。
- 如果某个索引实现不支持检索前置过滤，该实现不得作为 v1 检索实现。
- 不可访问 chunk 不应占用 `retrieval.candidates` 的候选位。
- 不可访问 chunk 不应进入 `authority_ranking` 或 `context_building.selected_chunks`。

Chroma metadata 建议同时保存原始 `access_roles` 和按角色展开的布尔字段：

```text
access_employee
access_manager
access_hr
access_finance
access_it_admin
access_security
access_developer
access_agent_runtime
access_admin
```

向量检索时使用对应布尔字段作为 metadata filter，例如 `access_employee = true`。这样避免依赖不同版本对 list metadata contains 查询的支持差异。

Trace 可记录权限过滤摘要，用于透明化和调试：

```json
{
  "retrieval": {
    "access_filter": {
      "user_role": "employee",
      "access_filter_applied": true,
      "filter_mode": "pre_retrieval",
      "filtered_out_count": null
    }
  }
}
```

v1 不为了统计 `filtered_out_count` 额外查询权限外 chunk。`filtered_out_count = null` 表示权限过滤已在检索前生效，但未统计被排除数量。

Trace 不得暴露不可访问 chunk 的正文、摘要、分数或 ID，避免透明化界面泄露本不应可见的资料。

## 权威排序

Authority Ranker 在候选召回后执行。

权威排序不是新的检索模型，而是在相关候选上叠加企业知识治理规则。它解决的问题是：相关 chunk 不一定是最应该采用的 chunk。

排序因素：

- `retrieval_score`
- `authority_level`
- `version`
- `effective_date`
- `supersedes`
- `superseded_by`

v1 使用规则化评分。排序分为两层：

1. `retrieval_score`：表示内容相关性。
2. `authority_score`：表示文档权威性、版本有效性和替代关系。

二者都必须使用同一尺度后再合成。`retrieval_score` 和 `authority_score` 都不是概率，而是归一化后的排序效用分，取值范围必须是 `0.0 - 1.0`。

权重表示该维度对最终排序的最大影响幅度。例如 `authority_weight = 0.3` 表示权威性最多影响 `final_score` 的 `0.3`。

```text
final_score =
  retrieval_score * retrieval_weight
  + authority_score * authority_weight
```

默认权重：

```text
retrieval_weight = 0.7
authority_weight = 0.3
```

这两个权重来自 run preset，可通过不同 EvaluationRun 对比调优。

### authority_score 计算

`authority_score` 由两部分组成：

```text
authority_score =
  authority_level_score * authority_level_weight
  + version_status_score * version_weight
```

默认权重：

```text
authority_level_weight = 0.5
version_weight = 0.5
```

要求：

- `authority_level_score` 和 `version_status_score` 必须都在 `0.0 - 1.0` 范围内。
- `authority_level_weight + version_weight` 应等于 `1.0`。
- 如果配置不满足，应在加载 run preset 时校验失败。
- 不使用额外负分或 `clamp` 修正结果。越界分数表示规则或配置错误，应显式失败。

### authority_level_score

权威级别反映文档类型的可信程度。

```text
official_policy > process_guide > api_reference > faq
```

初始给分：

```text
official_policy = 1.0
process_guide = 0.8
api_reference = 0.7
faq = 0.4
```

### version_status_score

版本分反映文档对当前问题的时间有效性。

- 当前问题未指定历史时间或旧版本时，新版优先。
- 如果 chunk 所属文档的 `superseded_by` 存在，则该文档的版本状态分应按“旧版且已被替代”处理。
- `supersedes` 用于解释当前文档替代了哪个旧文档；`superseded_by` 用于判断当前候选是否已被替代。
- 用户明确询问历史规则或旧版时，可以使用旧版文档。
- 替代关系必须来自 `metadata/documents.json` 的显式声明，系统不得仅根据 `title`、`version`、`effective_date` 或 `tags` 自动推断。
- 如果没有显式替代关系，即使标题相同且版本号不同，也不能自动将旧文档降为“已被替代”。
- Document Loader 应在索引构建前校验 `supersedes` 和 `superseded_by` 的双向一致性；不一致时加载失败。

初始给分：

```text
当前有效新版 = 1.0
普通有效文档 = 0.8
旧版但用户明确问历史 = 0.7
旧版且已被替代 = 0.2
```

### FAQ 规则

- FAQ 可作为辅助解释。
- FAQ 不得覆盖正式制度。
- FAQ 与正式制度冲突时，正式制度优先。
- 当 FAQ 与正式制度冲突时，FAQ 不能作为优先依据进入最终上下文，只能作为辅助资料。

排序示例：

默认：

```text
retrieval_weight = 0.7
authority_weight = 0.3
authority_level_weight = 0.5
version_weight = 0.5
```

| chunk | retrieval_score | authority_level_score | version_status_score | authority_score | final_score |
|---|---:|---:|---:|---:|---:|
| 报销 v2 正式制度 | 0.86 | 1.0 | 1.0 | 1.0 | 0.902 |
| 报销 v1 正式制度 | 0.91 | 1.0 | 0.2 | 0.6 | 0.817 |
| 员工服务 FAQ | 0.88 | 0.4 | 0.8 | 0.6 | 0.796 |

在这个例子中，v1 的检索相关性最高，但它是被替代旧版，所以不能排第一。v2 正式制度最终排第一。FAQ 即使相关，也不能覆盖正式制度。

v1 不要求自然语言 `selection_reason` 或 `exclusion_reason` 字段。UI 可根据分数、版本、权威级别和权限字段生成解释。

## 上下文选择

Context Builder 从权威排序后的候选中选择最终 chunk。

规则：

- 默认最多选择 `top_k` 个 chunk。
- `top_k` 来自 run preset。
- 只能从已通过角色权限过滤的候选中选择 chunk。
- 优先选择权威排序靠前的 chunk。
- 避免将已被新版替代的旧版制度与新版制度同时作为同等依据注入。
- 若 FAQ 与正式制度都被选中，Prompt 中必须明确 FAQ 仅作辅助。

对于 `partial_evidence`：

- 如果没有精准命中，但存在相关 chunk，可将相关 chunk 放入 `related_chunks`。
- 回答必须说明“未找到精准匹配资料，以下是检索到的相关信息”。

对于 `no_evidence`：

- 如果没有可用相关 chunk，回答只说明当前知识库无匹配内容。

## Trace 记录要求

检索相关 Trace 至少包括：

```json
{
  "retrieval": {
    "queries": [],
    "access_filter": {
      "user_role": "employee",
      "access_filter_applied": true,
      "filter_mode": "pre_retrieval",
      "filtered_out_count": null
    },
    "candidates": []
  },
  "authority_ranking": [],
  "context_building": {
    "selected_chunks": [],
    "prompt_context_preview": "...",
    "context_token_count": 0
  }
}
```

`retrieval.candidates` 用于回答“最初找到了什么”。

`authority_ranking` 用于回答“哪些候选更可信，为什么能排在前面”。

`context_building.selected_chunks` 用于回答“真正进入 LLM 的资料是什么”。

## 与评估的关系

Ragas 评估需要从 Trace 中提取：

- `question`
- `generation.answer`
- `context_building.selected_chunks[].content`
- golden case `reference`

Ragas 的标准上下文来源是 `Trace.context_building.selected_chunks[].content`。`Trace.retrieval.candidates[].content` 只用于 Trace 展示和已安装 Ragas 版本支持的检索相关指标；具体默认 metric 映射见 [评估与 Pareto](07_evaluation_and_pareto.md)。

检索优化主要通过不同 run preset 对比：

- `retriever_type`
- `top_k`
- `keyword_weight`
- `vector_weight`
- `retrieval_weight`
- `authority_weight`
- `embedding_model`
- `chunk_strategy`

`embedding_model` 来自 `RunPreset`，同时参与派生索引兼容性判断。如果当前索引的 embedding model 与 run preset 不一致，应按 [存储与持久化](10_storage_persistence.md) 的规则自动重建索引，重建失败时不得继续使用旧索引。

Evaluate / Optimization 根据各 run 的 Ragas 指标和 token usage 展示成本-性能对比。

## 明确不做

v1 不做：

- 复杂 cross-encoder reranker。
- 多轮 query rewrite。
- 用户可编辑检索参数 UI。
- 基于真实账号的 ACL。
- 文档上传后的增量索引。

这些能力可在 v2 或技术选型后续阶段扩展。

## 开放问题

- 检索设计暂无开放问题。具体关键词检索、向量库和 embedding model 见 [技术选型](13_technical_stack.md)。

## 变更记录

- 2026-05-22: 明确替代关系使用 `supersedes` / `superseded_by` 双向显式声明，禁止根据标题、版本或日期自动推断。
- 2026-05-22: 明确 v1 只允许 original query，并将 `embedding_model` 纳入检索配置和索引兼容性判断。
- 2026-05-22: 调整权威排序评分尺度，删除 `clamp` 和额外替代惩罚，将替代关系纳入 `version_status_score`。
- 2026-05-22: 重写 `authority_score` 计算，补充小项打分、归一化和排序示例。
- 2026-05-22: 增加规则化权威评分公式与默认权重。
- 2026-05-22: 将 Chroma metadata 角色展开字段与角色注册表对齐，使用 `access_hr`、`access_it_admin`、`access_developer` 和 `access_agent_runtime`。
- 2026-05-22: 将角色权限过滤强制下沉到 Chroma 和 BM25 检索前，避免不可访问 chunk 占用候选位，并将 `filtered_out_count` 改为可空语义。
- 2026-05-22: 初始化并确认检索设计。
