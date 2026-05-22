# API 设计

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 v1 FastAPI 接口边界。

## 当前决策

## Ask

```http
POST /api/ask
```

请求：

```json
{
  "question": "...",
  "user_role": "employee"
}
```

响应：

```json
{
  "trace_id": "trace_001",
  "status": "running"
}
```

`POST /api/ask` 在请求校验、配置加载和初始 Trace 持久化成功后立即返回。后端异步执行 Ask 链路，前端通过 `GET /api/traces/{trace_id}` 轮询直到 Trace 进入 `completed` 或 `failed`。

如果请求校验、配置加载或初始 Trace 创建失败，返回统一 API 错误响应。已经创建 `trace_id` 后发生的链路失败应写入失败 Trace，由 `GET /api/traces/{trace_id}` 返回 `status = failed`，不得伪装成 `no_evidence`。

## Trace

```http
GET /api/traces/{trace_id}
```

返回 Trace v1 当前状态。

`status = running` 时，响应包含已完成阶段的 Trace 片段和 `stage_statuses`。

`status = completed` 时，响应包含完整 Trace，并包含 `answer_output`，其内容等价于 `AnswerOutput`。

`status = failed` 时，响应包含失败 Trace、`failed_stage` 和脱敏 `error`。

Trace 响应可以包含可选 `external_observability` 字段，用于暴露后端导出的 Phoenix trace 引用。该字段只作为开发者调试线索，不是前端 Evaluation 主流程的依赖。

## 评估运行

```http
POST /api/evaluation-runs
```

请求：

```json
{
  "dataset_id": "novatech_v1",
  "config_preset_id": "hybrid_top5_balanced",
  "ragas_metrics": [
    "faithfulness",
    "answer_relevancy",
    "context_precision",
    "context_recall"
  ]
}
```

响应：

```json
{
  "run_id": "run_001",
  "status": "running"
}
```

查询接口：

```http
GET /api/evaluation-runs
GET /api/evaluation-runs/{run_id}
GET /api/evaluation-runs/{run_id}/cases
GET /api/evaluation-runs/{run_id}/cases/{case_id}
```

这些接口支撑 Runs Table、Run Detail 和 Case Detail。

## 评估运行生命周期

v1 使用进程内后台评估运行器。

`POST /api/evaluation-runs` 必须：

- 在创建 run 前校验 `dataset_id`、`config_preset_id`、请求的 `ragas_metrics`、Prompt 注册表和源数据。
- 持久化一个 `status = running` 的 `EvaluationRun`，并保存当次实际使用的 `RunPreset` 配置快照。
- 在 run 记录创建成功后立即返回 `{ "run_id": "...", "status": "running" }`。
- 由后端进程内后台执行每条 case。

前端通过以下接口轮询：

- `GET /api/evaluation-runs/{run_id}` 查询聚合状态和指标。
- `GET /api/evaluation-runs/{run_id}/cases` 查询 case 进度。
- `GET /api/evaluation-runs/{run_id}/cases/{case_id}` 查询单条 case 结果。

`GET /api/evaluation-runs/{run_id}` 返回的 `EvaluationRun.metrics` 必须包含 `total_cases`、`completed_cases`、`failed_cases`、`fallback_used_cases` 和 `error_type_counts`，用于 Runs Table 和 Run Detail 展示进度与失败摘要。

v1 不要求分布式任务队列。如果后端进程停止，v1 不自动恢复、不自动补跑，也不覆盖历史 case 结果。服务启动时，后端应扫描上次进程遗留的 `status = running` 的 EvaluationRun，将其标记为 `failed`，并记录 `error.type = "unknown_error"`、`error.message = "Evaluation runner stopped before completion"`。查询接口不应通过读取请求隐式修改 run 状态。

## 数据集

```http
GET /api/datasets
GET /api/datasets/{dataset_id}
```

v1 中数据集只读。

## 配置

```http
GET /api/configs/run-presets
GET /api/configs/ragas
```

v1 中配置文件只读。

v1 不提供 Phoenix UI 嵌入配置 API。Phoenix / OpenInference 观测集成属于后端运行配置，不作为前端产品配置暴露。

## API 错误响应

API 错误响应使用统一结构：

```json
{
  "error": {
    "type": "dependency_error",
    "message": "LLM service is temporarily unavailable.",
    "retryable": true,
    "trace_id": "trace_001"
  }
}
```

规则：

- `type` 使用 [错误处理](12_error_handling.md) 中定义的错误类型。
- `message` 是可展示摘要，不包含密钥、token、完整请求体或敏感响应。
- `retryable` 表示前端或调用方是否可以稍后重试。
- `trace_id` 可为空。只有已经成功持久化失败 Trace 时才返回。
- `no_evidence` 和 `partial_evidence` 是正常 `AnswerOutput.response_type`，不是 API error。
- 对异步 Ask，`POST /api/ask` 之后的链路失败优先通过 `GET /api/traces/{trace_id}` 返回失败 Trace；只有无法创建或读取 Trace 时才返回直接 API error。

## 优化分析

v1 不需要单独持久化 Pareto API。前端可以通过 `GET /api/evaluation-runs` 获取原始数据后现场计算 display score 和 Pareto frontier。

## 明确排除的 API

v1 不包含：

- 文档上传 API
- 用户或账号管理 API
- 权限管理 API
- Checklist 编辑 API
- Prompt 编辑 API
- 真实业务工具执行 API
- Phoenix UI 嵌入、代理或会话管理 API

但 v1 仍会在 Ask/Evaluate 内部基于 `user_role` 和文档 `access_roles` 做角色感知过滤。

## 变更记录

- 2026-05-22: 明确 Phoenix / OpenInference 只作为可选后端观测集成，不提供 Phoenix UI 嵌入 API。
- 2026-05-22: 明确 EvaluationRun 使用进程内后台评估运行器和轮询生命周期。
- 2026-05-22: 增加统一 API 错误响应格式，明确系统错误不得伪装成 `no_evidence`。
- 2026-05-21: 初始化并确认 API 边界。
