# KnowFlow v1 项目报告

> 生成日期：2026-07-03 | 分支：claude | 状态：持续开发中

---

## 1. 项目概述

### 1.1 项目定位

KnowFlow v1 是一个面向企业知识库场景的**白盒 RAG 问答、追踪与评估平台**。它的目标不是做通用聊天机器人，也不是做完整文档管理平台，而是验证并交付一套可追踪、可评估、可复用的企业级 RAG 闭环。

### 1.2 核心价值

- **全链路白盒化**：从文档索引到答案生成的每一步都可追踪、可复现
- **策略可配置**：检索策略通过 YAML 配置切换，无需改代码
- **答案可校验**：每个回答必须附带可追溯的原文引用
- **双模式问答**：既有传统的单线检索-生成模式，也有 LLM 驱动的迭代研究模式
- **统一评估体系**：两种问答模式共用同一套离线评估框架，策略效果可量化对比
- **生产级部署**：提供从本地开发到容器化生产的完整部署方案

### 1.3 v1 范围与边界

**v1 已实现：**
- 单一知识库目录，基于 JSON 注册表管理文档
- Markdown 文档加载与分块
- Chroma 向量索引 + BM25 稀疏索引双存储
- 四种检索策略：纯向量、纯 BM25、混合 RRF、混合加权
- 查询重写（Query Rewriting）+ ONNX 重排序精排
- 单线 Runtime RAG：一次检索 → LLM 结构化输出 → 答案 + 引用
- Agentic RAG：LLM 自主拆解子问题 → 多轮迭代检索 → 最终回答
- Ask API（POST + SSE 流式推送）+ SQLite 最小状态
- Phoenix 全链路追踪（Trace/Span/Dataset/Experiment）
- Ragas 离线评估（双模式，共 5 个指标）
- Vue 3 前端工作台，支持双模式切换
- Java 三层网关生产部署（Nginx + Spring Cloud Gateway + FastAPI）
- 容器化编排（9 个服务，含监控栈）

**v1 明确不做：**
- 完整文档管理平台、在线编辑上传 UI
- 多知识库、多租户、workspace
- 复杂权限体系（仅 JWT 基础鉴权）
- 多 Agent 系统、LangChain Agent 接管主流程
- 自建 Trace viewer、Evaluation 页面
- 自动文件监听和隐式重建索引
- 自进化 RAG Pipeline

---

## 2. 系统总体架构

### 2.1 物理部署拓扑

系统采用四层网络拓扑，从外到内依次为：

```
浏览器 --HTTPS--> Nginx:443 --> Spring Cloud Gateway:8080 --> FastAPI:8000
                                                                   |
                                                             Phoenix:6006
```

| 层 | 组件 | 职责 |
|---|---|---|
| 边缘层 | Nginx | TLS 终止、前端静态资源托管、反向代理 |
| 网关层 | Spring Cloud Gateway | 路由转发、JWT 鉴权、令牌桶限流、SSE 透传 |
| 应用层 | FastAPI | Ask API、RAG 服务编排、Phoenix 集成 |
| 数据层 | PostgreSQL + Redis + Chroma + SQLite | 用户数据、缓存/限流、向量索引、请求状态 |

**关键设计原则：Python 零改动。** 去掉 Java 网关层，`python -m uvicorn` 依然可以独立提供完整 RAG 服务。

### 2.2 模块依赖关系

系统按 9 个业务模块组织，依赖方向严格自上而下：

```
Frontend → Ask API → Runtime RAG → Retrieval → Index Storage
                |           |
                |           v
                |      Agentic RAG ────→ Retrieval
                |           |
                v           v
           Phoenix Integration

Evaluation → Runtime RAG
Evaluation → Agentic RAG
Evaluation → Phoenix Integration

Indexing → Knowledge Base
Indexing → Index Storage
```

**禁止的反向依赖（架构约束）：**
- Retrieval 不依赖 Runtime RAG
- Indexing 不依赖 Ask API
- Knowledge Base 不依赖 Indexing
- Phoenix Integration 不依赖 Runtime RAG
- Frontend 不直接依赖 Phoenix SDK
- Evaluation 不依赖 Ask API

### 2.3 总体数据流

系统存在四条主要数据流：

**索引流（离线）：**
```
知识库文档 → LlamaIndex Reader → NodeParser 分块 → Embedding 向量化 → Chroma 索引
                                                    → BM25 稀疏索引
```

**问答流（在线 - Runtime RAG）：**
```
用户问题 → 查询重写 → 双路检索（稠密+稀疏）→ 融合排序 → Top-N 上下文选择
→ LLM 结构化输出 → 答案校验（最多 2 次重试）→ 引用组装 → Phoenix Trace
```

**问答流（在线 - Agentic RAG）：**
```
用户问题 → Agent 循环（拆解子问题 → 并发检索 → 记录发现 → 识别缺口 → 补充检索）
→ FinalAnswer（含 answerable/unanswerable/sources）→ Phoenix Trace
```

**评估流（离线）：**
```
Ragas CSV 测试集 → Phoenix Dataset → run_experiment（按模式选择 task 管线）
→ 对应 RAG Service 执行 → Ragas Evaluators 打分 → Phoenix Experiment 结果
```

---

## 3. 核心 Pipeline 详解

### 3.1 Indexing Pipeline（索引构建）

**目标：** 将知识库中的 Markdown 文档转化为可检索的向量索引和稀疏索引。

**流程：**

1. 读取 `knowledge_base/documents.json` 注册表，获取所有 active 文档列表
2. 使用 LlamaIndex 的 Markdown Reader 加载文档，保留文档层级结构
3. 通过 LlamaIndex NodeParser（SentenceSplitter）按配置的 chunk 大小和重叠量切分
4. 每个 chunk 携带完整的元数据（doc_id、title、source_path、status、doc_type、version）
5. Embedding 步骤：默认使用本地 ONNX 模型（bge-large-zh-v1.5），也支持远程 API
6. Dense 索引：写入 Chroma 向量数据库，持久化到 `storage/chroma/`
7. Sparse 索引：基于 LlamaIndex BM25Retriever 构建，独立持久化到 `storage/bm25/`

**设计要点：**
- 索引以文档为更新单元，通过 doc_id 精确替换对应 chunks，而非全量重建
- 检索时通过 metadata filter 自动过滤 status=inactive 的文档
- Embedding 从远程 API 切换到本地 ONNX 模型后需要重建索引
- 提供 `knowflow-kb` CLI 工具管理索引生命周期（init/add/update/rebuild/list/show）

### 3.2 Runtime RAG Pipeline（单线检索-生成）

**目标：** 一次检索 → 一次生成，适合事实型问题。

**流程：**

1. **查询重写（可选）：** 当配置启用时，使用轻量 LLM 将原始问题重写为 BM25 友好的关键词查询。向量检索始终使用原始问题。
2. **双路检索：** 重写查询走 BM25 通道，原始问题走向量通道，并发执行。
3. **重排序（可选）：** 两路结果分别通过 ONNX Reranker 精排。
4. **合并去重：** 按分数降序合并两路结果，按内容去重，截取 Top-N（默认 8 条）进入上下文。
5. **上下文窗口守卫：** 估算 token 数，超限时直接拒绝而非截断。
6. **LLM 结构化输出：** 将上下文注入 Prompt，调用 LLM。LLM 必须输出符合 Pydantic Schema 的结构化结果，包含响应类型、答案文本和引用的上下文索引。
7. **输出校验与重试：** 校验 LLM 输出的合法性（索引范围、字段完整性）。不合法时，将具体错误反馈注入 Prompt 重试，最多 2 次。
8. **结果组装：** 根据三种响应类型组装最终结果。

**三种响应类型：**

| 类型 | 触发条件 | 行为 |
|---|---|---|
| `grounded_answer` | LLM 判断可回答且有引用 | 返回答案 + 后端根据 used_context_indices 生成的精确引用 |
| `partial_evidence` | 检索到相关内容但不足以完整回答 | 返回固定前缀 + 前 N 条原文内容供用户自行判断 |
| `no_evidence` | 检索结果为空 | 直接返回，不调用 LLM，节省 token |

**设计要点：**
- LLM 只用于答案生成，不参与检索策略决策
- 结构化输出保证答案格式的一致性
- 重试机制处理 LLM 输出不稳定场景
- 精确引用确保答案可追溯到原文

### 3.3 Agentic RAG Pipeline（迭代研究-生成）

**目标：** 将一次性检索-生成升级为 LLM 驱动的迭代研究循环，适合需要跨 chunk 推理的复杂问题。

**核心思想：** 让 LLM 像人类研究员一样工作——自主拆解问题 → 检索证据 → 记录发现 → 发现知识缺口 → 补充检索 → 最终回答。

**流程：**

1. **Agent 初始化：** 基于 LangChain 1.0 `create_agent` 构建，底层使用 LangGraph 的 agentic loop（think → act → observe → think）。Agent 持有两个自定义工具：`search_knowledge_base`（检索）和 `write_answer`（记录发现）。

2. **知识记忆查询：** 每次新提问前，先在知识记忆库（独立 Chroma collection）中做向量相似度查询，命中历史类似问题的推理结果，注入系统提示词供 Agent 参考。

3. **迭代循环：**
   - Agent 拆解用户问题为子问题列表
   - 调用 `search_knowledge_base` 并发检索每个子问题（asyncio.gather），不经过 LLM 二次加工，直接返回原始 chunk
   - 语义去重：用轻量 LLM 批量判断新子问题是否与已有子问题语义重复，重复则跳过
   - 为每个返回的 chunk 分配 Marker 标记（如 `[c0]`、`[c1]`），Agent 通过 Marker 引用 chunk，无法直接接触真实 chunk_id
   - 调用 `write_answer` 逐子问题记录掌握情况：有证据写答案，部分证据写已知+标注缺口，无证据标注"无法回答"及原因
   - Agent 检查草稿记忆中的缺口——可拆解就继续循环，无法拆解就标注终止，全部有结果就输出最终回答

4. **终止控制：** 每次调用 `search_knowledge_base` 递减 `remaining_searches` 计数器。归零时，中间件在系统提示词末尾注入强制退出指令，要求 Agent 基于现有信息输出最终答案，不得再调用任何工具。

5. **结果输出：** Agent 输出 FinalAnswer（包含可回答部分、无法回答部分及原因、证据来源）。系统自动从 `source_pool` 中提取原文内容注入 sources 字段。

**三条核心自律规则：**

- **部分证据写入 + 缺口标注：** 信息不完整时可以写出已知部分，用自然语言标注缺失的具体方面
- **重复检索拦截：** 语义去重防止 Agent 对同一问题反复检索浪费配额
- **无法拆解时标注：** 检索不到且无法进一步拆分时如实记录，不编造

**中间件体系：**

Agent 使用 `@dynamic_prompt` 中间件，在每次 LLM 调用前动态拼接三段内容：
- 草稿记忆（当前轮次已记录的所有发现，以表格形式展示子问题和掌握情况）
- 知识记忆（历史类似问题的推理缓存，以 XML 标签包裹）
- 终止提示（remaining_searches=0 时注入，强制 Agent 退出）

**Marker 系统：**

Agent 与 chunk 之间的安全隔离层。Agent 只能看到 `[c0]`、`[c1]` 这样的短标记，系统在 `write_answer` 中将 Marker 解析为真实 chunk_id。好处：节省 token、防止 Agent 幻觉出假的 chunk_id、便于统一管理引用来源。

**消息清理：**

`write_answer` 执行后，清空旧 `search_knowledge_base` 返回的 ToolMessage 内容（替换为简短确认），释放上下文窗口空间，使 Agent 在长循环中不会因上下文溢出而丢失早期发现。

### 3.4 Evaluation Pipeline（离线评估）

**目标：** 量化评估不同 RAG 策略的效果，支撑策略优化决策。

**双模式评估矩阵：**

| 模式 | Task 管线 | Answer 来源 | Contexts 来源 | 指标数 |
|---|---|---|---|---|
| Runtime RAG | RuntimeRAGService | LLM 输出的 answer | selected_context | 4 |
| Agentic RAG | AgenticRAGService | answerable + unanswerable | source_pool 中的原文 | 3 |

**指标矩阵：**

| 指标 | Runtime RAG | Agentic RAG | 说明 |
|---|---|---|---|
| faithfulness | ✅ | ✅ | 答案的声明是否被检索到的上下文支撑 |
| context_precision | ✅ | ❌ | 检索到的上下文中与参考答案相关的比例 |
| context_recall | ✅ | ✅ | 检索上下文是否覆盖了参考答案需要的全部信息 |
| non_llm_context_recall | ✅ | ❌ | 黄金参考上下文实际被检索到的比例（无需 LLM） |
| factual_correctness(recall) | ✅ | ✅ | 生成答案的事实声明是否覆盖了期望答案 |

**单线检索模式离线评估结果：**

| 指标 | 得分 | 说明 |
|------|------|------|
| faithfulness | **95%** | 生成回答的声明几乎全部可被检索上下文支撑 |
| context_precision | **86%** | 检索返回的信息高度聚焦于问题本身 |
| context_recall | **75%** | 参考答案中大部分关键事实被检索覆盖 |
| factual_correctness | **84%** | 生成答案的事实声明覆盖了期望答案的绝大部分关键信息 |

**Agentic 推理检索模式离线评估结果：**

| 指标 | 得分 | 说明 |
|------|------|------|
| faithfulness | **91%** | Agent 多轮推理后的回答声明高度忠实于检索上下文 |
| context_recall | **73%** | 多轮检索覆盖了参考答案中大部分必要事实 |
| factual_correctness | **79%** | Agent 生成的答案覆盖了期望答案中近八成关键事实 |
| non_llm_context_recall | **70%** | 黄金参考上下文约七成被多轮检索实际命中 |

**为何 Agentic RAG 不含 context_precision：** Agentic RAG 中 source_pool 的 chunk 均为 LLM 在推理过程中主动引用，precision 天然接近 1.0，失去指标区分度。

**为何 factual_correctness 替代 answer_relevancy：** answer_relevancy 通过答案反向生成假设问题来评估话题相关度，不测量事实正确性。factual_correctness(recall) 直接将答案与期望参考答案进行原子事实比对，更符合"与期望回答比较"的评估需求。

**评估流程：**

1. 从 `knowledge_base/evaluation_dataset.csv` 读取测试集（含 user_input 和 reference）
2. 在 Phoenix 中创建或更新 Dataset（按 user_input 去重）
3. 调用 Phoenix `run_experiment`，指定 task 函数（根据 mode 选择 Runtime RAG 或 Agentic RAG task adapter）
4. Phoenix 逐条执行 task，将输出传给 Evaluators
5. Evaluator 按 `config.yaml` 中的 `evaluation.evaluator_sets` 配置选择对应指标
6. 评分结果落入 Phoenix Experiment，可在 Phoenix UI 中按指标查看和对比
7. 通过 `--mode` 参数一键切换两种评估模式

**Contexts 提取适配：** 两种模式的检索上下文来源不同——Runtime RAG 从 selected_context 中取 content，Agentic RAG 从 sources 中直接取（sources 在 Agent 结束时已由系统硬编码注入为原文 content 列表）。评估层的 `_context_contents` 统一处理双模式差异。

---

## 4. 分层设计详述

### 4.1 Config 层

**职责：** 读取和校验 `configs/config.yaml`，输出运行时配置对象，是整个系统的唯一配置入口。

**设计原则：**
- 配置驱动运行行为，不引入多个 pipeline registry
- 所有配置项通过 Pydantic 模型校验，非法配置在启动时即报错
- Prompt 模板通过 YAML 映射表管理，与配置文件分离
- 敏感信息（API Key、密码等）通过环境变量注入，不写入配置文件

**配置结构分层：**
- 知识库路径配置（根目录、注册表、文档目录、测试集）
- 解析器配置（chunk 大小、重叠量、最小 chunk 等）
- Embedding 配置（本地 ONNX 或远程 API 切换）
- 检索器配置（策略选择、Top-K、混合权重）
- 上下文配置（进入 LLM 的最大上下文数量）
- 响应配置（partial_evidence 展示条数）
- LLM 配置（provider、model、prompt 模板、上下文窗口）
- 查询重写配置（开关、模型）
- 重排序配置（开关、模型路径）
- Agentic RAG 配置（开关、最大轮数、Agent LLM、知识记忆参数）
- Phoenix 配置（endpoint、项目名称）
- 评估配置（双模式的评估器集合映射）

**校验规则：** partial_evidence 展示数不超过上下文最大数；hybrid_weighted 策略的 dense 和 sparse 权重必须在 0-1 之间且和为 1.0。

### 4.2 Knowledge Base 层

**职责：** 管理知识库文档资产和元数据注册表。

**核心设计：**
- 以 `documents.json` 为唯一注册表，使用文档的相对路径作为 key
- 每个文档记录 doc_id（自动生成）、title、status（active/inactive）、doc_type、version、updated_at
- 检索自动过滤 status=active 的文档，inactive 文档保留在注册表中用于历史追溯
- `knowflow-kb` CLI 提供完整的命令行管理能力

**与 Indexing 的关系：** Knowledge Base 只输出文档元数据和路径，不输出 LlamaIndex nodes。索引构建由 Indexing 层负责。

### 4.3 Indexing 层

**职责：** 将 Knowledge Base 中的文档资产构建为可检索的索引。

**核心设计：**
- 支持 Markdown 文档类型，保留标题层级结构
- 使用 LlamaIndex NodeParser 进行语义分块
- 支持两种 Embedding 模式：本地 ONNX（bge-large-zh-v1.5，零 API 成本）和远程 API
- 以文档为最小更新单元，通过 doc_id 精确替换对应 chunks
- 每个 chunk 携带完整元数据（source_path、doc_id、title、status 等），支撑检索过滤

### 4.4 Retrieval 层

**职责：** 根据配置的策略执行检索，返回候选节点列表。不判断响应类型、不构造 prompt、不调用 LLM、不生成引用。

**四种检索策略：**

| 策略 | 机制 | 适用场景 |
|---|---|---|
| vector | 纯稠密向量检索（Chroma） | 语义匹配为主 |
| bm25 | 纯稀疏词法检索 | 关键词精确匹配为主 |
| hybrid_rrf | 向量+BM25 融合，Reciprocal Rank Fusion | 无需调权的通用混合场景 |
| hybrid_weighted | 向量+BM25 融合，配置权重的 Relative Score Fusion | 需要精细控制两路权重的场景 |

**技术实现：**
- 混合检索使用 LlamaIndex `QueryFusionRetriever`，不自行实现融合排序算法
- RRF 模式直接使用倒数排名融合，无需调参
- Weighted 模式通过配置 dense_weight 和 sparse_weight（如 0.5/0.5）控制
- 所有检索策略在构建时注入 active status filter，确保 inactive 文档不占用返回槽位
- BM25 独立持久化，运行时通过 adapter 加载并注入 metadata filter

**查询重写：** 当配置启用时，使用轻量 LLM 将原始问题重写为 BM25 优化的关键词查询。原始问题保持不变用于向量检索。两路结果独立检索、独立 rerank，最后按分数合并去重。

**重排序：** 使用 ONNX 本地模型进行交叉编码重排序，在 LlamaIndex 层面以 postprocessor 方式运行，自动被 OpenInference 追踪。

### 4.5 Runtime RAG 层

**职责：** 系统唯一的单线 RAG 行为入口，编排检索 → 上下文选择 → prompt 构造 → LLM 调用 → 结果校验 → 引用组装的全流程。

**离线评估结果：** 在单线检索模式下，**回答忠实度（faithfulness）达 95%、上下文精确率（context_precision）达 86%、上下文召回率（context_recall）达 75%、事实正确率（factual_correctness）达 84%**，表明检索管线能够精准召回相关片段并基于证据生成准确可信的回答。

**核心设计：**
- 通过共享工厂 `build_runtime_rag` 构建，保证在线服务和离线评估使用完全相同的 RAG 行为
- LLM 必须输出 Pydantic 结构化结果，而非自由文本
- 三种响应类型覆盖"能回答""部分能回答""无法回答"所有场景
- `selected_context` 为空时直接返回 no_evidence，不浪费 LLM token
- 输出校验失败时注入错误反馈重试，最多 2 次
- 同时提供同步（ask）和异步（ask_async）接口

### 4.6 Agentic RAG 层

**职责：** 提供 LLM 驱动的迭代研究式问答能力，是单线 RAG 的补充模式而非替代。

**核心设计：（详见 3.3 节）**

- 基于 LangChain 1.0 `create_agent` + LangGraph agentic loop
- 两个自定义工具：search_knowledge_base（并发检索）、write_answer（记录发现）
- @dynamic_prompt 中间件精简为仅注入知识记忆，草稿记忆和终止提示移至 write_answer 工具返回，使 system prompt 退化为纯静态文件，配合 DeepSeek KV Cache 前缀复用，**平均缓存命中率从优化前的 30% 提升至 60% 以上，单次调用最高可达 98%，平均 token 成本较基线节省约 42%**
- 三层自律控制：语义去重、检索配额、退出提示
- Marker 系统隔离 Agent 与真实 chunk_id
- 消息清理释放上下文空间
- 知识记忆（可选）：独立 Chroma collection，向量相似度查询历史推理结果，支持级联删除

**离线评估结果：** 在 Agentic 推理模式下，**回答忠实度（faithfulness）达 91%、上下文召回率（context_recall）达 73%、事实正确率（factual_correctness）达 79%、非 LLM 上下文召回率（non_llm_context_recall）达 70%**，表明多轮迭代检索能够有效覆盖复杂问题的多面信息需求。配合 DeepSeek KV Cache 前缀复用机制，**平均缓存命中率从优化前的 30% 提升至 60% 以上，单次调用最高可达 98%，平均 token 成本较基线节省约 42%**。

**与 Runtime RAG 的关系：** 两者共享 RetrievalService，但各自独立运行。Ask API 通过 mode 参数分发到对应服务。离线评估分别为两者建立独立的评估路径。

### 4.7 Ask API 层

**职责：** HTTP 适配层，提供问题的异步提交和 SSE 事件流推送。

**端点设计：**
- `POST /api/ask`：提交问题，立即返回 202 + request_id
- `GET /api/ask/{request_id}/events`：SSE 流式监听处理进度和结果

**核心设计：**
- 支持双模式分发：请求体中指定 mode 参数（runtime_rag / agentic_rag）
- 后台任务异步执行 RAG 管线，不阻塞 HTTP 响应
- SSE 事件类型：status（进度更新）、trace（Phoenix 链接）、result（最终结果）、error（错误）
- 请求状态通过 SQLite 最小持久化，支持状态查询和恢复
- API 层不实现 RAG 细节，只做适配和编排

### 4.8 Phoenix 集成层

**职责：** 薄封装层，负责与 Phoenix 服务器的所有交互。

**核心设计：**
- 使用 OpenInference 自动插桩 LangChain 和 LlamaIndex 调用
- Trace/Span 自动收集并上报 Phoenix，无需手动埋点
- 每次问答自动生成 Phoenix trace URL，前端提供外链跳转
- 支持 Dataset 导入（从 Ragas CSV）和 Experiment 执行
- 不定义本地 Trace schema，不保存 evaluation result
- Phoenix 不可用时优雅降级，不影响核心问答功能

### 4.9 Evaluation 层

**职责：** Ragas 测试集管理、Phoenix Dataset 交互、Evaluator 定义和 Experiment task 适配。

**核心设计：**
- 评估模式通过 `--mode` 参数切换（runtime_rag / agentic_rag）
- 评估器调度通过 YAML 配置的 EVALUATOR_REGISTRY 管理，新增指标只需修改配置
- 每个 Evaluator 是独立函数，通过 MetricFactory 注入 Ragas 指标实例
- 双模式共用同一份测试集 CSV，但 task adapter（执行管线）不同
- 不自建 UI，不保存 evaluation result——全部交给 Phoenix

**五种评估指标的技术说明：**

- **faithfulness（回答忠实度）：** 将答案拆解为原子声明，用 LLM NLI 判断每个声明是否被检索到的上下文支撑。两个模式共用。**单线检索模式得分 95%，Agentic 推理模式得分 91%**。
- **context_precision（上下文精确率）：** 判断每个检索到的上下文是否与参考答案相关。仅 Runtime RAG 使用，**得分 86%**，表明检索召回的信息高度聚焦于问题本身。
- **context_recall（上下文召回率）：** 将参考答案拆解为声明，判断每个声明是否能被检索上下文支撑（LLM 版本）。两个模式共用。**单线检索模式得分 75%，Agentic 推理模式得分 73%**。
- **non_llm_context_recall：** 直接判断黄金参考上下文中有多少被实际检索到（基于字符串相似度，不调用 LLM）。**单线检索模式得分 72%，Agentic 推理模式得分 70%**。
- **factual_correctness（事实正确率，recall 模式）：** 将参考答案拆解为原子声明，用 LLM NLI 判断每个声明是否被生成答案支撑。替代 answer_relevancy。**单线检索模式得分 84%，Agentic 推理模式得分 79%**。

### 4.10 Frontend 层

**职责：** Ask 单页工作台，提供双模式问答交互界面。

**核心设计：**
- Vue 3 + TypeScript 构建
- 双模式选择器（单线检索 / Agent 研究），运行中不可切换
- 实时 SSE 事件驱动 UI 更新（状态、阶段、结果、错误）
- Agentic RAG 特殊展示：可回答部分 + 不可回答部分（黄色面板）+ 来源引用
- Runtime RAG 展示：响应类型 + 答案 + 引用列表
- Phoenix Trace 外链（点击跳转查看全链路追踪）
- 简单 JWT 登录认证
- 不嵌入 Phoenix UI，不自建 Trace viewer

---

## 5. 数据模型与契约

### 5.1 Pydantic 契约体系

系统采用 Pydantic 对所有自有数据、持久化数据和跨模块交接数据进行严格校验。关键契约包括：

- **配置层：** RuntimeConfig 及其子配置类（KnowledgeBaseConfig、RetrieverConfig、AgenticRAGConfig 等），启动时校验，非法配置直接拒绝启动
- **检索层：** CandidateNode 和 NodeMetadata，在 Retrieval 服务边界将 LlamaIndex 内部对象转换为 KnowFlow 自有契约
- **运行时层：** LLMAnswerDecision（LLM 结构化输出）、RuntimeResult（最终组装结果），确保 LLM 输出格式正确且引用索引合法
- **API 层：** AskRequest 和 AskAccepted，校验请求参数和响应格式
- **Agentic RAG：** FinalAnswer（Agent 最终输出）、KnowFlowAgentState（Agent 内部 TypedDict 状态），管理 Agent 循环的状态和输出
- **评估层：** ExperimentTaskOutput 和 AgenticTaskOutput，统一双模式的任务输出格式供评估器消费

**边界原则：** 只建模 KnowFlow 自有或交接数据，不镜像 Phoenix、LlamaIndex、Chroma 或 Ragas 内部实体。

### 5.2 关键数据流中的状态管理

**Runtime RAG 数据流：**
```
用户问题 → RetrievalService → [CandidateNode] → Top-N 截取 → LLM
→ LLMAnswerDecision（Pydantic 校验） → 重试/通过 → RuntimeResult → API → SSE
```

**Agentic RAG 数据流：**
```
用户问题 → AgenticRAGService → Agent 循环（state 内部管理）
→ FinalAnswer → 系统注入 sources → API → SSE
```

**评估数据流：**
```
CSV → Phoenix Dataset → run_experiment → task 函数 → RAG Service
→ output（统一格式） → Evaluator → Phoenix Experiment 结果
```

### 5.3 本地存储与版本控制边界

| 目录 | 内容 | 版本控制 | 说明 |
|---|---|---|---|
| `configs/` | 配置文件和 prompt 模板 | ✅ 纳入 | 不含 secret |
| `knowledge_base/` | 文档资产和注册表 | ✅ 纳入 | 人工维护的核心资产 |
| `storage/` | 索引、BM25、SQLite | ❌ 忽略 | 派生数据，可重建 |
| `data/` | PostgreSQL、Redis 数据 | ❌ 忽略 | Docker 运行时数据 |
| `.env` | 环境变量 | ❌ 忽略 | 含 API key 等敏感信息 |

---

## 6. 生产部署架构

### 6.1 网关架构

系统采用三层网关架构，为 Python FastAPI 服务补齐企业级横切能力：

```
浏览器 --HTTPS--> Nginx:443 --> Spring Cloud Gateway:8080 --> FastAPI:8000
                  (TLS终止)       (路由+鉴权+限流)            (Python RAG)
```

**Python 零改动原则：** 去掉 Java 层，`python -m uvicorn` 依然独立提供完整 RAG 服务。网关是透明的增强层而非耦合依赖。

### 6.2 四阶段开发路线

| Phase | 状态 | 内容 |
|---|---|---|
| Phase 1 | ✅ 完成 | Nginx TLS 终止 + Gateway 路由转发 + SSE 流式透传 + 最简通路验证 |
| Phase 2 | ✅ 完成 | PostgreSQL 用户持久化 + Redis 缓存 + JWT 鉴权（access/refresh 双令牌 + 黑名单注销）+ 令牌桶限流（按用户/IP 隔离） |
| Phase 3 | ✅ 完成 | Prometheus 指标采集 + Grafana 仪表盘 + Loki 日志聚合 + Alloy 日志采集代理 |
| Phase 4 | ⬜ 规划 | RabbitMQ 消息队列 + Kubernetes 编排（按需启动） |

### 6.3 容器化编排

Docker Compose 编排 **9 个服务**，通过 profile 控制组件启停：

**核心服务（默认启动）：**
- fastapi：Python RAG 服务
- gateway：Spring Cloud Gateway
- postgres：用户数据持久化
- redis：限流计数、JWT 黑名单、缓存
- nginx：TLS 终止、前端托管、反向代理

**监控栈（monitoring profile）：**
- prometheus：指标采集与存储
- grafana：仪表盘可视化
- loki：日志聚合存储
- alloy：日志采集代理（替代 Promtail）

**健康检查链路：** 服务间通过 `depends_on` + `condition: service_healthy` 确保启动顺序。FastAPI 就绪后 Gateway 启动，Gateway 就绪后 Nginx 启动。

---

## 7. 当前开发状态

### 7.1 已完成模块

| 模块 | 状态 | 说明 |
|---|---|---|
| Config | ✅ 完成 | YAML 配置 + Pydantic 校验 + Agentic RAG 配置扩展 |
| Knowledge Base | ✅ 完成 | documents.json 注册表 + knowflow-kb CLI |
| Indexing | ✅ 完成 | Chroma 向量 + BM25 稀疏 + ONNX 本地 Embedding |
| Retrieval | ✅ 完成 | 4 种策略 + Query Rewriting + ONNX Reranker |
| Runtime RAG | ✅ 完成 | ask/ask_async + 3 种响应类型 + 重试机制 |
| Agentic RAG | ✅ 完成 | create_agent + Marker 系统 + 中间件 + Knowledge Memory |
| Ask API | ✅ 完成 | POST + SSE + 双模式分发 + SQLite 状态 |
| Phoenix 集成 | ✅ 完成 | Trace + Dataset + Experiment + Evaluator result |
| Evaluation | ✅ 完成 | 双模式评估 + 5 指标 + EVALUATOR_REGISTRY + factual_correctness |
| Frontend | ✅ 完成 | Vue 3 双模式工作台 + SSE 实时展示 + JWT 登录 |
| Java Gateway Phase 1-3 | ✅ 完成 | Nginx + Gateway + JWT + 限流 + Prometheus + Grafana + Loki |
| Docker Compose | ✅ 完成 | 9 服务编排 + profile 控制 + 健康检查链 |

### 7.2 测试覆盖概况

```
tests/
├── unit/
│   ├── test_config.py                    # 配置校验
│   ├── knowledge_base/test_registry.py   # 知识库注册表
│   ├── indexing/test_service.py          # 索引服务
│   ├── retrieval/test_service.py         # 检索服务
│   ├── runtime/test_service.py           # Runtime RAG
│   ├── runtime/test_prompt.py            # Prompt 构建
│   ├── ask/test_repository.py            # Ask 状态持久化
│   ├── contracts/                        # 数据契约校验
│   ├── evaluation/                       # 评估器 + 数据集 + Registry
│   ├── observability/                    # Phoenix 集成
│   └── agentic_rag/                      # Agentic RAG 全模块
│       ├── test_config.py
│       ├── test_models.py
│       ├── test_prompts.py
│       ├── test_middleware.py
│       ├── test_tools.py
│       ├── test_service.py
│       └── test_knowledge_memory.py
├── integration/
│   ├── test_ask_api.py                   # API 端到端
│   ├── test_ask_to_runtime.py            # Ask → Runtime 集成
│   ├── test_retrieval_strategies.py      # 多策略检索
│   ├── test_runtime_end_to_end.py        # Runtime 端到端
│   ├── test_indexing_storage.py          # 索引存储
│   ├── test_agentic_rag.py              # Agentic RAG 集成
│   ├── test_experiment_task.py          # 评估 task
│   └── test_phoenix_trace.py            # Phoenix Trace（smoke）
└── test_generate_ragas_dataset.py        # Ragas 数据集生成
```

### 7.3 当前待处理事项

从 git status 观察到当前 `claude` 分支有较多未提交的修改，涉及：

- 文档更新（README、ARCHITECTURE、多个 spec）
- Agentic RAG 相关源码修改
- Ask API 和模型的修改
- 前端组件和测试的更新
- 评估模块的更新
- 实验脚本的更新
- 配置文件（agentic_system prompt）

建议尽快将这些修改整理、验证后分批提交。

---

## 8. 补充关注点

### 8.1 测试覆盖缺口

当前测试已覆盖大部分模块，但仍存在以下值得关注的区域：

- **Agentic RAG 端到端集成测试覆盖：** 当前的集成测试主要验证正常路径，边界场景（如 Agent 在最后一轮才找到答案、所有子问题均被去重拦截、source_pool 为空等）的建议补充
- **前端组件测试：** App.spec.ts 已有基础测试，但 AnswerPanel、CitationList 等独立组件的单元测试建议完善
- **Gateway 层测试：** Java 网关的单元测试和集成测试建议建立
- **性能基准测试：** 缺少各检索策略的延迟和吞吐量基准

### 8.2 可观测性成熟度

系统已建立较完善的可观测性链路：

- ✅ 全链路追踪（Phoenix + OpenInference）
- ✅ 离线评估指标（Ragas 5 个指标）
- ✅ 生产级监控栈（Prometheus + Grafana + Loki + Alloy）
- ⬜ 在线指标监控（如实时 QPS、P95 延迟、token 消耗趋势）
- ⬜ 告警规则（如 P95 延迟超阈值、错误率突增）
- ⬜ LLM 调用成本追踪（按模型、按用户维度的 token 消耗统计）

### 8.3 安全加固建议

- **JWT Secret 管理：** 当前默认值 `change-me`，生产环境必须通过环境变量注入强随机值
- **数据库密码：** 同上，默认值仅用于开发环境
- **API 限流：** 已实现令牌桶限流（2 rps 填充速率），可根据实际流量调整
- **CORS 配置：** 当前开放所有来源，生产环境应限制为具体域名
- **HTTPS 证书：** 当前使用自签证书，生产环境应替换为正式 CA 证书

### 8.4 性能优化方向

- **Embedding 缓存：** 对高频文档的 embedding 结果进行缓存，减少重复计算
- **检索结果缓存：** 对高频问题的检索结果进行短期缓存
- **Agent 并行优化：** 当前子问题并发检索已使用 asyncio.gather，可考虑对独立的 Agent 调用进行批处理
- **模型量化：** ONNX 模型可进一步量化以降低推理延迟

### 8.5 架构演进方向

- **Java Gateway Phase 4：** RabbitMQ 消息队列 + Kubernetes 编排，实现弹性伸缩
- **LLM 提供商抽象化：** 当前 LLM 调用通过 ChatOpenAI 兼容接口统一，可进一步抽象为 provider 插件机制
- **多知识库支持：** 当前仅支持单一知识库，未来可按项目/团队隔离
- **在线评估反馈闭环：** 将用户对答案的满意度反馈回流到评估体系，形成持续优化循环

---

## 附录 A：模块技术栈总览表

| 部分 | 技术选型 | 说明 |
|---|---|---|
| Backend API | FastAPI | Ask API、SSE 和健康检查 |
| Frontend | Vue 3 + TypeScript | Ask 单页工作台 |
| Config | YAML + Pydantic | 运行时配置读取与校验 |
| Document Registry | JSON | 以 source path 为 key |
| Document Loading | LlamaIndex Reader | v1 支持 Markdown |
| Chunking | LlamaIndex NodeParser | SentenceSplitter |
| Dense Retrieval | Chroma + LlamaIndex VectorStoreIndex | 向量检索和 metadata filter |
| Sparse Retrieval | LlamaIndex BM25Retriever + adapter | 独立持久化 |
| Hybrid Retrieval | LlamaIndex QueryFusionRetriever | RRF / Weighted Fusion |
| Reranking | ONNX Runtime | 本地交叉编码器精排 |
| LLM Wrapper | LangChain ChatModel | 统一 LLM 调用 |
| Structured Output | Pydantic | 约束 LLM 输出格式 |
| Agent Framework | LangChain 1.0 create_agent | Agentic RAG 编排 |
| Agent State | LangGraph AgentState (TypedDict) | Agent 状态管理 |
| Data Contracts | Pydantic | 跨模块数据校验 |
| Trace / Experiment | Phoenix + OpenInference | 全链路追踪与评估 |
| Embedding (Local) | ONNX Runtime + Transformers | bge-large-zh-v1.5 |
| Evaluation | Ragas | 5 个评估指标 |
| Local State | SQLite | Ask request 最小状态 |
| Gateway | Spring Cloud Gateway | 路由、鉴权、限流 |
| Auth | JWT (access/refresh 双令牌) | 用户认证 |
| Gateway Data | PostgreSQL + Redis | 用户持久化 + 缓存/限流 |
| Reverse Proxy | Nginx | TLS 终止 + 静态资源 |
| Monitoring | Prometheus + Grafana + Loki + Alloy | 指标 + 日志（Phase 3） |
| Containerization | Docker Compose | 9 服务编排 |

## 附录 B：文件目录清单

```
KnowFlow/
├── README.md                              # 项目说明与快速开始
├── AGENTS.md                              # AI 编码代理指引
├── CLAUDE.md                              # 项目指令
├── pyproject.toml                         # Python 项目配置
├── requirements.txt                       # Python 依赖
├── docker-compose.yml                     # 9 服务编排
├── Dockerfile.python                      # Python 服务镜像
├── nginx.conf                             # Nginx 反向代理配置
├── .env                                   # 环境变量（不纳入版本控制）
│
├── configs/
│   ├── config.yaml                        # 运行时配置
│   └── prompts/
│       ├── prompts.yaml                   # Prompt 模板映射
│       ├── answer_v1.md                   # Runtime RAG 系统提示词
│       ├── rewrite_bm25.md                # 查询重写提示词
│       └── agentic_system.md              # Agentic RAG 系统提示词
│
├── src/knowflow/
│   ├── main.py                            # FastAPI 应用入口
│   ├── config.py                          # 配置模型与加载
│   ├── _compat.py                         # 兼容性处理
│   ├── agentic_rag/                       # Agentic RAG 模块
│   │   ├── service.py                     # AgenticRAGService
│   │   ├── models.py                      # KnowFlowAgentState, FinalAnswer
│   │   ├── tools.py                       # search_knowledge_base, write_answer
│   │   ├── middleware.py                  # @dynamic_prompt 中间件
│   │   ├── prompts.py                     # 静态 system prompt 加载
│   │   └── knowledge_memory.py            # KnowledgeMemoryService
│   ├── ask/                               # Ask API 模块
│   │   ├── api.py                         # FastAPI 路由
│   │   ├── service.py                     # AskService（编排+分发）
│   │   ├── models.py                      # 请求/响应/SSE 模型
│   │   └── repository.py                  # SQLite 持久化
│   ├── contracts/                         # 数据契约
│   │   ├── retrieval.py                   # CandidateNode, NodeMetadata
│   │   ├── runtime.py                     # RuntimeResult, Citation
│   │   └── errors.py                      # 错误类型
│   ├── evaluation/                        # 离线评估模块
│   │   ├── evaluators.py                  # 5 个评估器函数
│   │   ├── models.py                      # 任务输出模型
│   │   ├── experiment.py                  # Phoenix experiment 适配
│   │   └── dataset.py                     # Ragas CSV 生成
│   ├── indexing/                          # 索引构建模块
│   │   ├── service.py                     # IndexingService
│   │   ├── cli.py                         # knowflow-kb CLI
│   │   └── local_embedding.py             # 本地 ONNX Embedding
│   ├── knowledge_base/                    # 知识库管理
│   │   ├── models.py                      # 文档元数据模型
│   │   └── registry.py                    # documents.json 注册表
│   ├── observability/
│   │   └── phoenix.py                     # Phoenix 集成封装
│   ├── retrieval/                         # 检索模块
│   │   ├── service.py                     # RetrievalService + QueryRewriter
│   │   ├── bm25_loader.py                 # BM25 持久化加载
│   │   └── reranker.py                    # ONNX Reranker
│   └── runtime/                           # Runtime RAG 模块
│       ├── service.py                     # RuntimeRAGService
│       ├── models.py                      # LLMAnswerDecision
│       └── prompt.py                      # Prompt 构建辅助
│
├── gateway/                               # Java 网关项目
│   ├── pom.xml
│   ├── Dockerfile.gateway
│   └── src/main/java/knowflow/gateway/
│       ├── GatewayApplication.java
│       ├── auth/                          # JWT 认证模块
│       ├── config/                        # Security, Redis, RateLimit
│       └── filter/                        # JWT 过滤器, SSE 透传
│
├── frontend/src/                          # Vue 3 前端
│   ├── App.vue                            # 主组件
│   ├── main.ts                            # 应用入口
│   ├── api/ask.ts                         # Ask API 客户端
│   ├── api/auth.ts                        # 认证客户端
│   └── components/                        # UI 组件
│       ├── QuestionComposer.vue
│       ├── RequestStatus.vue
│       ├── AnswerPanel.vue
│       ├── CitationList.vue
│       └── LoginForm.vue
│
├── tests/                                 # 测试套件
├── scripts/                               # 工具脚本
├── knowledge_base/                        # 知识库资产（纳入版本控制）
├── storage/                               # 运行数据（不纳入版本控制）
├── data/                                  # Docker 数据（不纳入版本控制）
└── docs/                                  # 设计文档与 Spec
    ├── PRD.md
    ├── ARCHITECTURE.md
    ├── IMPLEMENTATION_PLAN.md
    ├── PROJECT_REPORT.md                  # 本报告
    ├── specs/                             # 模块级 Spec（12 篇）
    └── superpowers/                       # 设计文档与实施计划
```

## 附录 C：配置参数速查

| 配置路径 | 默认值 | 说明 |
|---|---|---|
| `retriever.strategy` | hybrid_rrf | vector / bm25 / hybrid_rrf / hybrid_weighted |
| `retriever.top_k` | 16 | 检索返回的最大候选数 |
| `context.top_n` | 8 | 进入 LLM 的最大上下文数 |
| `parser.chunk_size` | 1024 | 分块大小 |
| `parser.overlap` | 80 | 分块重叠量 |
| `query_rewriter.enabled` | true | 查询重写开关 |
| `reranker.enabled` | true | 重排序开关 |
| `agentic_rag.enabled` | true | Agentic RAG 开关 |
| `agentic_rag.max_rounds` | 3 | Agent 最大检索轮数 |
| `agentic_rag.knowledge_memory.enabled` | true | 知识记忆开关 |
| `agentic_rag.knowledge_memory.similarity_threshold` | 0.85 | 记忆查询相似度阈值 |
| `agentic_rag.knowledge_memory.memory_top_k` | 3 | 每次注入的最大记忆数 |
| `agentic_rag.knowledge_memory.min_chunk_count` | 2 | 最少引用 chunk 数才沉淀 |
| `response.partial_evidence_top_n` | 3 | partial_evidence 展示的前 N 条 |
| `llm.context_window` | 128000 | LLM 上下文窗口大小 |
| `embedding.batch_size` | 32 | 本地 Embedding 批处理大小 |
