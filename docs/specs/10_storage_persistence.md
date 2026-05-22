# 存储与持久化

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 KnowFlow v1 中哪些数据需要持久化、哪些数据可以重建、哪些数据只作为运行时缓存，以及这些数据之间的边界。

具体数据库、向量库和关键词检索实现见 [技术选型](13_technical_stack.md)。本文档只定义数据持久化边界和 source of truth。

## 当前决策

v1 数据分为五类：

1. 静态源数据
2. 派生索引数据
3. 运行过程数据
4. 评估结果数据
5. 配置数据

## 静态源数据

静态源数据来自项目内文件：

```text
novatech_enterprise_docs/
  documents/
  metadata/documents.json
  golden_dataset_draft.json
```

职责：

- 作为 v1 文档加载、chunk 生成和评估样本的源头。
- 由人工维护，不通过 v1 UI 编辑。
- 在实现阶段可被读取、解析和转换，但不应被运行时流程直接改写。

持久化策略：

- 保持文件存储。
- 文档源文件和元数据是 source of truth。
- 后续如引入上传 UI，再重新设计知识库管理数据模型。

## 派生索引数据

派生索引数据由静态文档生成，包括：

- chunks
- 关键词/全文索引
- 向量索引
- 文档元数据缓存

职责：

- 支撑 Retriever、Authority Ranker 和 Context Builder。
- 保留 chunk 与原始文档、章节路径的可追溯关系。

持久化策略：

- 可以持久化，以避免每次启动重新构建。
- 必须可以从 `novatech_enterprise_docs/` 重建。
- 索引构建结果不作为人工维护源头。

重建触发条件：

- 文档内容变化。
- `metadata/documents.json` 变化。
- chunk 策略变化。
- embedding model 变化。
- retriever/index 配置变化。

实现要求：

- 索引构建应记录 `chunk_strategy`、`embedding_model`、构建时间和源数据版本摘要。
- 如果索引配置与当前 run preset 不匹配，v1 应自动重建派生索引；重建失败时返回或记录明确错误，不得使用不匹配索引继续运行。

## 运行过程数据

运行过程数据主要是 Trace。

Trace 来源：

- Ask 页面单次请求。
- Evaluate 中每条 golden case 执行 Ask 链路时产生的请求。

Trace 持久化内容：

- `trace_id`
- `question`
- `user_role`
- `retrieval.queries`
- `retrieval.candidates`
- `authority_ranking`
- `context_building`
- `generation`
- 可选 `external_observability` 引用

职责：

- 支撑 Ask 页面的“查看过程”。
- 支撑 Evaluate / Case Detail 的过程调试。
- 支撑后续失败分析和人工核验。

持久化策略：

- Trace 必须持久化。
- Trace 只存执行过程，不存评估分数。
- Trace 不进入 Prompt，只作为透明化与调试数据。
- Phoenix / OpenInference 导出的外部 trace 不作为 KnowFlow 持久化 source of truth。即使外部导出失败，KnowFlow Trace 仍应按本地持久化结果判定。

查询要求：

- 必须支持按 `trace_id` 查询。
- 必须支持从 `EvaluationCaseResult.trace_id` 跳转到 Trace。
- v1 不要求全文搜索历史 Trace。

## 评估结果数据

评估结果数据包括：

- EvaluationRun
- EvaluationCaseResult

EvaluationRun 职责：

- 记录一次批量评估运行的配置、聚合 Ragas 指标、平均 token usage 和状态。

EvaluationCaseResult 职责：

- 记录单条 golden case 的 Ragas 分数、token usage 和对应 `trace_id`。

持久化策略：

- EvaluationRun 必须持久化。
- EvaluationCaseResult 必须持久化。
- EvaluationCaseResult 不重复保存完整 Trace，只保存 `trace_id`。
- 正常 completed case 和已成功写入失败 Trace 的 failed case 必须保存 `trace_id`。
- 如果某个 case 因 Trace 创建或持久化失败而失败，EvaluationCaseResult 的 `trace_id` 可以为 `null`，并必须记录 `persistence_error`。
- 数据层不保存加权 Ragas 分、display score、Pareto frontier 或 Pareto optimal 状态。

EvaluationRun 持久化生命周期：

- 处理 case 前先创建 `EvaluationRun`。
- 创建时保存当次实际使用的 `RunPreset` 配置快照。
- 每条 case 完成后新增或更新对应 `EvaluationCaseResult`。
- 处理停止后将 run 标记为 `completed`、`partial_failed` 或 `failed`。
- 进程重启后不自动恢复未完成的历史 run。服务启动时应将上次进程遗留的 `running` run 标记为 `failed`，并记录 runner 中断错误；查询接口不负责隐式修改历史 run 状态。

关系：

```text
1 个 EvaluationRun
  -> N 个 EvaluationCaseResult
      -> 每个可追踪 EvaluationCaseResult 对应 1 个 Trace
      -> Trace 持久化失败的 failed case 可以没有 Trace
```

查询要求：

- 按 run 列表查询历史 EvaluationRun。
- 按 `run_id` 查询 run 详情。
- 按 `run_id` 查询 case results。
- 按 `run_id + case_id` 查询单条 case result。
- 通过 case result 的 `trace_id` 查询 Trace；当 `trace_id = null` 时，前端应展示 case 级 `persistence_error`，不提供 Trace 跳转。

## 配置数据

配置数据来自文件：

```text
configs/
  run_presets.yaml
  ragas.yaml
  observability.yaml
  prompts/
    prompts.yaml
    answer_v1.md
```

职责：

- 定义运行配置 preset。
- 定义默认 Ragas metrics。
- 定义可选后端观测导出配置。
- 定义 Prompt 模板注册表和 Answer Agent prompt 模板。

持久化策略：

- v1 中配置文件只读。
- 不提供配置编辑 UI。
- EvaluationRun 创建时应保存当次实际使用的 `config` 快照，避免后续配置文件变化导致历史 run 不可复现。

## 临时与缓存数据

以下数据不作为 v1 必须持久化对象：

- 单次请求的中间 Python 对象。
- 前端权重设置。
- 前端现场计算的 display score。
- 前端现场计算的 Pareto frontier。
- LLM SDK 的内部缓存。
- Phoenix / OpenInference SDK 的内部缓存。

前端权重设置属于视图状态。后续如需要保存用户偏好，再另行设计。

## 数据保留策略

v1 不设计复杂数据保留和清理策略。

默认策略：

- Trace、EvaluationRun、EvaluationCaseResult 保留到用户手动清理或开发者清理。
- 派生索引可以删除后重建。
- 静态源数据不由运行时清理。

## 开放问题

- v1 存储与持久化暂无开放问题。具体数据库、向量索引、关键词检索和文件存储技术见 [技术选型](13_technical_stack.md)。

## 变更记录

- 2026-05-22: 明确 Phoenix / OpenInference 外部 trace 不是持久化 source of truth，观测配置属于只读配置数据。
- 2026-05-22: 根据技术选型关闭数据库、向量索引、关键词检索和文件存储开放问题。
- 2026-05-22: 明确 EvaluationRun 持久化生命周期、进程内后台运行器和索引不匹配自动重建规则。
- 2026-05-22: 配置数据增加 Prompt 模板注册表 `configs/prompts/prompts.yaml`。
- 2026-05-22: 初始化并确认存储与持久化边界。
