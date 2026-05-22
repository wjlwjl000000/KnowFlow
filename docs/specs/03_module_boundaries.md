# 模块边界

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 v1 后端模块职责和边界。

## 当前决策

v1 后端模块链路：

```text
Document Loader
-> Chunker / Indexer
-> Retriever
-> Authority Ranker
-> Context Builder
-> Answer & Citation Generator
-> Trace Store
-> Ragas Evaluator
```

模块边界规则：

- 跨模块传递的数据必须使用 `04_data_structures.md` 定义的 Pydantic model。
- 模块边界不传递裸 `dict`，除非是刚从外部文件或 API 读取、尚未完成校验的原始输入。
- 原始输入必须在进入业务链路前转换并校验为对应 model。
- 模块内部可以使用临时结构，但不得把未校验结构传给下一个模块。
- 模块失败时必须返回或抛出可归类错误，不得用空结果伪装成功。错误分类和重试、兜底、熔断规则见 `12_error_handling.md`。

## 模块

Document Loader 读取 Markdown 文档和 `metadata/documents.json`，保留 `doc_id`、`version`、`effective_date`、`authority_level`、`access_roles`、`supersedes`、`superseded_by` 等元数据。

Document Loader 输出 `DocumentMetadata` 和 `Chunk` model。

Document Loader 必须校验文档替代关系：

- 替代关系只能来自 `metadata/documents.json` 的显式声明。
- 不得根据 `title`、`version`、`effective_date` 或 `tags` 自动推断替代关系。
- `supersedes` 和 `superseded_by` 必须双向一致。
- 如果双向关系不一致，应加载失败，不应自动补齐或静默修复。

Chunker / Indexer 将文档切分为可追踪 chunk，并构建关键词/向量索引。

Retriever 使用关键词与向量信号进行混合检索，输出 `RetrievalCandidate` model。

Authority Ranker 基于元数据进行排序和过滤：

- 通过 `access_roles` 做角色可见性过滤。
- 新版正式制度优先。
- FAQ 权威低于正式制度。
- 处理被新版替代的旧文档。

Authority Ranker 输出 `AuthorityRankingItem` model。

Context Builder 选择最终进入答案生成的 chunk，并构建 prompt context，同时记录 Trace 细节，输出 `SelectedChunk` 和 `ContextBuildingTrace` model。

Answer & Citation Generator 调用 LLM structured output，返回带引用答案。

Trace Store 持久化 Ask 和 Evaluate 的执行过程。写入前必须校验完整 `Trace` model。

Ragas Evaluator 将 KnowFlow 输出转换为 Ragas 可评估数据，并记录评估结果。写入前必须校验 `EvaluationRun` 和 `EvaluationCaseResult` model。

## 开放问题

- 具体存储和索引实现将在最终技术栈选型时确定。

## 变更记录

- 2026-05-22: 增加模块失败边界，要求错误按 `12_error_handling.md` 分类处理。
- 2026-05-22: 明确后端模块边界使用 Pydantic model，不传递未校验裸 dict。
- 2026-05-22: 明确 Document Loader 保留并校验 `supersedes` / `superseded_by` 双向版本关系。
- 2026-05-21: 初始化并确认模块边界。
