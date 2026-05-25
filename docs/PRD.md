# KnowFlow v1 PRD

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 目的

本文定义 KnowFlow v1 的产品定位、用户目标、交付范围和验收标准。系统级设计以 [ARCHITECTURE.md](ARCHITECTURE.md) 为准，模块级约束以 [specs](specs/00_index.md) 为准。

旧版设计已备份到 `docs_legacy_2026-05-23/`。当前 `docs/` 只描述新的 v1 设计基线。

## 产品定位

KnowFlow v1 是一个面向企业知识库场景的白盒 RAG 问答、追踪与评估 MVP。

它的目标不是做一个普通聊天机器人，也不是做完整文档管理平台，而是验证一套企业 RAG 闭环：

```text
文档资产 -> 索引构建 -> 问答检索 -> 上下文选择 -> LLM 判断与生成
-> 后端生成引用 -> Phoenix Trace -> Phoenix Dataset / Experiment / Ragas Evaluation
```

## 目标用户

- 企业员工：在 Ask 页面输入问题，获得答案、引用、总 token、latency，并可跳转 Phoenix 查看 Trace。
- 知识库维护人员：维护文档、文档元数据、索引和 Ragas 黄金测试集。
- RAG 开发与评估人员：通过 Phoenix 查看 Trace、Dataset、Experiment 和 Ragas 指标。

## 核心价值

- RAG 全过程白盒化。
- Retriever 策略可配置切换。
- 问答答案必须带可校验 citation。
- Token 与 latency 可观测。
- Ragas 测试集和 Phoenix Experiment 可支撑策略评估。
- 普通 Ask 和 Evaluation task 复用同一套 Runtime RAG 行为。

## v1 范围

v1 包含：

- 单一知识库目录 `knowledge_base/`。
- `documents.json` 文档注册表。
- Markdown 文档读取。
- 基于 LlamaIndex NodeParser 的 chunk 构建。
- Chroma 向量索引。
- BM25 稀疏索引。
- `vector`、`bm25`、`hybrid_rrf`、`hybrid_weighted` 检索策略。
- 按候选排序取前 N 个进入上下文。
- Pydantic structured output 约束 LLM 输出。
- Pydantic data contracts 校验系统自有、持久化或跨模块传递的数据。
- `grounded_answer`、`partial_evidence`、`no_evidence` 三种响应类型。
- 后端生成 citations。
- Ask API + SSE。
- Ask 页面 MVP。
- Phoenix Trace / Dataset / Experiment / Evaluator result。
- Ragas 自动生成 CSV 黄金测试集。
- Ragas 四个指标：`faithfulness`、`answer_relevancy`、`context_precision`、`context_recall`。

## v1 不做

v1 明确不做：

- 完整文档管理平台。
- 文档在线编辑和上传 UI。
- 多知识库、多租户、workspace。
- 复杂权限体系和 `access_roles`。
- 多 Agent 系统。
- LangChain Agent / Chain 接管主流程。
- LlamaIndex QueryEngine 生成最终答案。
- 自建 Trace viewer。
- 自建 Evaluation 页面。
- 自建 Experiment dashboard。
- 本地 Trace schema。
- 本地 Evaluation result schema。
- T2E / E2T / ChainMap / ExperimentMap。
- W&B Weave。
- Custom evaluators。
- citation expected doc / chunk 人工指标。
- Ask 历史页面。
- 自动文件监听和隐式重建索引。
- 自动生成或隐式修改测试集。
- 自进化 RAG Pipeline。

## 成功标准

v1 完成时必须满足：

1. 维护人员能初始化知识库索引。
2. 维护人员能新增、更新文档，并通过 `doc_id` 替换对应 chunks。
3. 用户能在 Ask 页面提问并获得 `answer`、`citations`、`total_tokens`、`latency`。
4. Ask 过程能在 Phoenix 中看到 trace/span。
5. `selected_context` 为空时后端直接返回 `no_evidence`，不调用 LLM。
6. `grounded_answer` 的 citations 由后端根据 `used_context_indices` 生成。
7. `partial_evidence` 由后端固定前缀加配置数量内的前 N 个 `selected_context` 生成，citations 与展示内容一致。
8. Ragas 测试集能显式生成 CSV。
9. CSV 能导入 Phoenix dataset，并按 `user_input` 去重。
10. Phoenix `run_experiment` 能运行 RAG task。
11. Phoenix experiment 中能看到四个 Ragas 指标分数。
12. KnowFlow 不自建 Evaluation 页面、Trace viewer，也不保存 Phoenix trace/evaluation result。
13. 配置、文档 metadata、Runtime/Ask/Evaluation 边界数据均通过 Pydantic data contracts 校验。

## 文档入口

- [Architecture](ARCHITECTURE.md)
- [Spec Index](specs/00_index.md)
- [Design Draft](design_drafts/2026-05-23-knowflow-v1-redesign-decisions.md)
