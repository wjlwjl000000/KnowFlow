# KnowFlow

KnowFlow 是一个面向企业内部知识密集型团队的 RAG 与上下文工程系统。它用于验证企业知识如何被可靠检索、组织、引用、追踪和评估，而不是构建通用聊天机器人。

## 当前状态

项目当前处于 v1 设计阶段，核心设计文档已经建立，实现尚未开始。

已确认的 v1 主线：

```text
用户输入 -> 检索 -> 权威排序 -> 上下文构建 -> 带引用回答 -> Trace 透明化 -> Ragas 评估 -> 优化分析
```

已确认技术边界：

- 后端：FastAPI
- 前端：Vue
- 评估：Ragas-first
- 成本度量：token usage
- 优化视图：Evaluate 下的成本-性能 Pareto 曲线

其他技术栈，如向量库、全文检索、存储后端、图表库、实验追踪和部署方案，后续统一选型。

## 文档入口

- [PRD](docs/PRD.md)：产品目标、用户、范围和成功标准。
- [ARCHITECTURE](docs/ARCHITECTURE.md)：工程架构、模块链路、数据流和 API 总览。
- [Spec 索引](docs/specs/00_index.md)：分板块详细设计文档目录。
- [ADR 目录](docs/decisions/)：关键架构决策记录。

主要 spec：

- [产品定位](docs/specs/01_product_positioning.md)
- [v1 范围](docs/specs/02_v1_scope.md)
- [模块边界](docs/specs/03_module_boundaries.md)
- [数据结构](docs/specs/04_data_structures.md)
- [API 设计](docs/specs/05_api_design.md)
- [前端页面](docs/specs/06_frontend_pages.md)
- [评估与 Pareto](docs/specs/07_evaluation_and_pareto.md)
- [配置管理](docs/specs/08_configuration_management.md)
- [明确不做事项](docs/specs/09_out_of_scope.md)

## 数据集

v1 使用 `novatech_enterprise_docs/` 中的 NovaTech 仿真企业文档集。

目录包含：

- `documents/`：8 份企业制度、流程、FAQ、API/工具文档。
- `metadata/documents.json`：文档元数据，包括 `doc_id`、版本、生效日期、权威级别、角色权限和替代关系。
- `golden_dataset_draft.json`：黄金评估数据集草稿。

## 目录结构

```text
KnowFlow/
  README.md
  AGENTS.md
  docs/
    PRD.md
    ARCHITECTURE.md
    specs/
    decisions/
    archive/
  novatech_enterprise_docs/
    documents/
    metadata/
    golden_dataset_draft.json
```

后续实现阶段预计增加：

```text
configs/
backend/
frontend/
data/
```

## 开发说明

实现尚未开始。开发前请先阅读：

1. [PRD](docs/PRD.md)
2. [ARCHITECTURE](docs/ARCHITECTURE.md)
3. [Spec 索引](docs/specs/00_index.md)

项目命令、安装方式、运行方式和测试命令将在实现阶段补充。
