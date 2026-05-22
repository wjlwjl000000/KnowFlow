# 评估与 Pareto

Status: Accepted
Last Updated: 2026-05-21
Owner: KnowFlow

## 目的

定义 v1 评估与优化设计。

## 当前决策

v1 使用 Ragas-first 评估方案。自定义 Agent-as-a-Judge 与工具调用式评估后置。

Ragas 评估 KnowFlow Ask 链路产生的输出。Trace 仍然是 KnowFlow 自己的过程透明化产物，不被 Ragas 替代。

## Ragas 映射

```text
question -> Golden case question
answer -> AnswerOutput.answer
contexts -> Trace.context_building.selected_chunks[].content
reference -> Golden case reference
retrieved_contexts -> Trace.retrieval.candidates[].content，仅用于检索相关指标
```

默认 Ragas metrics：

- `faithfulness`
- `answer_relevancy`
- `context_precision`
- `context_recall`

默认 metric 字段映射：

| Ragas metric | `question` | `answer` | `contexts` | `reference` | `retrieved_contexts` |
|---|---|---|---|---|---|
| `faithfulness` | Golden case 的 `question` | `AnswerOutput.answer` | 选中 chunk 完整内容 | 不需要 | 不使用 |
| `answer_relevancy` | Golden case 的 `question` | `AnswerOutput.answer` | 不需要 | 不需要 | 不使用 |
| `context_precision` | Golden case 的 `question` | `AnswerOutput.answer` | 选中 chunk 完整内容 | Golden case 的 `reference` | 已安装 Ragas 版本支持时使用候选完整内容 |
| `context_recall` | Golden case 的 `question` | `AnswerOutput.answer` | 选中 chunk 完整内容 | Golden case 的 `reference` | 不使用 |

如果已安装 Ragas 版本使用不同参数名，适配层必须保持上表的语义映射。`Trace.context_building.selected_chunks[].content` 是标准上下文来源，`Trace.retrieval.candidates[].content` 只用于候选召回可视化或检索相关指标。

## Token 用量

v1 用 token usage 表示成本，不直接使用金额。

单 case token usage：

```json
{
  "retrieval_tokens": 0,
  "embedding_tokens": 18,
  "answer_prompt_tokens": 1150,
  "answer_completion_tokens": 240,
  "evaluation_prompt_tokens": 1500,
  "evaluation_completion_tokens": 170,
  "total_tokens": 3078
}
```

Run 级别记录平均 token usage。

## 优化分析 Tab

Optimization 是 Evaluate 下的一个 Tab。

它包含：

- 指标对比一览表
- 成本-性能 Pareto 曲线
- 权重控制

数据层只保存 Ragas 原始指标，不保存：

- Ragas 加权分
- Performance Score
- Pareto eligibility
- Pareto optimal status

前端实时计算 display score：

```text
display_score = sum(metric_score * metric_weight) / sum(metric_weight)
```

Pareto 曲线：

```text
x = avg_token_usage.total_tokens
y = display_score
```

悬浮展示：

- Ragas 原始指标
- 当前指标权重
- Token breakdown
- 配置摘要

## 后续方向

后续版本可以增加带工具调用能力的自定义 Agent-as-a-Judge，用于企业场景的评估与失败归因。

## 开放问题

- Ragas 已作为 v1 评估框架确认，见 [技术选型](13_technical_stack.md)。具体 Ragas 版本和指标可用性将在实现 spike 中锁定。

## 变更记录

- 2026-05-22: 明确默认 Ragas metric 字段映射，消除 `retrieved_contexts` 来源歧义。
- 2026-05-22: 根据技术选型确认 Ragas 作为 v1 评估框架，并将具体版本锁定推迟到实现 spike。
- 2026-05-21: 初始化并确认 Ragas-first 评估与 Pareto 设计。
