# KnowFlow

KnowFlow v1 是一个面向企业知识库场景的白盒 RAG 问答、追踪与评估 MVP。

它的目标不是做通用聊天机器人，也不是做完整文档管理平台，而是先跑通一条可追踪、可评估、可复用的企业 RAG 闭环：

```text
文档资产 -> 索引构建 -> 问答检索 -> 上下文选择 -> LLM 判断与生成
-> 后端生成引用 -> Phoenix Trace -> Phoenix Dataset / Experiment / Ragas Evaluation
```

## 当前状态

项目当前处于 v1 设计和资产整理阶段。正式实现尚未开始。

已确认的关键方向：

- 只有一套知识库：`knowledge_base/`
- Runtime RAG 是唯一问答行为入口
- Ask 和 Phoenix Experiment task 复用同一套 Runtime RAG
- Phoenix 负责 Trace、Dataset、Experiment、Evaluator result 展示
- KnowFlow 不自建 Trace viewer，不自建 Evaluation 页面
- Ragas 测试集保存为 CSV，并作为受控评估资产维护

## 文档入口

- [PRD](docs/PRD.md)：产品定位、范围和验收标准
- [ARCHITECTURE](docs/ARCHITECTURE.md)：系统架构、模块划分和依赖方向
- [Spec Index](docs/specs/00_index.md)：模块级设计文档入口
- [Implementation Plan](docs/IMPLEMENTATION_PLAN.md)：v1 实施顺序、文件边界和验证步骤

主要模块 spec：

- [Overall Spec](docs/specs/01_overall_spec.md)
- [Config](docs/specs/02_config.md)
- [Knowledge Base](docs/specs/03_knowledge_base.md)
- [Indexing](docs/specs/04_indexing.md)
- [Retrieval](docs/specs/05_retrieval.md)
- [Runtime RAG](docs/specs/06_runtime_rag.md)
- [Ask API](docs/specs/07_ask_api.md)
- [Phoenix Integration](docs/specs/08_phoenix_integration.md)
- [Evaluation](docs/specs/09_evaluation.md)
- [Frontend](docs/specs/10_frontend.md)
- [Storage and Errors](docs/specs/11_storage_and_errors.md)

## 当前目录

```text
KnowFlow/
  README.md
  AGENTS.md
  docs/
    PRD.md
    ARCHITECTURE.md
    specs/
  knowledge_base/
    documents/
    documents.json
    ragas_dataset.csv
  scripts/
    generate_ragas_dataset.py
  storage/
  tests/
```

## Knowledge Base

`knowledge_base/` 是 v1 的唯一知识库目录。

```text
knowledge_base/
  documents/          源文档
  documents.json      文档注册表
  ragas_dataset.csv   Ragas 黄金测试集
```

`documents.json` 使用“source path -> metadata”的结构，例如：

```json
{
  "documents/01_employee_handbook.md": {
    "doc_id": "0f4a9b21",
    "title": "星环科技员工手册",
    "status": "active",
    "doc_type": "policy",
    "version": "v1.0",
    "updated_at": "2026-05-24"
  }
}
```

每个文档 metadata 必须包含：

```text
doc_id
title
status
doc_type
version
updated_at
```

写入 node metadata 时，`source_path` 由 registry key 生成。

默认检索只使用 `status = active` 的文档，但 inactive 文档仍由注册表管理，用于历史版本查询和维护。

## Ragas 测试集

生成脚本：

```bash
python scripts/generate_ragas_dataset.py
```

默认输入输出：

```text
输入文档：knowledge_base/documents/
输出 CSV：knowledge_base/ragas_dataset.csv
中间产物：storage/ragas/
```

测试集是受控评估资产。Ask、索引构建和 Phoenix experiment 不应隐式修改它。

## 开发环境

项目命令需要在 Anaconda 环境 `langchain` 中运行：

```bash
conda activate langchain
```

当前已有的验证命令：

```bash
pytest tests/test_generate_ragas_dataset.py
```

## 存储边界

- `configs/`：后续实现阶段保存运行配置和 prompt，不得包含 secret。
- `knowledge_base/`：人工维护资产，进入版本控制。
- `storage/`：派生运行数据，不进入版本控制。
- `.env`：本地环境变量文件，不进入版本控制。

Phoenix 服务器负责存储 Trace、Span、Dataset、Experiment 和 Evaluator result。KnowFlow 本地不重复保存这些数据。
