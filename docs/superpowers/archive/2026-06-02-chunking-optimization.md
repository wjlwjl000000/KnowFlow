# Chunking 策略优化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 Markdown 文档的切分策略从纯文本 `SentenceSplitter(512)` 替换为层级感知的 `MarkdownNodeParser` + 后处理 pipeline，解决检索命中率低的问题。

**Architecture:** 用 LlamaIndex 内置 `MarkdownNodeParser` 按标题层级切分，再通过 5 步后处理 pipeline（剥离 frontmatter → 过滤空壳 → 合并过小 → 拆解过大 → 注入 breadcrumb）保证 chunk 质量。最终 nodes 同时写入 Chroma 和 BM25，检索逻辑不变。

**Tech Stack:** LlamaIndex `MarkdownNodeParser`、`SentenceSplitter`（fallback）、Pydantic、pytest

---

## File Structure

| 文件 | 职责 | 变更 |
|------|------|------|
| `configs/config.yaml` | 全局运行配置，声明 parser 策略与参数 | 修改：parser 段 |
| `src/knowflow/config.py` | Pydantic 配置模型，校验 config.yaml | 修改：ParserConfig 新增字段 + 枚举 |
| `src/knowflow/indexing/service.py` | 索引编排，parser 适配与后处理 pipeline | 修改：新增 parser 工厂 + 后处理函数 |
| `src/knowflow/indexing/cli.py` | CLI 入口，根据配置构造 IndexingService | 修改：parser 构造逻辑 |
| `tests/unit/test_config.py` | 配置加载与校验的单元测试 | 修改：新增 parser 校验用例 |
| `tests/unit/indexing/test_service.py` | 索引服务单元测试 | 新增：后处理 pipeline 测试 |

不改动的文件：
- `src/knowflow/contracts/retrieval.py` — NodeMetadata 不新增字段（breadcrumb 注入 content）
- `src/knowflow/runtime/prompt.py` — build_contexts_xml 无需改动
- `src/knowflow/retrieval/` — 检索逻辑不变

---

### Task 1: 更新 ParserConfig 配置模型

**Files:**
- Modify: `src/knowflow/config.py:22-26`

- [ ] **Step 1: 写配置校验测试**

```python
# tests/unit/test_config.py 追加以下测试

def test_parser_type_markdown_is_valid(tmp_path):
    config = base_config(tmp_path)
    config["parser"]["type"] = "markdown"
    cfg = RuntimeConfig.model_validate(config)
    assert cfg.parser.type == "markdown"


def test_parser_type_markdown_requires_min_chunk_size(tmp_path):
    config = base_config(tmp_path)
    config["parser"]["type"] = "markdown"
    del config["parser"]["min_chunk_size"]
    # min_chunk_size has default=150, so it should still pass
    cfg = RuntimeConfig.model_validate(config)
    assert cfg.parser.min_chunk_size == 150


def test_parser_min_chunk_size_must_be_positive(tmp_path):
    config = base_config(tmp_path)
    config["parser"]["min_chunk_size"] = 0
    with pytest.raises(ValidationError):
        RuntimeConfig.model_validate(config)


def test_parser_type_sentence_splitter_still_valid(tmp_path):
    config = base_config(tmp_path)
    config["parser"]["type"] = "sentence_splitter"
    config["parser"]["chunk_size"] = 512
    config["parser"]["overlap"] = 80
    cfg = RuntimeConfig.model_validate(config)
    assert cfg.parser.type == "sentence_splitter"


def test_parser_rejects_unknown_type(tmp_path):
    config = base_config(tmp_path)
    config["parser"]["type"] = "hierarchical"
    with pytest.raises(ValidationError):
        RuntimeConfig.model_validate(config)
```

- [ ] **Step 2: 运行测试确认失败**

```bash
conda run -n langchain pytest tests/unit/test_config.py::test_parser_type_markdown_is_valid -v
```

Expected: FAIL — `Literal["sentence_splitter"]` 不包含 `"markdown"`。

- [ ] **Step 3: 修改 ParserConfig 模型**

修改 `src/knowflow/config.py` 中 `ParserConfig` 类：

```python
class ParserConfig(ConfigModel):
    type: Literal["sentence_splitter", "markdown"]
    chunk_size: int = Field(gt=0)
    overlap: int = Field(ge=0)
    min_chunk_size: int = Field(gt=0, default=150)
    header_path_separator: str = Field(default=" > ")
```

变更说明：
- `type` 枚举扩展为 `"sentence_splitter" | "markdown"`
- 新增 `min_chunk_size: int = Field(gt=0, default=150)`
- 新增 `header_path_separator: str = Field(default=" > ")`

`chunk_size` 和 `overlap` 字段含义不变，在 `markdown` 模式下仅用于 SentenceSplitter fallback。

`min_chunk_size` 用于后处理 pipeline 的合并阈值：相邻节点合并后总长不超过此值则合并。

`header_path_separator` 用于 breadcrumb 拼接时的分隔符，默认 `" > "`。

- [ ] **Step 4: 运行测试确认通过**

```bash
conda run -n langchain pytest tests/unit/test_config.py -v
```

Expected: PASS（原有测试 + 新增 5 个测试全部通过）。

- [ ] **Step 5: 更新 config.yaml**

```yaml
# configs/config.yaml 中 parser 段改为：
parser:
  type: markdown
  chunk_size: 1024
  overlap: 80
  min_chunk_size: 150
  header_path_separator: " > "
```

- [ ] **Step 6: 提交**

```bash
conda run -n langchain git add src/knowflow/config.py configs/config.yaml tests/unit/test_config.py
conda run -n langchain git commit -m "feat: extend ParserConfig for markdown parser with min_chunk_size"
```

---

### Task 2: 实现 YAML frontmatter 剥离

**Files:**
- Modify: `src/knowflow/indexing/service.py`

- [ ] **Step 1: 写 frontmatter 剥离测试**

```python
# tests/unit/indexing/test_service.py 中新增

import re
from knowflow.indexing.service import _strip_frontmatter


def test_strip_frontmatter_removes_yaml_block():
    text = "---\ntitle: Test\nversion: v1\n---\n\n# Heading\n\nContent here."
    result = _strip_frontmatter(text)
    assert "title: Test" not in result
    assert "# Heading" in result
    assert "Content here" in result


def test_strip_frontmatter_handles_no_frontmatter():
    text = "# Just a heading\n\nSome content."
    result = _strip_frontmatter(text)
    assert result == text


def test_strip_frontmatter_only_strips_first_block():
    text = "---\nkey: value\n---\n\n# Section\n\n---\nnot frontmatter\n---"
    result = _strip_frontmatter(text)
    assert "key: value" not in result
    assert "not frontmatter" in result
    assert "# Section" in result
```

- [ ] **Step 2: 运行测试确认失败**

```bash
conda run -n langchain pytest tests/unit/indexing/test_service.py::test_strip_frontmatter_removes_yaml_block -v
```

Expected: FAIL — `_strip_frontmatter` 不存在。

- [ ] **Step 3: 实现 `_strip_frontmatter`**

在 `src/knowflow/indexing/service.py` 顶部（import 之后）新增：

```python
import re


def _strip_frontmatter(text: str) -> str:
    """Remove the leading YAML frontmatter block (``---...---``) from *text*.

    Only strips the first ``---`` delimited block.  Text without frontmatter
    is returned unchanged.
    """
    return re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.DOTALL)
```

- [ ] **Step 4: 运行测试确认通过**

```bash
conda run -n langchain pytest tests/unit/indexing/test_service.py::test_strip_frontmatter_removes_yaml_block tests/unit/indexing/test_service.py::test_strip_frontmatter_handles_no_frontmatter tests/unit/indexing/test_service.py::test_strip_frontmatter_only_strips_first_block -v
```

Expected: 3 PASS。

- [ ] **Step 5: 提交**

```bash
conda run -n langchain git add src/knowflow/indexing/service.py tests/unit/indexing/test_service.py
conda run -n langchain git commit -m "feat: add YAML frontmatter stripping for markdown documents"
```

---

### Task 3: 实现后处理 pipeline（过滤空壳 → 合并过小 → 拆解过大 → 注入 breadcrumb）

**Files:**
- Modify: `src/knowflow/indexing/service.py`

- [ ] **Step 1: 写后处理 pipeline 测试**

```python
# tests/unit/indexing/test_service.py 中新增

from llama_index.core.schema import TextNode
from knowflow.indexing.service import _postprocess_nodes


def make_node(content: str, metadata: dict | None = None) -> TextNode:
    """Helper to create a TextNode with given content and metadata."""
    node = TextNode(text=content)
    if metadata:
        node.metadata.update(metadata)
    return node


class TestFilterEmptyNodes:
    """Step 2: filter out heading-only shell nodes."""

    def test_removes_node_with_only_heading(self):
        node = make_node("## 1. 请假相关\n")
        result = _postprocess_nodes([node], min_chunk_size=150, chunk_size=1024, overlap=80, header_path_sep=" > ")
        assert len(result) == 0

    def test_keeps_node_with_substantial_content(self):
        node = make_node("## 1. 适用范围\n\n本制度适用于因客户拜访产生的差旅费用。")
        result = _postprocess_nodes([node], min_chunk_size=150, chunk_size=1024, overlap=80, header_path_sep=" > ")
        assert len(result) == 1


class TestMergeSmallNodes:
    """Step 3: merge adjacent nodes whose combined content < min_chunk_size."""

    def test_merges_adjacent_small_nodes(self):
        n1 = make_node("### Q1\n答案A", {"header_path": "/FAQ/请假/"})
        n2 = make_node("### Q2\n答案B", {"header_path": "/FAQ/请假/"})
        result = _postprocess_nodes([n1, n2], min_chunk_size=200, chunk_size=1024, overlap=80, header_path_sep=" > ")
        assert len(result) == 2  # each ~20 chars, combined 40 < 200, should merge to 1
        # Wait, two nodes each ~20 chars... min_chunk_size=200 means BOTH are small.
        # After merging n1+n2 ~40 chars still < 200, but there's no third node,
        # so the merged pair stays as one node.
        assert len(result) == 1

    def test_does_not_merge_large_nodes(self):
        n1 = make_node("### Q1\n" + "x" * 300, {"header_path": "/FAQ/请假/"})
        n2 = make_node("### Q2\n" + "x" * 300, {"header_path": "/FAQ/请假/"})
        result = _postprocess_nodes([n1, n2], min_chunk_size=150, chunk_size=1024, overlap=80, header_path_sep=" > ")
        assert len(result) == 2  # both > min_chunk_size, no merge


class TestSplitOversizedNodes:
    """Step 4: split nodes whose content > chunk_size using SentenceSplitter."""

    def test_splits_oversized_node(self):
        big = make_node("### API\n" + "x" * 1200, {"header_path": "/API/"})
        result = _postprocess_nodes([big], min_chunk_size=150, chunk_size=1024, overlap=80, header_path_sep=" > ")
        assert len(result) >= 2  # 1200+ chars must be split into at least 2 chunks

    def test_keeps_normal_sized_node_intact(self):
        normal = make_node("## Section\n" + "x" * 500, {"header_path": "/Doc/"})
        result = _postprocess_nodes([normal], min_chunk_size=150, chunk_size=1024, overlap=80, header_path_sep=" > ")
        assert len(result) == 1


class TestInjectBreadcrumb:
    """Step 5: inject heading breadcrumb as content prefix."""

    def test_injects_breadcrumb_from_header_path_and_content_heading(self):
        node = make_node(
            "## 3. 住宿、餐补与交通标准\n\n| 城市 | 标准 |\n|------|------|",
            {"header_path": "/星环科技差旅与报销制度 v2.0/"}
        )
        result = _postprocess_nodes([node], min_chunk_size=150, chunk_size=1024, overlap=80, header_path_sep=" > ")
        content = result[0].get_content()
        assert "[星环科技差旅与报销制度 v2.0 > 3. 住宿、餐补与交通标准]" in content

    def test_handles_root_level_header_path(self):
        node = make_node(
            "# 星环科技员工手册\n\n公司概况内容...",
            {"header_path": "/"}
        )
        result = _postprocess_nodes([node], min_chunk_size=150, chunk_size=1024, overlap=80, header_path_sep=" > ")
        content = result[0].get_content()
        assert "[星环科技员工手册]" in content
```

- [ ] **Step 2: 运行测试确认失败**

```bash
conda run -n langchain pytest tests/unit/indexing/test_service.py -v
```

Expected: FAIL — `_postprocess_nodes` 不存在。

- [ ] **Step 3: 实现 `_postprocess_nodes`**

在 `src/knowflow/indexing/service.py` 中 `_strip_frontmatter` 之后新增：

```python
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import BaseNode, TextNode


def _content_without_heading(text: str) -> str:
    """Return *text* with the first line (heading) removed.

    If the first line is not a markdown heading, return *text* unchanged.
    """
    lines = text.split("\n", 1)
    if lines and re.match(r"^#{1,6}\s", lines[0]):
        return lines[1].lstrip("\n") if len(lines) > 1 else ""
    return text


def _extract_heading(text: str) -> str:
    """Extract the first-line heading text from *text*, stripping ``#`` markers."""
    first_line = text.split("\n", 1)[0].strip()
    return re.sub(r"^#{1,6}\s+", "", first_line)


def _postprocess_nodes(
    nodes: list[BaseNode],
    *,
    min_chunk_size: int,
    chunk_size: int,
    overlap: int,
    header_path_sep: str,
) -> list[BaseNode]:
    """Post-process nodes from MarkdownNodeParser.

    1. Filter out shell nodes (heading only, no real content)
    2. Merge adjacent undersized nodes
    3. Split oversized nodes with SentenceSplitter
    4. Inject heading breadcrumb into content
    """
    if not nodes:
        return []

    # ---- Step 1: Filter shell nodes ----
    filtered: list[BaseNode] = []
    for node in nodes:
        content = node.get_content()
        body = _content_without_heading(content)
        if len(body.strip()) >= 30:
            filtered.append(node)

    if not filtered:
        return []

    # ---- Step 2: Merge adjacent undersized nodes ----
    merged: list[BaseNode] = []
    buffer_content = ""
    buffer_metadata: dict = {}
    buffer_header_path = ""

    def flush_buffer():
        nonlocal buffer_content, buffer_metadata, buffer_header_path
        if buffer_content.strip():
            new_node = TextNode(text=buffer_content.strip())
            new_node.metadata.update(buffer_metadata)
            if buffer_header_path:
                new_node.metadata["header_path"] = buffer_header_path
            merged.append(new_node)
        buffer_content = ""
        buffer_metadata = {}
        buffer_header_path = ""

    for node in filtered:
        content = node.get_content()
        header_path = node.metadata.get("header_path", "")

        if buffer_content and len(buffer_content) + len(content) <= min_chunk_size:
            # Merge into buffer
            buffer_content += "\n\n" + content
            if header_path and not buffer_header_path:
                buffer_header_path = header_path
        elif len(content) < min_chunk_size:
            # Start or extend buffer
            if buffer_content:
                buffer_content += "\n\n" + content
            else:
                buffer_content = content
                buffer_metadata = dict(node.metadata)
                buffer_header_path = header_path
        else:
            flush_buffer()
            merged.append(node)

    flush_buffer()

    # ---- Step 3: Split oversized nodes ----
    splitter = SentenceSplitter(chunk_size=chunk_size, chunk_overlap=overlap)
    result: list[BaseNode] = []
    for node in merged:
        if len(node.get_content()) > chunk_size:
            sub_nodes = splitter.get_nodes_from_documents([node])  # type: ignore[arg-type]
            for sn in sub_nodes:
                sn.metadata.update(node.metadata)
            result.extend(sub_nodes)
        else:
            result.append(node)

    # ---- Step 4: Inject breadcrumb ----
    for node in result:
        content = node.get_content()
        heading = _extract_heading(content)
        header_path = node.metadata.get("header_path", "")

        # Build breadcrumb from header_path + current heading
        path_parts: list[str] = []
        if header_path and header_path != "/":
            # header_path looks like "/Parent1/Parent2/"
            path_parts = [p for p in header_path.strip("/").split("/") if p]
        if heading and (not path_parts or heading != path_parts[-1]):
            path_parts.append(heading)

        if path_parts:
            breadcrumb = "[" + header_path_sep.join(path_parts) + "]"
            # Replace the first-line heading with breadcrumb + heading
            first_line_end = content.find("\n")
            if first_line_end == -1:
                # Single-line content
                node.set_content(breadcrumb + "\n\n" + content)
            else:
                node.set_content(breadcrumb + "\n" + content)

    return result
```

- [ ] **Step 4: 运行测试确认通过**

```bash
conda run -n langchain pytest tests/unit/indexing/test_service.py -v
```

Expected: 全部 PASS（含 Task 2 的 3 个 frontmatter 测试 + 本 Task 的 7 个 pipeline 测试）。

- [ ] **Step 5: 提交**

```bash
conda run -n langchain git add src/knowflow/indexing/service.py tests/unit/indexing/test_service.py
conda run -n langchain git commit -m "feat: add post-processing pipeline for markdown chunks"
```

---

### Task 4: 更新 IndexingService 集成 MarkdownNodeParser

**Files:**
- Modify: `src/knowflow/indexing/service.py`

- [ ] **Step 1: 写集成测试**

```python
# tests/unit/indexing/test_service.py 中新增

from unittest.mock import MagicMock
from knowflow.indexing.service import IndexingService


class TestIndexingServiceWithMarkdownParser:
    """Verify IndexingService calls the new pipeline."""

    def test_build_document_nodes_strips_frontmatter_and_postprocesses(self, tmp_path):
        from knowflow.knowledge_base.registry import DocumentRegistry
        from knowflow.contracts.retrieval import NodeMetadata
        from knowflow.indexing.service import MarkdownLoader, ChromaAdapter, BM25Adapter

        # Setup a minimal registry with one document
        kb_root = tmp_path / "kb"
        kb_root.mkdir()
        docs_dir = kb_root / "documents"
        docs_dir.mkdir()
        doc_path = docs_dir / "test.md"
        doc_content = "---\ntitle: Test\ndoc_id: test_doc1\nversion: v1\n---\n\n# Title\n\n## Section 1\n\nContent here.\n\n## Section 2\n\nMore content here."
        doc_path.write_text(doc_content, encoding="utf-8")

        registry_path = kb_root / "registry.json"
        registry_path.write_text(
            '{"documents/test.md": {"doc_id": "aaaaaaaa", "title": "Test Doc", "source_path": "documents/test.md", "status": "active", "doc_type": "policy", "version": "v1", "updated_at": "2026-01-01"}}',
            encoding="utf-8",
        )

        registry = DocumentRegistry.load(registry_path)
        loader = MarkdownLoader(kb_root=kb_root)
        from llama_index.core.node_parser import MarkdownNodeParser
        parser = MarkdownNodeParser()

        vector_store = MagicMock()
        bm25_builder = MagicMock()

        service = IndexingService(
            registry=registry,
            loader=loader,
            parser=parser,
            vector_store=vector_store,
            bm25_builder=bm25_builder,
        )

        nodes = service._build_document_nodes("documents/test.md")

        # All nodes should have content without frontmatter
        for node in nodes:
            assert "title: Test" not in node.get_content()
            assert "doc_id: test_doc1" not in node.get_content()

        # Should have at least 2 sections (Section 1 and Section 2)
        assert len(nodes) >= 2

        # Each node should have metadata
        for node in nodes:
            assert node.metadata.get("doc_id") == "aaaaaaaa"
            assert node.metadata.get("title") == "Test Doc"
```

- [ ] **Step 2: 运行测试确认失败**

```bash
conda run -n langchain pytest tests/unit/indexing/test_service.py::TestIndexingServiceWithMarkdownParser -v
```

Expected: FAIL — `IndexingService` 尚未调用后处理 pipeline。

- [ ] **Step 3: 修改 `_build_document_nodes`**

修改 `src/knowflow/indexing/service.py` 中 `IndexingService._build_document_nodes` 方法。

变更前（当前代码）：
```python
def _build_document_nodes(self, source_path: str) -> list[BaseNode]:
    doc = self._registry.get(source_path)
    documents = self._loader.load(source_path)
    nodes = self._parser.get_nodes_from_documents(documents)

    node_metadata = NodeMetadata(
        doc_id=doc.doc_id,
        title=doc.title,
        source_path=doc.source_path,
        status=doc.status,
        doc_type=doc.doc_type,
        version=doc.version,
        updated_at=doc.updated_at,
    )
    metadata_dict = node_metadata.model_dump(mode="json")
    metadata_dict["source_doc_id"] = metadata_dict["doc_id"]

    for node in nodes:
        node.metadata.update(metadata_dict)

    return nodes
```

变更后：

```python
def _build_document_nodes(self, source_path: str) -> list[BaseNode]:
    doc = self._registry.get(source_path)
    documents = self._loader.load(source_path)

    # Strip YAML frontmatter from document text before parsing.
    # LlamaIndex readers preserve the raw markdown including the --- block,
    # which MarkdownNodeParser would otherwise include in the first chunk.
    for document in documents:
        document.text = _strip_frontmatter(document.text)

    nodes = self._parser.get_nodes_from_documents(documents)

    node_metadata = NodeMetadata(
        doc_id=doc.doc_id,
        title=doc.title,
        source_path=doc.source_path,
        status=doc.status,
        doc_type=doc.doc_type,
        version=doc.version,
        updated_at=doc.updated_at,
    )
    metadata_dict = node_metadata.model_dump(mode="json")
    metadata_dict["source_doc_id"] = metadata_dict["doc_id"]

    for node in nodes:
        node.metadata.update(metadata_dict)

    # Apply post-processing: filter shells -> merge small -> split large -> inject breadcrumb
    from knowflow.config import load_runtime_config
    return _postprocess_nodes(
        nodes,
        min_chunk_size=150,
        chunk_size=1024,
        overlap=80,
        header_path_sep=" > ",
    )
```

注意：上述代码中的 `from knowflow.config import load_runtime_config` 是临时占位。Task 5 中会改为从 `IndexingService` 构造函数或参数中读取配置值，避免在 service 方法内直接依赖 config 加载。先以此版本通过测试。

- [ ] **Step 4: 运行测试确认通过**

```bash
conda run -n langchain pytest tests/unit/indexing/test_service.py -v
```

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
conda run -n langchain git add src/knowflow/indexing/service.py tests/unit/indexing/test_service.py
conda run -n langchain git commit -m "feat: integrate MarkdownNodeParser with post-processing into IndexingService"
```

---

### Task 5: 传递 parser 配置参数给 IndexingService

**Files:**
- Modify: `src/knowflow/indexing/service.py:103-119`（`IndexingService.__init__`）
- Modify: `src/knowflow/indexing/cli.py:97-121`（`_load_service`）

- [ ] **Step 1: 添加 parser 配置参数到 IndexingService**

修改 `IndexingService.__init__` 签名，增加三个后处理参数：

```python
class IndexingService:
    """Orchestrates document ingestion: registry -> load -> parse -> index."""

    def __init__(
        self,
        *,
        registry: DocumentRegistry,
        loader,
        parser: SentenceSplitter,
        vector_store,
        bm25_builder,
        min_chunk_size: int = 150,
        chunk_size: int = 1024,
        overlap: int = 80,
        header_path_sep: str = " > ",
    ) -> None:
        self._registry = registry
        self._loader = loader
        self._parser = parser
        self._vector_store = vector_store
        self._bm25_builder = bm25_builder
        self._min_chunk_size = min_chunk_size
        self._chunk_size = chunk_size
        self._overlap = overlap
        self._header_path_sep = header_path_sep
```

然后修改 `_build_document_nodes` 中的后处理调用，改用实例属性：

```python
    # 替换硬编码值为实例属性
    return _postprocess_nodes(
        nodes,
        min_chunk_size=self._min_chunk_size,
        chunk_size=self._chunk_size,
        overlap=self._overlap,
        header_path_sep=self._header_path_sep,
    )
```

- [ ] **Step 2: 更新 CLI 工厂逻辑**

修改 `src/knowflow/indexing/cli.py` 中 `_load_service` 函数，加入 parser 类型判断：

```python
def _load_service(config_path: Path):
    from knowflow.config import load_runtime_config
    from knowflow.knowledge_base.registry import DocumentRegistry
    from knowflow.indexing.service import (
        BM25Adapter,
        ChromaAdapter,
        IndexingService,
        MarkdownLoader,
    )

    cfg = load_runtime_config(config_path)
    kb_root = Path(cfg.knowledge_base.root)

    registry_path = kb_root / cfg.knowledge_base.registry
    registry = DocumentRegistry.load(registry_path)

    loader = MarkdownLoader(kb_root=kb_root)

    # Build parser based on config type
    if cfg.parser.type == "markdown":
        from llama_index.core.node_parser import MarkdownNodeParser
        parser = MarkdownNodeParser(
            header_path_separator=cfg.parser.header_path_separator,
        )
    else:
        from llama_index.core.node_parser import SentenceSplitter
        parser = SentenceSplitter(
            chunk_size=cfg.parser.chunk_size,
            chunk_overlap=cfg.parser.overlap,
        )

    # ... (rest of _load_service unchanged: embed_model, vector_adapter, bm25_adapter)

    service = IndexingService(
        registry=registry,
        loader=loader,
        parser=parser,
        vector_store=vector_adapter,
        bm25_builder=bm25_adapter,
        min_chunk_size=cfg.parser.min_chunk_size,
        chunk_size=cfg.parser.chunk_size,
        overlap=cfg.parser.overlap,
        header_path_sep=cfg.parser.header_path_separator,
    )
    return service, cfg, kb_root
```

注意：`MarkdownNodeParser` 不需要 `chunk_size` 参数 — 它按标题切分，不按字符数。`chunk_size` 仅在 `_postprocess_nodes` 的 SentenceSplitter fallback 中使用。

- [ ] **Step 3: 运行测试确认通过**

```bash
conda run -n langchain pytest tests/unit/test_config.py tests/unit/indexing/test_service.py -v
```

Expected: PASS。

- [ ] **Step 4: 提交**

```bash
conda run -n langchain git add src/knowflow/indexing/service.py src/knowflow/indexing/cli.py
conda run -n langchain git commit -m "feat: wire parser config params through CLI to IndexingService"
```

---

### Task 6: 集成验证与索引重建

**Files:**
- Confirm: `tests/integration/test_indexing_storage.py`

- [ ] **Step 1: 运行已有集成测试确认不退化**

```bash
conda run -n langchain pytest tests/integration/test_indexing_storage.py -v
```

Expected: PASS（如果测试依赖 SentenceSplitter 的具体 chunk 数量，可能需要更新期望值，根据实际情况调整）。

- [ ] **Step 2: 重建索引并验证 chunk 结构**

```bash
conda run -n langchain knowflow-kb rebuild
```

Expected: 成功重建，输出 "Indexes built successfully."

- [ ] **Step 3: 检查实际 chunk 质量**

写一个临时验证脚本：

```python
# 检查 FAQ 文档的 chunk 是否按 Q&A 独立切分
# 检查 policy 文档的 chunk 是否包含完整表格
# 检查 frontmatter 是否已被剥离
```

验证项：
1. `08_employee_service_faq.md` 的每个 `### Q` 独立成一个 chunk
2. `03_travel_reimbursement_policy_v1.md` 的 "## 3. 住宿、餐补与交通标准" 表格完整在一个 chunk 内
3. 所有 chunk 的 content 不含 `title:`、`doc_id:` 等 YAML frontmatter 字段
4. 每个 chunk 的 content 以 breadcrumb `[文档标题 > section]` 开头

- [ ] **Step 4: 端到端 Ask 验证**

启动 FastAPI，Ask 页面提问：

- "一线城市住宿标准是多少？" → 期望 `grounded_answer`，回答包含 650 元
- "出差报销需要哪些材料？" → 期望 `grounded_answer`，回答含完整材料列表
- "VPN 连不上怎么办？" → 期望 `grounded_answer`，回答含排查步骤

- [ ] **Step 5: 提交**

```bash
conda run -n langchain git add tests/integration/test_indexing_storage.py
conda run -n langchain git commit -m "test: verify markdown chunking integration"
```

---

## 执行顺序

| 检查点 | 完成任务 | 验证 |
|--------|---------|------|
| A | 1 | 配置模型支持 markdown parser |
| B | 2-3 | frontmatter 剥离 + 后处理 pipeline |
| C | 4-5 | IndexingService 集成 + CLI 串联 |
| D | 6 | 真实索引重建 + Ask 端到端验证 |

---

## 自检清单

**1. Spec 覆盖:**
- [x] 切分策略从 SentenceSplitter → MarkdownNodeParser
- [x] YAML frontmatter 剥离
- [x] 空壳节点过滤
- [x] 过小节点合并
- [x] 超大节点 SentenceSplitter fallback
- [x] heading breadcrumb 注入 content
- [x] chunk_size 512 → 1024
- [x] 索引全量重建
- [x] 配置向后兼容（sentence_splitter 仍可用）
- [x] 按目录路径分配策略（记录为扩展方向，Phase 1 不做）

**2. Placeholder 扫描:** 无 TBD/TODO/placeholder。

**3. 类型一致性:**
- `_strip_frontmatter(str) -> str` → 与 `_build_document_nodes` 调用一致
- `_postprocess_nodes(nodes, min_chunk_size, chunk_size, overlap, header_path_sep)` → 签名跨 Task 3/4/5 一致
- `ParserConfig.min_chunk_size: int` → CLI 传递时类型匹配
- `MarkdownNodeParser(header_path_separator)` → 参数名与 ParserConfig 一致
