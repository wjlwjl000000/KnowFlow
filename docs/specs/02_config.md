# 02 Config

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 职责

Config 模块负责读取和校验运行配置，输出 `RuntimeConfig`。

它不执行索引、检索、LLM 调用、Phoenix 调用或评估逻辑。

## 文件结构

```text
configs/
  config.yaml
  prompts/
    prompts.yaml
    answer_v1.md
```

## RuntimeConfig

`configs/config.yaml` 是 v1 唯一运行配置，供 Ask、index build/update、Phoenix task 和 Ragas evaluator 共用。

示例：

```yaml
knowledge_base:
  root: knowledge_base
  registry: documents.json
  documents_dir: documents
  dataset: ragas_dataset.csv

parser:
  type: sentence_splitter
  chunk_size: 512
  overlap: 80

embedding:
  provider: openai
  model: text-embedding-3-small

retriever:
  strategy: hybrid_rrf
  top_k: 16
  hybrid:
    dense_weight: 0.5
    sparse_weight: 0.5

context:
  top_n: 8

response:
  partial_evidence_top_n: 3

llm:
  provider: openai
  model: gpt-4.1-mini
  prompt_id: answer_v1
  context_window: 128000

phoenix:
  endpoint: http://localhost:6006
  project_name: knowflow-v1

ragas:
  metrics:
    - faithfulness
    - answer_relevancy
    - context_precision
    - context_recall
```

## 关键规则

- `retriever.top_k` 表示召回候选数。
- `retriever.hybrid.dense_weight` 与 `retriever.hybrid.sparse_weight` 仅在 `strategy = hybrid_weighted` 时读取并校验，用于 LlamaIndex `relative_score` fusion；两个值都必须满足 `0 <= weight <= 1`，且总和必须等于 `1.0`（允许浮点表示产生的极小误差）。
- `hybrid_rrf` 可携带 `retriever.hybrid` 字段，但运行时不读取权重。
- `context.top_n` 表示进入上下文的前 N 个候选。
- `response.partial_evidence_top_n` 表示 `partial_evidence` 最终答案和 citations 展示的前 N 个 `selected_context`；必须满足 `1 <= partial_evidence_top_n <= context.top_n`。
- 当实际 `selected_context` 数少于 `response.partial_evidence_top_n` 时，展示数量取 `min(response.partial_evidence_top_n, len(selected_context))`。
- 不引入 `ExperimentConfig`。
- 不引入 `PipelineConfig`。
- 不引入 `experiments.yaml` 或 `pipelines.yaml`。
- 配置文件不得包含 API key、token 或 secret。
