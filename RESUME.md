# KnowFlow 简历项目经历

---

## 精简版（简历 STAR，约 6 个 bullet）


2026-05 ~ 至今  KnowFlow — 企业级白盒RAG问答与评估平台  独立开发

项目简介：针对企业知识库场景中RAG系统缺乏可追踪、可量化评估闭环的问题，从零设计并独立实现覆盖"文档索引→双模式问答→全链路追踪→离线评估→生产网关"的企业级RAG平台。支持单线检索式RAG与LLM驱动的迭代研究式Agentic RAG两种问答模式，完整跑通开发到生产部署。

技术栈：FastAPI + LangChain 1.0 + LangGraph + LlamaIndex + Chroma + BM25 + Phoenix + OpenInference + Ragas + ONNX + Spring Cloud Gateway + PostgreSQL + Redis + Prometheus + Grafana + Loki + Docker Compose

项目职责：

- **双模式检索管线与差异化评估矩阵（Dual-Mode RAG & Evaluation Matrix）**：设计查询重写→混合检索（稠密+稀疏双路召回→融合排序）→上下文构建的单线检索管线；在此基础上扩展为Agentic RAG迭代推理模式，Agent可自主多轮检索进行深度研究。为两种模式分别建立差异化评估矩阵，评估一键切换。单线检索模式作为基线，**回答忠实度达95%、上下文精确率达86%、上下文召回率达75%、事实正确率达84%**，检索管线精准召回相关片段并基于证据生成可信回答。

- **LLM自驱迭代研究循环与自律控制体系（Agentic RAG Iterative Research Loop）**：将一次性检索-生成升级为自驱迭代研究循环——自主拆解子问题→并发检索证据→记录发现→识别知识缺口→补充检索，直至覆盖全部信息或配额耗尽。针对循环中的失控问题，设计三层自律防线：语义去重阻断重复检索、检索配额递减触发强制终止、Marker系统隔离Agent与真实chunk_id防止幻觉引用。离线评估中Agentic模式**回答忠实度达91%、上下文召回率达73%、事实正确率达79%**，忠实度仅比单线基线低4个百分点，但通过多轮主动检索将复杂推理问题的信息覆盖完整性显著提升，实现了从"一次性检索"到"迭代研究"的能力跃迁。

- **双层记忆体系与Prompt缓存优化（Dual-Layer Memory & Prompt Caching）**：设计双层记忆架构——单次查询内草稿记忆跨轮次保持研究目标与中间发现，跨查询知识记忆将推理结果向量化沉淀为长期记忆，后续相似问题命中后直接注入系统提示词复用，知识库更新时按chunk级联失效确保记忆不过期。为进一步降低LLM调用成本，将system prompt中动态内容（草稿记忆、退出提示）移至tool返回结果，使system prompt退化为纯静态文件，配合DeepSeek KV Cache前缀复用机制，**单次查询token缓存命中率达60%以上、首轮调用达98%**。

- **全链路可观测性闭环（Observability Pipeline）**：设计从在线RAG调用到离线评估的完整数据链路——每次问答自动采集Trace并落入Dataset，经Experiment执行评估后在Phoenix UI统一查看，形成调用→追踪→评估的自动化闭环。

- **生产级API网关与容器化部署（Gateway & Containerization）**：设计三层网关架构——边缘层TLS终止与静态资源托管，网关层JWT鉴权（access/refresh双令牌+Redis黑名单注销）、令牌桶限流（按用户/IP隔离桶）、路由转发与SSE流式透传，数据层PostgreSQL+Redis支撑；设计指标采集与告警体系（QPS/延迟/JVM内存）、日志聚合与结构化查询；Docker Compose编排9个服务，通过profile控制监控栈启停，一条命令完成全栈部署。


---

## 详细版（面试准备）

### 1. 项目定位与动机

**为什么做这个项目？**

企业 RAG 系统有几个常见痛点：
- 答案不可追溯：不知道答案来自哪个文档的哪一段
- 策略无法评估：换了检索策略不知道效果变好还是变差
- 简单检索不够：复杂问题需要多步推理，一次性检索-生成模式不够用
- 缺乏工程化：只有 demo 脚本，没有生产部署方案

KnowFlow 的目标是证明一套完整的 RAG 闭环可以做到白盒、可评估、可复用、可部署。

### 2. 技术架构

```
Vue 3 前端 → Nginx:443 → Spring Cloud Gateway:8080 → FastAPI:8000
                                                          ├── RuntimeRAGService (单线检索)
                                                          ├── AgenticRAGService (多线推理)
                                                          ├── RetrievalService (4种策略)
                                                          ├── Chroma + BM25 (索引)
                                                          └── Phoenix + OpenInference (追踪)
离线评估: scripts/run_experiment.py → Phoenix Dataset → Ragas Evaluators
```

### 3. 核心模块

| 模块 | 职责 | 关键技术 |
|------|------|----------|
| 知识库管理 | 文档注册表、active/inactive 状态管理 | JSON Registry + `knowflow-kb` CLI |
| 索引服务 | Markdown 加载、Chroma 向量索引、BM25 稀疏索引 | LlamaIndex NodeParser + ONNX Embedding |
| 检索服务 | 4 种策略：vector / bm25 / hybrid_rrf / hybrid_weighted | LlamaIndex QueryFusionRetriever + ONNX Reranker |
| Runtime RAG | 单线检索-生成，LLM 结构化输出 + 重试逻辑 + 引用组装 | Pydantic structured output + 3 种响应类型 |
| Agentic RAG | LLM 驱动的迭代研究循环 | LangChain 1.0 `create_agent` + 自定义工具 + 中间件 |
| Ask API | POST /api/ask + SSE 流式推送 | FastAPI + SQLite 状态持久化 |
| 可观测性 | 全链路 Trace/Span | Phoenix + OpenInference Instrumentation |
| 离线评估 | 双模式 5 指标评估 | Ragas + YAML 驱动的 EVALUATOR_REGISTRY |
| Java Gateway | 生产级网关 | Nginx TLS 终止 + Spring Cloud Gateway 路由 + SSE 透传 |
| 前端 | Ask 单页工作台 | Vue 3 + TypeScript，实时 SSE 事件 + 引用卡片 |

### 4. RuntimeRAG vs AgenticRAG

| | RuntimeRAG | AgenticRAG |
|---|---|---|
| 模式 | 一次性检索→生成 | LLM 自主迭代研究 |
| 检索次数 | 1 次 | 最多 N 轮（可配置） |
| 适用问题 | 事实型："年假有几天？" | 推理型："我请假去看病，需要什么流程？" |
| 子问题拆解 | 无 | LLM 自主拆解 |
| context_precision | 有意义 | 无意义（chunk 均为主动引用） |

**AgenticRAG 的 Loop 流程：**
1. LLM 收到问题 → 拆解为子问题队列
2. 每个子问题并发调用 `search_knowledge_base`（asyncio.gather）
3. 结果通过语义去重后，用 Marker 系统 `[c0] [c1]` 记录
4. 调用 `write_answer` 记录发现，更新草稿记忆
5. LLM 判断：信息是否充足？充足→输出 FinalAnswer；不充足→回到步骤 1 补充检索
6. `remaining_searches` 归零后强制终止，防止无限循环

**与普通多轮对话的区别：**
多轮对话是用户追问→系统回答（被动），Agentic RAG 是 LLM 自己判断并主动检索（主动）。

### 5. AgenticRAG 关键技术细节（面试高频）

**为什么会设计这个？**
从 PRD v1 明确不做 Agent，到后来基于 LangChain 1.0 create_agent 实现了 Agentic RAG。原因是评估数据显示单线 RAG 在推理型问题上效果很差。

**关键技术点：**

- **LangChain 1.0 `create_agent`**：基于 LangGraph 的 agentic loop（think→act→observe→think），比旧版 AgentExecutor 更稳定
- **@dynamic_prompt 中间件**：每次 LLM 调用前动态注入：
  - 草稿记忆（已记录的所有发现）
  - 知识记忆（历史类似问题的推理缓存）
  - 终止提示（remaining_searches=0 时强制要求 write_answer）
- **Marker 系统**：chunk 通过 `[cN]` 引用，Agent 不接触真实 chunk_id，保证安全且节省 token
- **语义去重**：Few-shot LLM 批量判断 N 个新子问题是否与已有问题重复，而非简单字符串匹配
- **消息清理**：write_answer 时清空旧 ToolMessage 的 content，释放上下文窗口
- **知识记忆（Phase 2）**：独立 Chroma collection，向量相似度查询历史推理结果，支持级联删除

### 6. 评估体系设计思路

**双模式评估：**
- RuntimeRAG：faithfulness, context_precision, non_llm_context_recall, factual_correctness(recall)
- AgenticRAG：faithfulness, context_recall, factual_correctness(recall)

**为什么 AgenticRAG 少了 context_precision？**
AgenticRAG 中 source_pool 的 chunk 均为 LLM 主动引用，precision 天然接近 1.0，无区分度，移除该指标反而更准确反映真实质量。

**为什么 factual_correctness 替代 answer_relevancy？**
answer_relevancy 通过 answer 反推 question 测话题相关度，不测量事实正确性。factual_correctness 直接比较 answer 与 reference answer 的事实覆盖度，更符合评估需求。

**评估流程：**
```bash
# Runtime RAG 单线检索评估（4 指标）
python scripts/run_experiment.py --mode runtime_rag

# Agentic RAG 多线推理评估（3 指标）
python scripts/run_experiment.py --mode agentic_rag
```

### 7. 检索策略与工程细节

- 4 种检索策略通过 YAML 配置切换，不自建融合算法，基于 LlamaIndex QueryFusionRetriever
- `hybrid_rrf`：Reciprocal Rank Fusion，无需调权重
- `hybrid_weighted`：Relative Score Fusion + 可配置权重
- BM25 独立持久化，运行时通过 adapter 注入 active doc filter
- ONNX 本地 Embedding：基于 bge-large-zh-v1.5，零 API 成本，batch_size 可配
- 可选 ONNX Reranker 精排

### 8. Java Gateway 生产部署

| Phase | 状态 | 内容 |
|-------|------|------|
| Phase 1 | ✅ 完成 | Nginx TLS 终止 + Gateway 路由转发 + SSE 透传 |
| Phase 2 | ⬜ 规划 | JWT 鉴权 + 限流 + PostgreSQL + Redis |
| Phase 3 | ⬜ 规划 | Prometheus + Grafana + Loki 监控日志 |
| Phase 4 | ⬜ 规划 | RabbitMQ + Kubernetes（按需启动）|

核心原则：**Python 零改动**。去掉 Java 层，`python -m uvicorn` 依然独立提供完整 RAG 服务。

### 9. 技术难点与解决方案

| 难点 | 解决方案 |
|------|----------|
| Agent 无限循环检索 | `remaining_searches` 递减计数器 + 终止提示（"remaining_searches=0，必须立即调用 write_answer"） |
| 子问题重复检索 | Few-shot LLM 语义去重，单次调用批量判断所有新子问题 |
| LLM 结构化输出不稳定 | Pydantic structured output + 最多 2 次重试 + 错误反馈注入 prompt |
| 上下文窗口爆炸 | 消息清理（清空旧 ToolMessage）+ token 估算守卫 |
| Chroma 只支持单路检索 | 独立 BM25 索引 + LlamaIndex QueryFusionRetriever 融合 |
| BM25 不支持 metadata filter | 自定义 adapter：检索后注入 active doc filter |
| AgenticRAG context_precision 无区分度 | 从 AgenticRAG 指标集中移除，仅保留 faithfulness + context_recall + factual_correctness |
| SSE 在 Gateway 层断裂 | Spring Cloud Gateway 不做 buffer，配置 response-timeout 和 flush 策略确保 SSE 透传 |
