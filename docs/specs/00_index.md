# KnowFlow 设计文档索引

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

本文档用于维护 KnowFlow v1 的设计文档目录、当前状态，以及已过期文档的追溯记录。

## 当前 Spec

| 文档 | 状态 | 说明 |
|---|---|---|
| [01 产品定位](01_product_positioning.md) | Accepted | KnowFlow 的产品定位和核心价值。 |
| [02 v1 范围](02_v1_scope.md) | Accepted | v1 的交付边界和核心流程。 |
| [03 模块边界](03_module_boundaries.md) | Accepted | 后端核心模块职责。 |
| [04 数据结构](04_data_structures.md) | Accepted | 核心 schema 和持久化对象。 |
| [05 API 设计](05_api_design.md) | Accepted | FastAPI 接口边界。 |
| [06 前端页面](06_frontend_pages.md) | Accepted | Vue 前端信息架构。 |
| [07 评估与 Pareto](07_evaluation_and_pareto.md) | Accepted | Ragas-first 评估和优化视图。 |
| [08 配置管理](08_configuration_management.md) | Accepted | 配置文件组织和运行配置。 |
| [09 明确不做事项](09_out_of_scope.md) | Accepted | v1 明确排除的范围。 |
| [10 存储与持久化](10_storage_persistence.md) | Accepted | v1 数据、索引、Trace 和评估结果的持久化边界。 |
| [11 检索设计](11_retrieval_design.md) | Accepted | Hybrid retrieval、权限过滤、权威排序和上下文选择规则。 |
| [12 错误处理](12_error_handling.md) | Accepted | 错误分类、重试、兜底、熔断和失败记录规则。 |
| [13 技术选型](13_technical_stack.md) | Accepted | v1 技术栈选择、使用边界和不采用方案。 |

## 架构决策

| ADR | 状态 | 说明 |
|---|---|---|
| [ADR-0001 FastAPI 与 Vue](../decisions/ADR-0001-fastapi-vue.md) | Accepted | 后端与前端基线技术选择。 |
| [ADR-0002 Ragas-first 评估](../decisions/ADR-0002-ragas-first-evaluation.md) | Accepted | v1 评估方案。 |

## 已归档 Spec

暂无已归档 spec。

## 已归档 ADR

暂无已归档 ADR。

## 文档生命周期

文档状态：

- `Draft`：草稿，仍在讨论，不能作为最终实现依据。
- `Accepted`：已确认，可作为当前实现依据。
- `Revising`：正在修改中，修改完成前不要直接按当前版本实现。
- `Superseded`：已被其他文档替代，并移入 `docs/archive/`。

当文档被替代时：

- 将 `Status` 标记为 `Superseded`。
- 增加 `Superseded By`。
- 增加 `Superseded At`。
- 增加 `Supersession Note`。
- spec 移动到 `docs/archive/specs/`。
- ADR 移动到 `docs/archive/decisions/`。
- 在本文档中记录归档信息。

## 变更记录

- 2026-05-22: 增加技术选型 spec。
- 2026-05-22: 增加错误处理 spec。
- 2026-05-22: 增加检索设计 spec。
- 2026-05-22: 增加存储与持久化 spec。
- 2026-05-21: 初始化设计文档索引。
