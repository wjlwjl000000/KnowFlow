# 01 Overall Spec

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 定位

KnowFlow v1 是企业知识库场景的白盒 RAG 问答、追踪与评估 MVP。

v1 优先完成端到端闭环，不追求完整文档管理平台、多 Agent、复杂权限、自建 Trace viewer 或自建 Evaluation 页面。

## 核心链路

### Indexing Pipeline

```text
Loader
  -> NodeParser / Chunker
  -> Embedding
  -> VectorStore / Sparse Index
```

### Runtime Pipeline

```text
Question
  -> Retriever Strategy
  -> Candidate Nodes
  -> Top-N Context Selection
  -> Context Builder
  -> LLM
  -> Answer + Citations
  -> Phoenix Trace
```

### Evaluation Pipeline

```text
Ragas CSV
  -> Phoenix Dataset
  -> Phoenix run_experiment
  -> Runtime RAG task
  -> Ragas evaluators
  -> Phoenix Experiment result
```

## 全局约束

- 不使用 LlamaIndex QueryEngine 生成最终答案。
- 不使用 LangChain Chain / Agent 接管主流程。
- LangChain 只用于 LLM wrapper 和 structured output。
- Phoenix 是 v1 必需依赖，不是可选增强。
- Evaluation、Trace、Experiment 主页面交给 Phoenix。
- Ask 和 Evaluation task 必须复用 Runtime RAG。
- RuntimeConfig 是唯一运行配置。
- v1 只有一套知识库。
- KnowFlow 自有、持久化或跨模块传递的数据通过 Pydantic contract 校验；不镜像第三方内部实体。

## 验收标准

1. 能初始化索引。
2. 能新增、更新文档，并通过 `doc_id` 替换 chunks。
3. Ask 页面能提问并获得答案、引用、总 token、latency。
4. Ask 过程能在 Phoenix 看到 trace/span。
5. `selected_context` 为空时直接 `no_evidence`。
6. `grounded_answer` citations 由后端生成。
7. `partial_evidence` 由后端固定前缀加配置数量内的前 N 个 `selected_context` 生成，citations 与展示内容一致。
8. Ragas 测试集能显式生成 CSV。
9. CSV 能导入 Phoenix dataset，并按 `user_input` 去重。
10. Phoenix `run_experiment` 能运行 RAG task。
11. Phoenix experiment 中能看到四个 Ragas 指标分数。
12. 不自建 Evaluation 页面、Trace viewer，不保存 Phoenix trace/evaluation result。
13. 配置、文档 metadata、Retrieval/Runtime 输出、Ask API/SSE、评估 CSV 与错误 payload 在系统边界通过 Pydantic 校验。
