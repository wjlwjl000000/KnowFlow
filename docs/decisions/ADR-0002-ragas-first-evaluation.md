# ADR-0002: v1 使用 Ragas-first 评估

Status: Accepted
Date: 2026-05-21
Owner: KnowFlow

## 背景

KnowFlow 需要通过评估驱动 RAG 和上下文工程优化。早期设计曾考虑自定义规则检查 + 带工具调用的 Agent-as-a-Judge，但这会在 v1 闭环尚未验证前引入较高复杂度。

## 决策

v1 使用 Ragas 作为评估框架。

v1 不实现自定义 Agent-as-a-Judge、工具调用式 Judge workflow 或 rule-gate 资格门禁。

## 理由

Ragas 为 RAG 应用提供现成评估框架。v1 应先证明完整闭环：

```text
用户输入 -> 检索 -> 回答 -> Trace -> Ragas 评估 -> 优化
```

自定义 Agent-as-a-Judge 保留为后续扩展，用于企业场景下更细的评估和失败归因。

## 影响

- 黄金数据集包含 `reference` 字段以适配 Ragas。
- EvaluationRun 保存 Ragas 原始聚合指标。
- EvaluationCaseResult 保存 case 级 Ragas 分数。
- 数据层不保存加权分数或 Pareto 状态。
- 前端实时计算 weighted display score 和 Pareto frontier。

## 变更记录

- 2026-05-21: 初始化 ADR。
