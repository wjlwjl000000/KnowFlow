# Chunking 策略优化方案

Status: Draft
Created: 2026-06-02
Owner: KnowFlow

## 1. 问题诊断

### 1.1 现象

大部分情况下 retriever 检索不到目标 chunk，导致 LLM 无法基于上下文生成答案，频繁返回 `partial_evidence`。

### 1.2 根因：`SentenceSplitter(512)` + 纯文本切割 + Markdown 文档不匹配

| 问题 | 影响 | 受影响的文档 |
|------|------|-------------|
| YAML frontmatter 污染 content | embedding 空间被元数据噪音干扰 | 全部 8 篇 |
| Markdown 表格被横切 | table row 的关键词与 value 分散在两个 chunk，检索时无法精准匹配 | 03/04/05/01（含表格的政策文档） |
| FAQ Q&A 对被合并 | 2-5 个不同问题的 Q&A 挤在同一 chunk，关键词混合、语义稀释 | 08_employee_service_faq.md |
| 标题层级丢失 | LLM 收到的 chunk 无法判断属于文档的哪个 section | 全部 8 篇 |
| chunk_size=512 偏小 | 完整 section（标题+表格+说明）约 400-600 字符，512 频繁导致截断 | 全部 8 篇 |

### 1.3 数据结构证据

实测所有文档按 `##` 切分后的 section 大小（字符数，已剥离 frontmatter）：

```text
01_employee_handbook.md:    90~332  (7 H2 sections)
03_travel_v1.md:            76~251  (7 H2 sections)
05_it_ticket.md:            96~480  (6 H2 sections)
07_internal_api_tool_docs.md:
    ##4 "工具定义" = 1369 字符 ← ⚠️ 含 7 个 H3 subsection，必须二级切割
08_employee_service_faq.md:
    每个 ## 含 3-5 个独立 Q&A，313~434 字符 ← ⚠️ Q&A 混合，必须 H3 切割
```

结论：**6/8 的文档按 `##` 切分后 section 大小在 76~480 字符之间，1024 足够容纳。2 篇需要 H3 二级切割。**

## 2. 方案设计

### 2.1 核心思路

```text
MarkdownNodeParser（层级切分）
  → 剥离 YAML frontmatter（loader 层）
  → 后处理 pipeline：
      1. 过滤空壳节点（content 不足 min_chunk_size 的纯标题节点）
      2. 合并相邻过小节点（< min_chunk_size）
      3. 对超大节点（> chunk_size）用 SentenceSplitter 二级切分
  → 注入 heading breadcrumb 到 content 前缀
```

### 2.2 为什么选 `MarkdownNodeParser`

LlamaIndex 内置的 `MarkdownNodeParser` 已经做好：

- **任意层级标题识别**（`#`/`##`/`###`/…），遇到新标题即切分
- **`header_path` metadata** — 自动追踪祖先 heading 路径，如 `/星环科技员工服务 FAQ/2. 差旅与报销相关/`
- **代码块保护** — 不误切 ``` 代码块内的 `#`
- **当前 heading 写入 content 首行** — chunk 内容自带 section 标题

不需要重写这些逻辑。

### 2.3 后处理 Pipeline

```
MarkdownNodeParser 输出 raw nodes
        │
        ▼
[Step 0] 剥离 YAML frontmatter（loader 层，在 parser 之前执行）
        │
        ▼
[Step 1] 过滤空壳节点
         条件：content 去掉首行 heading 后剩余文本 < 30 字符
         例如："## 1. 请假相关"（无实质内容）
        │
        ▼
[Step 2] 拆分超大节点
         条件：节点 content > chunk_size (1024)
         工具：SentenceSplitter(chunk_size, overlap)
         保留原 node metadata（doc_id、title 等）
         
         注意：不做相邻节点合并。MarkdownNodeParser 按 H2/H3 标题层级
         切分后的每个节点是独立语义单元（特别是 FAQ 的 ### Q&A 对），
         合并会破坏层级切分的价值。FAQ 单个 Q&A 的 85-200 字符对
         embedding 模型已足够，语义聚焦的短 chunk 优于混合长 chunk。
        │
        ▼
[Step 3] 注入 heading breadcrumb
         从 metadata["header_path"] + content 首行 heading 拼接：
         "[文档标题 > H2 section > H3 section]"
         注入到 content 最前面
        │
        ▼
     最终 nodes → Chroma + BM25
```

**设计决策：H3 切分优先于尺寸调整。** MarkdownNodeParser 遇到任何标题层级都会切分（包括 H3）。H3 节点之间不合并 — 每个 Q&A 是独立语义原子，合并会导致关键词混合、语义稀释。尺寸调整仅对单个节点进行（过大则用 SentenceSplitter 拆）。

### 2.4 heading breadcrumb 格式

```text
[星环科技差旅与报销制度 v2.0 > 3. 住宿、餐补与交通标准]

（原始 chunk 内容...）
```

为什么注入 content 而非 metadata：
- `NodeMetadata` 当前 `extra="forbid"`，新增字段需改 contract
- content 中的 breadcrumb 直接进入 embedding，参与检索
- LLM 在 `<context>` 中直接看到结构上下文，无需 prompt 改动

## 3. 配置变更

### 3.1 config.yaml

```yaml
# 变更前
parser:
  type: sentence_splitter
  chunk_size: 512
  overlap: 80

# 变更后
parser:
  type: markdown              # 新增 parser 类型
  chunk_size: 1024             # 上调，仅用于 SentenceSplitter fallback
  overlap: 80                  # 仅用于 SentenceSplitter fallback
  min_chunk_size: 150          # 新增：合并阈值
```

### 3.2 ParserConfig 模型变更

```python
class ParserConfig(ConfigModel):
    type: Literal["sentence_splitter", "markdown"]  # 扩展枚举
    chunk_size: int = Field(gt=0)
    overlap: int = Field(ge=0)
    min_chunk_size: int = Field(gt=0, default=150)  # 新增字段
    header_path_separator: str = Field(default=" > ")  # 新增：breadcrumb 分隔符
```

## 4. 文件变更清单

| 文件 | 变更类型 | 说明 |
|------|----------|------|
| `configs/config.yaml` | 修改 | parser 配置更新 |
| `src/knowflow/config.py` | 修改 | `ParserConfig` 新增字段 + 枚举扩展 |
| `src/knowflow/indexing/service.py` | 修改 | 新增 `MarkdownNodeParser` 适配逻辑 + 后处理 pipeline |
| `src/knowflow/indexing/cli.py` | 修改 | parser 工厂逻辑，根据 `type` 选择 parser |
| `tests/unit/test_config.py` | 修改 | 新增 parser 配置校验测试 |
| `tests/unit/indexing/test_service.py` | 确认 | 验证后处理 pipeline 行为 |
| `tests/integration/test_indexing_storage.py` | 确认 | 验证真实 Chroma/BM25 落盘 |

不涉及变更：
- `src/knowflow/contracts/retrieval.py` — NodeMetadata 不新增字段（breadcrumb 仅注入 content）
- `src/knowflow/runtime/prompt.py` — build_contexts_xml 无需改动
- `src/knowflow/retrieval/` — 检索逻辑不变
- `frontend/` — 前端无影响

## 5. 索引重建注意事项

parser 类型和 chunk_size 变化属于 spec `04_indexing.md` 定义的"必须全量重建"场景。用户需要执行：

```bash
knowflow-kb rebuild
```

Chroma 全量重建 + BM25 全量重建。

## 6. 实施步骤与验证

### Step 1: 更新配置模型
- 修改 `ParserConfig`，扩展 `type` 枚举，新增 `min_chunk_size`、`header_path_separator`
- 更新 `configs/config.yaml`
- 验证：`pytest tests/unit/test_config.py -v`

### Step 2: 实现 MarkdownNodeParser 适配 + 后处理 pipeline
- 在 `indexing/service.py` 中新增：
  - `_strip_frontmatter()` — 剥离 YAML frontmatter
  - `_postprocess_nodes()` — 过滤空壳 → 合并过小 → 拆解过大 → 注入 breadcrumb
- 验证：`pytest tests/unit/indexing/test_service.py -v`

### Step 3: 更新 CLI 工厂逻辑
- `cli.py` 中根据 `config.parser.type` 选择 `MarkdownNodeParser` 或 `SentenceSplitter`
- 验证：`knowflow-kb rebuild` 成功执行

### Step 4: 集成验证
- 准备一个含表格的 policy 文档，验证 chunk 不再横切表格
- 准备 FAQ 文档，验证每个 Q&A 独立成 chunk
- 验证 breadcrumb 正确注入
- 验证：`pytest tests/integration/test_indexing_storage.py -v`

### Step 5: 端到端验证
- `knowflow-kb rebuild` 重建全部索引
- Ask 页面提问：
  - "一线城市住宿标准是多少？" → 期望 grounded_answer + 正确 650 元
  - "出差报销需要哪些材料？" → 期望 grounded_answer + 完整材料列表
  - "VPN 连不上怎么办？" → 期望 grounded_answer + 排查步骤
- Phoenix trace 确认 retrieval candidate 质量提升

## 7. 预期效果

| 指标 | 优化前 | 优化后 |
|------|--------|--------|
| FAQ 问答对精准检索 | Q&A 混合在 1 个 chunk | 每个 Q&A 独立 chunk |
| 表格数据完整性 | 表格被横切到 2 个 chunk | 完整表格在 1 个 chunk |
| chunk 语义自包含 | 无层级上下文 | content 带 breadcrumb |
| YAML 噪音 | frontmatter 混入 embedding | 干净剥离 |
| grounded_answer 命中率 | 低（用户观察） | 预期显著提升 |

## 8. 扩展方向：按目录路径分配切分策略

当前方案使用全局统一的 parser 配置。当知识库规模增长、文档结构多样化后，不同目录下的文档可能需要不同的切分策略。例如：

| 目录 | 文档特征 | 可能的策略需求 |
|------|---------|---------------|
| `documents/policies/` | 正式制度，仅含 ##，含表格 | MarkdownNodeParser, chunk_size=1024 |
| `documents/faq/` | FAQ，含 ### Q&A 对，每条较短 | MarkdownNodeParser, chunk_size=512, min_chunk_size=100 |
| `documents/api/` | API 文档，含代码块，### 已足够 | MarkdownNodeParser，关闭 SentenceSplitter fallback |
| `documents/guides/` | 纯文本流程指南，无 Markdown 标题 | SentenceSplitter，不切标题 |

实现方式：在 `config.yaml` 中配置目录路径与 parser 参数的映射。索引构建时，根据文档所在目录匹配对应策略。维护人员只需将文档放入合适的目录，索引系统自动选择策略，无需在 CLI 或 UI 上额外配置。

Phase 1 不做此扩展，先验证全局 `MarkdownNodeParser` 的效果。当前所有文档统一放在 `documents/` 根目录，迁移到子目录后可激活此功能。

## 9. 风险与回滚

- **风险**：H3 切分后个别 FAQ 问答过短（~85 字符），embedding 质量下降
  - **缓解**：min_chunk_size=150 合并过短相邻节点
- **风险**：MarkdownNodeParser 对无标题文档退化为整篇单 node
  - **缓解**：Step 4 的 SentenceSplitter fallback 自动处理
- **回滚**：`config.yaml` 中 `parser.type` 改回 `sentence_splitter`，`knowflow-kb rebuild`
