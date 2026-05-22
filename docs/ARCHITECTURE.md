# KnowFlow Architecture

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

本文档是 KnowFlow v1 的工程架构总览。它用于快速说明系统分层、模块协作、数据流、API 边界和配置方式。

详细 schema、接口和页面细节以 `docs/specs/` 中的分板块 spec 为准。

## 技术基线

已确认：

- 后端：FastAPI
- 前端：Vue

暂未确认：

- 向量库
- 全文检索实现
- 存储后端
- 图表库
- 实验追踪/观测工具
- 部署方案

相关 ADR：

- [ADR-0001: 使用 FastAPI 与 Vue](decisions/ADR-0001-fastapi-vue.md)
- [ADR-0002: v1 使用 Ragas-first 评估](decisions/ADR-0002-ragas-first-evaluation.md)

## 系统模块

v1 后端模块链路：

```text
Document Loader
-> Chunker / Indexer
-> Retriever
-> Authority Ranker
-> Context Builder
-> Answer & Citation Generator
-> Trace Store
-> Ragas Evaluator
```

模块详细职责见：[模块边界](specs/03_module_boundaries.md)。

## 核心数据流

Ask 数据流：

```text
POST /api/ask
-> 读取 question 和 user_role
-> 检索候选 chunks
-> 应用角色权限、版本和权威排序
-> 构建 prompt context
-> 调用 LLM structured output
-> 生成 AnswerOutput
-> 保存 Trace
-> 返回 AnswerOutput + trace_id
```

Evaluate 数据流：

```text
POST /api/evaluation-runs
-> 读取 dataset 和 config_preset
-> 对每条 golden case 执行 Ask 链路
-> 保存每条 Trace
-> 使用 Ragas 评估 answer/context/reference
-> 保存 EvaluationCaseResult
-> 汇总 EvaluationRun metrics
```

## 数据关系

核心关系：

```text
1 个 EvaluationRun
  -> N 个 EvaluationCaseResult
      -> 每个 EvaluationCaseResult 对应 1 个 Trace
```

职责边界：

- Trace：只保存执行过程。
- EvaluationCaseResult：只保存单条样本评估结果。
- EvaluationRun：只保存批量评估汇总和运行配置。

详细数据结构见：[数据结构](specs/04_data_structures.md)。

## API 边界

v1 API 包括：

- Ask API
- Trace API
- EvaluationRun API
- Dataset API
- Config API

v1 不包含账号、权限管理、文档上传、真实业务工具执行等 API。

详细接口见：[API 设计](specs/05_api_design.md)。

## Prompt 与输出

Answer Agent 使用 Pydantic structured output 约束输出，不依赖自由 JSON 生成。

Prompt 使用固定顺序字符串拼接：

```text
# Role
# Workflow
# Rules
# Authority
<context>...</context>
```

静态规则使用 Markdown。动态上下文使用 XML 风格标签。Trace 不进入 Prompt。

详细设计见：

- [数据结构](specs/04_data_structures.md)
- [配置管理](specs/08_configuration_management.md)

## 评估与优化

v1 使用 Ragas-first 评估，不实现自定义 Agent-as-a-Judge。

数据层只保存 Ragas 原始指标和 token usage。前端根据当前权重计算 display score 和 Pareto frontier。

详细设计见：[评估与 Pareto](specs/07_evaluation_and_pareto.md)。

## 配置管理

v1 使用文件配置：

```text
configs/
  run_presets.yaml
  ragas.yaml
  prompts/
    prompts.yaml
    answer_v1.md
```

配置文件只读，不提供在线编辑 UI。

详细设计见：[配置管理](specs/08_configuration_management.md)。

## 设计来源

当前架构文档是总览。具体实现依据以下文档：

- [Spec 索引](specs/00_index.md)
- [模块边界](specs/03_module_boundaries.md)
- [数据结构](specs/04_data_structures.md)
- [API 设计](specs/05_api_design.md)
- [评估与 Pareto](specs/07_evaluation_and_pareto.md)
- [配置管理](specs/08_configuration_management.md)
- [存储与持久化](specs/10_storage_persistence.md)
- [检索设计](specs/11_retrieval_design.md)

## 变更记录

- 2026-05-22: 增加检索设计入口。
- 2026-05-22: 增加存储与持久化设计入口。
- 2026-05-21: 初始化架构总览。
