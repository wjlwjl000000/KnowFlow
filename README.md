# KnowFlow

KnowFlow v1 是一个面向企业知识库场景的白盒 RAG 问答、追踪与评估 MVP。

它的目标不是做通用聊天机器人，也不是做完整文档管理平台，而是先跑通一条可追踪、可评估、可复用的企业 RAG 闭环：

```text
文档资产 -> 索引构建 -> 问答检索 -> 上下文选择 -> LLM 判断与生成
-> 后端生成引用 -> Phoenix Trace -> Phoenix Dataset / Experiment / Ragas Evaluation
```

## 当前状态

v1 MVP 已完成并归档，覆盖完整的 RAG 闭环：文档资产 -> 索引构建 -> 问答检索 -> 上下文选择 -> LLM 判断与生成 -> 后端引用 -> Phoenix Trace -> Phoenix Dataset / Experiment / Ragas Evaluation。

**Agentic RAG Pipeline** 已完成（`workflow-optimization` 分支已合入 `claude`），将一次性检索-生成升级为 LLM 驱动的迭代研究模式：自主拆解子问题 → 检索证据 → 记录发现 → 发现缺口 → 补充检索 → 最终回答。

已实现的模块：

- 知识库注册表（Document Registry）：管理文档的 active/inactive 状态与元数据
- 索引服务（Indexing Service）：Markdown 加载、Chroma 向量索引、BM25 稀疏索引、`knowflow-kb` CLI
- 检索服务（Retrieval Service）：vector / bm25 / hybrid_rrf / hybrid_weighted 四种策略，统一过滤 active 文档
- Runtime RAG Service：端到端 ask() 流程，结构化 LLM 输出，重试逻辑，引用组装
- Ask API：POST /api/ask + GET /api/ask/{id}/events SSE 流式推送，SQLite 状态持久化
- Phoenix 集成：LangChain Instrumentation，Trace/Span 收集，Dataset 导入，Experiment 与 Ragas 评估
- Vue 3 前端：Ask 单页工作台，实时 SSE 事件展示和引用卡片
- **Agentic RAG Pipeline**：LangChain 1.0 `create_agent` 驱动的迭代研究循环，知识记忆缓存复用，级联删除
- **双模式离线评估**：RuntimeRAG（4 指标）+ AgenticRAG（3 指标），answer_relevancy → factual_correctness(recall)，YAML 驱动的 EVALUATOR_REGISTRY
- **Java Gateway（Phase 1）**：Nginx + Spring Cloud Gateway 透明网关，TLS 终止、路由转发、SSE 透传，Python 零改动

关键设计方向：

- 只有一套知识库：`knowledge_base/`
- Runtime RAG 是单线检索评估入口；Agentic RAG 是多线推理评估入口
- Ask 和 Phoenix Experiment task 复用同一套 Runtime RAG / AgenticRAG
- Phoenix 负责 Trace、Dataset、Experiment、Evaluator result 展示
- KnowFlow 不自建 Trace viewer，不自建 Evaluation 页面
- Ragas 测试集保存为 CSV，并作为受控评估资产维护
- 评估通过 `--mode` 参数切换模式：`runtime_rag`（单线检索）和 `agentic_rag`（多线推理）

## 运行流程

### 安装依赖
```bash
pip install -e ".[test]"
cd frontend && npm install
```

### 配置本地环境变量（不写入值）
```bash
cp .env.example .env
# 编辑 .env，填写实际 provider 所需变量值；不要提交 .env
```

运行 experiment 时至少需要以下变量名存在且有真实值：

```text
CHATGPT_API_KEY         # RAG 生成 LLM（GPT-5-mini）
CHATGPT_BASE_URL
DEEPSEEK_API_KEY        # Ragas 评分 LLM（DeepSeek V4 Flash）
DEEPSEEK_BASE_URL
```

Embedding 默认使用本地 ONNX 模型，无需远程 API key。如需切回远程 embedding，参考下方 Embedding 配置章节。

### 启动 Phoenix
```bash
python -m phoenix.server.main serve
```

### 初始化知识库索引
```bash
knowflow-kb init
```

### 启动 FastAPI
```bash
# 开发模式（仅监控 src 目录，避免 ONNX 模型文件拖慢 reload）
python -m uvicorn knowflow.main:app --reload --reload-dir src

# 或正式启动
python -m uvicorn knowflow.main:app --host 0.0.0.0 --port 8000
```

### 启动 Vue 前端
```bash
npm --prefix frontend run dev
```

### 导入 dataset 与运行 experiment

```bash
# Runtime RAG 单线检索评估（4 指标）
python scripts/run_experiment.py --mode runtime_rag

# Agentic RAG 多线推理评估（3 指标）
python scripts/run_experiment.py --mode agentic_rag
```

KnowFlow 前端不提供 experiment 启动入口。`scripts/run_experiment.py` 会读取 `knowledge_base/ragas_dataset.csv`，在 Phoenix 中创建 dataset，根据 `--mode` 选择对应的 task 管线（RuntimeRAG 或 AgenticRAG），并按 `configs/config.yaml` 中的 `evaluation.evaluator_sets` 配置运行对应指标。脚本完成后，在 Phoenix 的 Datasets 页面打开对应 dataset，再进入 Experiments 查看 evaluator results。

### 评估模式与指标

| 模式 | Task 管线 | Answer 来源 | Contexts 来源 | 指标 |
|---|---|---|---|---|
| `runtime_rag` | `RuntimeRAGService.ask()` | `output["answer"]` | `output["selected_context"]` | faithfulness, context_precision, non_llm_context_recall, factual_correctness(recall) |
| `agentic_rag` | `AgenticRAGService.ask()` | `answerable + unanswerable` | `output["sources"]`（原文 content 列表） | faithfulness, context_recall, factual_correctness(recall) |

指标说明：

| 指标 | 含义 | 适用模式 |
|---|---|---|
| `faithfulness` | 答案的 claims 是否被检索到的上下文支撑 | 两种模式 |
| `context_precision` | 检索到的上下文中与 reference 相关的比例 | 仅 RuntimeRAG |
| `non_llm_context_recall` | 黄金参考上下文实际被检索到的比例（无需 LLM） | 仅 RuntimeRAG |
| `context_recall` | 检索上下文是否覆盖了 reference answer 需要的信息（LLM） | 两种模式 |
| `factual_correctness(recall)` | 答案的事实声明是否覆盖了期望答案（替代 answer_relevancy） | 两种模式 |

> **为何 AgenticRAG 不含 context_precision？** Agentic RAG 中 source_pool 的 chunk 均为 LLM 主动引用，precision 天然接近 1.0，无区分度。
> **为何 answer_relevancy 被替换？** answer_relevancy 通过 answer 反推 question 测话题相关度，不测量事实正确性；factual_correctness 直接比较 answer 与 reference，更符合评估需求。

## Java Gateway 生产部署

KnowFlow 提供了一套基于 Java（Spring Cloud Gateway）的生产级网关方案，为 Python FastAPI 服务补齐路由、鉴权、限流、监控等横切能力。

**核心原则：Python 零改动。** 去掉 Java 层，`python -m uvicorn` 依然可以独立提供完整 RAG 服务。

### 架构

```text
浏览器 --HTTPS--> Nginx:443 --> Gateway:8080 --> FastAPI:8000
```

| 组件 | 职责 |
|------|------|
| Nginx | TLS 终止、前端静态资源、反向代理 |
| Spring Cloud Gateway | 路由转发、JWT 校验（Phase 2）、限流（Phase 2） |
| FastAPI | Python RAG 服务（完全不动） |

### 开发路线

```text
Phase 1 ✅  最简通路：Nginx + Gateway + FastAPI，SSE 透传
Phase 2 ✅  安全加固：PostgreSQL + Redis + JWT + 限流
Phase 3 ✅  可观测性：Prometheus + Grafana + Loki + Alloy 监控日志
Phase 4 ⬜  服务治理：RabbitMQ + Kubernetes（按需启动）
```

### Phase 1 快速启动

```bash
# 1. 生成自签证书（开发用）
openssl req -x509 -newkey rsa:4096 \
  -keyout certs/privkey.pem -out certs/fullchain.pem \
  -days 365 -nodes -subj "/CN=localhost"

# 2. 构建前端
cd frontend && npm install && npm run build && cd ..

# 3. 确保 .env 文件存在（含 LLM API key）
# CHATGPT_API_KEY=...
# CHATGPT_BASE_URL=...
# DEEPSEEK_API_KEY=...
# DEEPSEEK_BASE_URL=...

# 4. 一键启动
docker compose up -d --build

# 5. 验证
curl -k https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"你好"}'
# → 202 + request_id
```

### 独立运行（无 Java 层）

```bash
python -m uvicorn knowflow.main:app --host 0.0.0.0 --port 8000
curl http://localhost:8000/api/ask -d '{"question":"你好"}'
# → 202 + request_id（功能完全一致）
```

---

## 文档入口

- [PRD](docs/PRD.md)：产品定位、范围和验收标准
- [ARCHITECTURE](docs/ARCHITECTURE.md)：系统架构、模块划分和依赖方向
- [Spec Index](docs/specs/00_index.md)：模块级设计文档入口
- [Archived Implementation Plan](docs/archive/IMPLEMENTATION_PLAN_v1_MVP_COMPLETED.md)：v1 实施顺序、文件边界和验证记录
- [Agentic RAG 设计文档](docs/superpowers/specs/2026-06-30-agentic-rag-design.md)：迭代研究式 RAG 流水线优化设计
- [Agentic RAG 实施计划](docs/superpowers/plans/2026-06-30-agentic-rag.md)：详细实施步骤与测试清单
- [离线评估优化设计](docs/superpowers/specs/2026-06-30-offline-evaluation-design.md)：双模式评估体系与 factual_correctness 替换方案
- [Java Gateway 设计文档](docs/superpowers/specs/2026-06-20-java-gateway-design.md)：四阶段 Java 网关生产级部署方案
- [Java Gateway Phase 1 实施计划](docs/superpowers/plans/2026-06-21-java-gateway-phase1.md)：Phase 1 详细实施步骤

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
    superpowers/
      specs/2026-06-20-java-gateway-design.md
      plans/2026-06-21-java-gateway-phase1.md
  src/knowflow/
    agentic_rag/                   # Agentic RAG Pipeline
      __init__.py
      models.py                    # KnowFlowAgentState, FinalAnswer
      prompts.py                   # System prompt, format helpers
      knowledge_memory.py          # KnowledgeMemoryService
      tools.py                     # search_knowledge_base, write_answer
      middleware.py                # @dynamic_prompt inject_draft_memory
      service.py                   # AgenticRAGService
    evaluation/                    # 离线评估模块
      evaluators.py                # faithfulness, factual_correctness, context_*, _context_contents
      models.py                    # ExperimentTaskOutput, AgenticTaskOutput
      experiment.py                # rag_task, agentic_rag_task
  gateway/                        # Java Gateway 项目（Phase 1）
    pom.xml
    Dockerfile.gateway
    src/main/java/knowflow/gateway/
      GatewayApplication.java
    src/main/resources/
      application.yml
  knowledge_base/
    documents/
    documents.json
    ragas_dataset.csv
  scripts/
    generate_ragas_dataset.py
  storage/
  tests/
  Dockerfile.python               # Python 服务镜像
  docker-compose.yml              # 三服务编排
  nginx.conf                      # Nginx 反向代理
  certs/                          # SSL 证书
  .dockerignore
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

### knowflow-kb CLI

知识库管理命令行工具，入口为 `knowflow-kb`，所有命令均可通过 `--config` 指定配置文件（默认 `configs/config.yaml`）。

```bash
# 根据注册表构建或重建全部索引（向量 + BM25）
knowflow-kb init

# 注册并索引一个新文档
knowflow-kb add <markdown_path> \
  --title "文档标题" \
  --doc-type <policy|process|faq|api_reference|other> \
  --version "1.0" \
  [--status active|inactive]

# 重新索引已有文档
knowflow-kb update <source_path>

# 完全重建索引（等价于 init）
knowflow-kb rebuild

# 列出所有已注册文档
knowflow-kb list

# 查看单个文档详情
knowflow-kb show <source_path>
```

示例：

```bash
# 注册并索引员工手册
knowflow-kb add knowledge_base/documents/01_employee_handbook.md \
  --title "星环科技员工手册" \
  --doc-type policy \
  --version "v1.0"

# 列出所有已注册文档
knowflow-kb list

# 查看某个文档详情
knowflow-kb show knowledge_base/documents/01_employee_handbook.md
```

## Embedding 配置

`configs/config.yaml` 的 `embedding` 节点支持两种模式。

### 本地模型（默认）

```yaml
embedding:
  provider: local
  model: E:/E/projects/models/bge-large-zh-v1.5
  batch_size: 32
```

使用 `onnxruntime` + `transformers` 加载本地 ONNX 模型，无需 API key，无需网络。`batch_size` 控制每次推理的文本数量，默认 32。

本地 embedding 适配器位于 `src/knowflow/indexing/local_embedding.py`，继承 `llama_index.core.base.embeddings.base.BaseEmbedding`，与项目其他模块完全兼容。

### 远程 API

```yaml
embedding:
  provider: zhipuai              # 或 openai / embeddings（自定义）
  model: embedding-2              # 或 BAAI/bge-large-zh-v1.5
```

远程模式通过 `llama_index.embeddings.openai.OpenAIEmbedding` 调用兼容 OpenAI 接口的 embedding API。API key 和 base URL 由环境变量提供（例如 `ZHIPUAI_EMBEDDINGS_API_KEY` / `ZHIPUAI_EMBEDDINGS_BASE_URL`）。

切换模式后需重建索引：

```bash
knowflow-kb init
```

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

测试命令：

```bash
# 全部非外部服务测试
pytest -v

# Windows 用户目录临时目录无权限时，改用工作区临时目录
pytest -v --basetemp .test-tmp

# Phoenix / provider 依赖的 smoke tests（单独运行）
pytest tests/integration/test_phoenix_trace.py -v -m phoenix

# 前端测试
npm --prefix frontend test -- --run
npm --prefix frontend run build
npm --prefix frontend exec playwright test
```

## 存储边界

- `configs/`：后续实现阶段保存运行配置和 prompt，不得包含 secret。
- `knowledge_base/`：人工维护资产，进入版本控制。
- `storage/`：派生运行数据，不进入版本控制。
- `.env`：本地环境变量文件，不进入版本控制。

Phoenix 服务器负责存储 Trace、Span、Dataset、Experiment 和 Evaluator result。KnowFlow 本地不重复保存这些数据。
