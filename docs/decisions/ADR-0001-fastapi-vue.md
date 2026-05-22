# ADR-0001: 使用 FastAPI 与 Vue

Status: Accepted
Date: 2026-05-21
Owner: KnowFlow

## 背景

KnowFlow v1 需要后端 API 和产品前端。后端需要支持 Ask、Trace、EvaluationRun、数据集/配置读取、Ragas 评估和后续服务扩展。前端需要支持 Ask、Evaluate、Trace 检查、评估运行对比和优化视图。

## 决策

后端使用 FastAPI，前端使用 Vue。

## 理由

FastAPI 能为 RAG、评估、Trace 持久化和后续服务集成提供清晰的 API 边界。

Vue 被确认为产品 UI 的前端技术栈。它可以支撑 Ask 和 Evaluate 流程、Trace 面板、表格、图表和优化交互。

MLflow、W&B Weave、Streamlit、Grafana、向量数据库、图表库等工具暂不选型。它们将在后续统一技术栈选型时评估。

## 影响

- 后端和前端通过 API 合同解耦。
- Vue 前端基于原始评估数据计算 display score 和 Pareto frontier。
- FastAPI 负责 RAG 执行、Trace 创建和 EvaluationRun 执行。

## 变更记录

- 2026-05-21: 初始化 ADR。
