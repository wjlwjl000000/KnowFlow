# 错误处理

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 KnowFlow v1 的错误分类、重试、兜底、熔断和失败记录规则。

v1 的错误处理目标是可诊断和可信失败，不是构建复杂恢复系统。

## 当前决策

错误处理必须遵守以下原则：

- 不能把系统错误伪装成 `no_evidence` 或 `partial_evidence`。
- 不能为了兜底而绕过权限过滤、schema 校验或配置校验。
- 能重试的只重试瞬时外部依赖错误。
- generation 阶段可在受控条件下切换到备用 LLM。
- 失败应记录发生阶段和错误摘要，便于人工排查。
- v1 不提供 Trace replay、自动恢复失败 run、自动补跑失败 case 或历史结果覆盖。
- Phoenix / OpenInference 外部观测导出失败不得影响 Ask、Evaluate 或本地 Trace 持久化结果。

## 错误分类

v1 使用以下错误类型：

| 类型 | 含义 | 示例 |
|---|---|---|
| `config_error` | 配置非法或缺失。 | 权重和不为 1、`prompt_id` 不存在、prompt 文件缺失。 |
| `data_error` | 源数据或 golden dataset 非法。 | metadata 缺字段、文档文件缺失、golden case 引用不存在。 |
| `validation_error` | Pydantic 或 structured output 校验失败。 | LLM 输出不符合 `LLMAnswerOutput`。 |
| `dependency_error` | 外部依赖调用失败。 | LLM API timeout、embedding API 429、存储短暂不可用。 |
| `retrieval_error` | 检索或索引运行失败。 | 关键词索引不可用、向量检索异常。 |
| `persistence_error` | 持久化失败。 | Trace 或 EvaluationCaseResult 写入失败。 |
| `permission_error` | 权限过滤或访问规则无法执行。 | 无法构造检索前置角色过滤条件、access role 过滤器异常。 |
| `observability_error` | 外部观测导出失败。 | Phoenix endpoint 不可用、OpenInference span 导出失败。 |
| `unknown_error` | 未分类异常。 | 未预期运行时错误。 |

`no_evidence` 和 `partial_evidence` 不是错误。它们表示系统正常运行，但知识库没有匹配资料或证据不足。

## 重试规则

允许重试的错误：

- LLM API timeout、429、5xx。
- embedding API timeout、429、5xx。
- 临时存储连接失败或短暂文件锁。

禁止重试的错误：

- Pydantic model 校验失败。
- `prompt_id` 不存在。
- prompt 模板文件缺失。
- 权重配置不合法。
- `supersedes` / `superseded_by` 双向关系不一致。
- 文档 metadata 缺少必填字段。
- structured output 修复后仍不符合 schema。

外部观测导出失败可以按观测 SDK 的轻量策略重试，但不得阻塞主链路，也不得升级为 Ask 或 Evaluation case 失败。

v1 默认重试策略：

```text
max_attempts = 2
backoff = 0.5s, 1.5s
```

每次重试必须记录：

- 第几次 attempt。
- 错误类型。
- 错误摘要。
- 是否最终成功。

## 兜底规则

允许的兜底：

- LLM structured output 第一次不合 schema 时，可以追加一次修复调用，要求模型严格按 schema 输出。
- 主 LLM 在 generation 阶段因 timeout、429、5xx 或 structured output failure 失败时，可以切换到 `fallback_llm_model` 重试一次。
- Trace UI 中某个阶段未完成时，应显示“该阶段未完成”和错误摘要，而不是让整页崩溃。
- Evaluation 中单个 case 失败时，run 可以继续执行后续 case，并将 run 标记为 `partial_failed`。
- Ask 链路失败时，如果已经产生部分 Trace 且 Trace Store 可用，可以保存失败 Trace。
- Phoenix / OpenInference 导出失败时，可以跳过外部导出并保留本地 Trace。

禁止的兜底：

- 检索失败后使用空 context 让 LLM 自由回答。
- 权限过滤失败后跳过过滤继续回答。
- 检索实现不支持检索前置权限过滤时，不得作为 v1 检索实现；不得退回候选后过滤并继续回答。
- 索引损坏后退回全量文档扫描继续回答。
- structured output 校验失败后把 raw text 当作 `AnswerOutput` 返回。
- 配置非法时使用默认配置静默继续。
- Phoenix / OpenInference 导出失败后改写本地 Trace、EvaluationCaseResult 或 EvaluationRun 状态。

## 模型 fallback

模型 fallback 是 generation 阶段的受控降级 / 切换机制，用于在主 LLM 瞬时不可用或无法产生合法 structured output 时保持数据流完整。

触发条件：

- timeout
- rate_limit
- server_error
- structured_output_failure

限制：

- 只在 generation 阶段触发。
- 只使用 run preset 中声明的 `fallback_llm_model`。
- v1 最多触发一次 fallback attempt。
- 不支持多级 fallback chain。
- 不支持通过 UI 编辑 fallback 策略。

生成调用顺序：

```text
主模型调用
-> 如果 structured output 非法：对主模型追加一次 schema repair 调用
-> 如果 timeout / rate_limit / server_error，或修复后的 structured output 仍非法：
     备用模型调用
-> 如果 fallback structured output 非法：对备用模型追加一次 schema repair 调用
-> 如果仍非法：validation_error
```

规则：

- 传输类失败先按重试规则处理，再触发模型 fallback。
- Schema repair 调用不是自由回答重试，只能把上一次输出修复为合法 `LLMAnswerOutput`。
- `fallback_policy.max_fallback_attempts = 1` 表示一次备用模型回答尝试；如果 fallback 输出结构非法，可以额外执行一次 schema repair 调用。
- 如果 fallback 仍失败，异步 Ask 将 Trace 标记为 `failed` 并在轮询响应中返回失败摘要；Evaluation 记录 failed case。

禁止将模型 fallback 用于：

- 检索结果为空。
- 检索前置权限过滤后无可用 chunk。
- 配置非法。
- `prompt_id` 不存在。
- Pydantic model 字段校验失败。
- 索引损坏。
- 用户问题超出知识库范围。

fallback 发生时必须记录：

```json
{
  "generation": {
    "llm_model": "primary_llm",
    "fallback_used": true,
    "fallback_llm_model": "stronger_backup_llm",
    "fallback_reason": "timeout"
  }
}
```

EvaluationRun 应统计发生 fallback 的 case 数量，用于解释 token usage 和成本变化。

## 熔断规则

v1 只需要轻量熔断，用于保护外部依赖和批量评估。

规则：

- 如果 LLM 或 embedding 依赖连续失败达到阈值，可以短时间暂停继续调用。
- Evaluate 批量运行中，如果连续多个 case 因同一外部依赖失败，可以停止 run 并标记为 `failed`。
- Ask 单次请求只返回明确 API error，不需要向用户展示复杂熔断状态。
- 配置、数据、权限和 schema 错误不触发熔断，因为它们不是瞬时外部依赖问题。

具体阈值可在实现计划阶段确定，v1 不要求配置化 UI。

## Trace 失败记录

失败 Trace 至少记录：

```json
{
  "trace_id": "trace_001",
  "status": "failed",
  "failed_stage": "generation",
  "error": {
    "type": "dependency_error",
    "message": "LLM request timed out",
    "retryable": true
  }
}
```

规则：

- `failed_stage` 表示失败发生的链路阶段。
- `error.message` 只记录可展示摘要，不记录密钥、token、完整请求体或敏感响应。
- 服务层在 API 请求校验和配置加载成功后、Ask 链路异步执行前创建并持久化 `trace_id`。
- 如果请求校验在 `trace_id` 创建前失败，API 返回 `trace_id = null` 的错误响应。
- 如果 Trace Store 写入失败，API 应返回 `persistence_error`；如果 failed Trace 未能持久写入，响应中的 `trace_id` 可以为 `null`。
- 如果 Phoenix / OpenInference 外部导出失败，只记录 `observability_error` 摘要或将 Trace 的 `external_observability.export_status` 标记为 `failed`。该失败不得改变本地 Trace 的 `status`。

## Evaluation 失败记录

`EvaluationCaseResult` 应支持：

```json
{
  "run_id": "run_001",
  "case_id": "travel_001",
  "trace_id": "trace_001",
  "status": "failed",
  "error": {
    "type": "validation_error",
    "message": "Structured output validation failed",
    "retryable": false
  }
}
```

如果某个 case 在 Trace 创建或持久化阶段失败，必须记录 case 级持久化错误：

```json
{
  "run_id": "run_001",
  "case_id": "travel_001",
  "trace_id": null,
  "status": "failed",
  "error": {
    "type": "persistence_error",
    "message": "Trace persistence failed",
    "retryable": true
  }
}
```

`EvaluationRun.status` 应支持：

```text
running
completed
partial_failed
failed
```

规则：

- 单个 case 失败时，可以继续执行后续 case。
- 有部分 case 失败但 run 仍完成时，run 状态为 `partial_failed`。
- 因配置、数据加载或连续外部依赖失败导致无法继续时，run 状态为 `failed`。
- 单个 case 因 Trace 创建或持久化失败时，`EvaluationCaseResult.trace_id = null`，`error.type = "persistence_error"`，不运行 Ragas。
- 如果连续多个 case 因 Trace 或 EvaluationCaseResult 持久化失败，或无法写入 EvaluationCaseResult 本身，run 状态为 `failed`。
- 失败 case 不参与 Ragas 平均分。
- 对于进程内后台运行器，进程重启或运行器崩溃可能导致 run 未完成。服务启动时应将上次进程遗留的 `running` run 标记为 `failed`，并记录 `error.type = "unknown_error"`、`error.message = "Evaluation runner stopped before completion"`；不得静默恢复，也不得覆盖历史 case 结果。查询接口不应通过读取请求隐式修改 run 状态。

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

`trace_id` 可为空。只有已经成功创建并持久化失败 Trace 时才返回。

## 明确不做

v1 不做：

- Trace replay。
- generation-only replay。
- 自动恢复失败 run。
- 自动补跑失败 case。
- 覆盖历史 Trace 或历史 EvaluationCaseResult。
- 复杂分布式熔断和集中告警系统。
- Phoenix UI 嵌入、代理或会话管理。

v1 通过 Trace、EvaluationRun.config 快照和错误摘要支持人工排查。

## 变更记录

- 2026-05-22: 明确权限过滤必须在检索前置阶段生效，不能退回候选后过滤继续回答。
- 2026-05-22: 增加外部观测导出失败规则，明确 Phoenix / OpenInference 失败不影响主链路和本地 Trace 状态。
- 2026-05-22: 明确生成调用顺序、schema repair 与 fallback attempt 的关系。
- 2026-05-22: 增加 generation 阶段模型 fallback 规则。
- 2026-05-22: 初始化错误处理设计。
