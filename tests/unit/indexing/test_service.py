from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from knowflow.indexing.service import (
    IndexingService,
    _postprocess_nodes,
    _strip_frontmatter,
)
from llama_index.core.schema import TextNode
from knowflow.knowledge_base.models import RegisteredDocument
from knowflow.knowledge_base.registry import DocumentRegistry


# ---------------------------------------------------------------------------
# Frontmatter stripping
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Fake collaborators
# ---------------------------------------------------------------------------


@dataclass
class FakeDocument:
    text: str
    metadata: dict = field(default_factory=dict)

    def get_content(self) -> str:
        return self.text

    def set_content(self, value: str) -> None:
        self.text = value


@dataclass
class FakeNode:
    text: str
    metadata: dict = field(default_factory=dict)

    def get_content(self) -> str:
        return self.text


class FakeLoader:
    def __init__(self) -> None:
        self.loaded_paths: list[str] = []

    def load(self, path: str) -> list[FakeDocument]:
        self.loaded_paths.append(path)
        return [FakeDocument(text=f"content of {path}")]


class FakeParser:
    def get_nodes_from_documents(
        self, documents: list[FakeDocument]
    ) -> list[FakeNode]:
        return [
            FakeNode(text=doc.text, metadata=dict(doc.metadata))
            for doc in documents
        ]


class FakeVectorStore:
    def __init__(self) -> None:
        self.deleted_doc_ids: list[str] = []
        self._nodes: list[FakeNode] = []

    def rebuild(self, nodes: list[FakeNode]) -> None:
        self._nodes = list(nodes)

    def add(self, nodes: list[FakeNode]) -> None:
        self._nodes.extend(nodes)

    def delete_by_doc_id(self, doc_id: str) -> None:
        self.deleted_doc_ids.append(doc_id)


class FakeBM25Builder:
    def __init__(self) -> None:
        self.last_node_doc_ids: set[str] = set()

    def rebuild_and_persist(self, nodes: list[FakeNode]) -> None:
        self.last_node_doc_ids = {n.metadata["doc_id"] for n in nodes}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_document(
    *,
    source_path: str = "documents/active.md",
    doc_id: str = "aaaaaaaa",
    title: str = "Active Doc",
    status: str = "active",
    doc_type: str = "policy",
    version: str = "v1.0",
    updated_at: date | None = None,
) -> RegisteredDocument:
    if updated_at is None:
        updated_at = date.today()
    return RegisteredDocument(
        doc_id=doc_id,
        title=title,
        status=status,
        doc_type=doc_type,
        version=version,
        updated_at=updated_at,
        source_path=source_path,
    )


def _make_registry(
    *documents: RegisteredDocument,
    registry_path: str | None = None,
) -> DocumentRegistry:
    if registry_path is None:
        registry_path = "knowledge_base/documents.json"
    docs_dict = {doc.source_path: doc for doc in documents}
    return DocumentRegistry(Path(registry_path), docs_dict)


@pytest.fixture
def active_doc() -> RegisteredDocument:
    return _make_document(
        source_path="documents/active.md",
        doc_id="aaaaaaaa",
        title="Active Doc",
        status="active",
    )


@pytest.fixture
def inactive_doc() -> RegisteredDocument:
    return _make_document(
        source_path="documents/inactive.md",
        doc_id="bbbbbbbb",
        title="Inactive Doc",
        status="inactive",
    )


@pytest.fixture
def indexing_service(active_doc, inactive_doc) -> IndexingService:
    registry = _make_registry(active_doc, inactive_doc)
    loader = FakeLoader()
    parser = FakeParser()
    vector_store = FakeVectorStore()
    bm25_builder = FakeBM25Builder()

    service = IndexingService(
        registry=registry,
        loader=loader,
        parser=parser,
        vector_store=vector_store,
        bm25_builder=bm25_builder,
    )
    # Expose fakes for assertions
    service._loader = loader
    service._parser = parser
    service._vector_store = vector_store
    service._bm25_builder = bm25_builder
    return service


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestIndexingServiceInit:
    def test_init_indexes_active_and_inactive_documents(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.init()

        assert indexing_service._loader.loaded_paths == [
            "documents/active.md",
            "documents/inactive.md",
        ]

    def test_init_rebuilds_vector_store_with_all_nodes(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.init()

        # 2 documents * 1 node each = 2 nodes total
        assert len(indexing_service._vector_store._nodes) == 2

    def test_init_rebuilds_bm25_with_all_doc_ids(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.init()

        assert indexing_service._bm25_builder.last_node_doc_ids == {
            "aaaaaaaa",
            "bbbbbbbb",
        }


class TestIndexingServiceAdd:
    def test_add_indexes_single_document(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.add("documents/active.md")

        # add() loads the target doc for Chroma, then all docs for BM25 rebuild
        unique_paths = set(indexing_service._loader.loaded_paths)
        assert unique_paths == {"documents/active.md", "documents/inactive.md"}

    def test_add_inserts_nodes_into_vector_store(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.add("documents/active.md")

        assert len(indexing_service._vector_store._nodes) == 1

    def test_add_rebuilds_full_bm25(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.add("documents/active.md")

        # BM25 is rebuilt from ALL documents
        assert indexing_service._bm25_builder.last_node_doc_ids == {
            "aaaaaaaa",
            "bbbbbbbb",
        }


class TestIndexingServiceUpdate:
    def test_update_replaces_only_chroma_document_and_rebuilds_full_bm25(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.update("documents/active.md")

        # Chroma: old document deleted by doc_id
        assert indexing_service._vector_store.deleted_doc_ids == ["aaaaaaaa"]

        # BM25: rebuilt from all documents
        assert indexing_service._bm25_builder.last_node_doc_ids == {
            "aaaaaaaa",
            "bbbbbbbb",
        }

    def test_update_adds_new_nodes_to_vector_store(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.update("documents/active.md")

        # After delete + add, vector store has 1 node (from the updated doc)
        assert len(indexing_service._vector_store._nodes) == 1


class TestIndexingServiceRebuild:
    def test_rebuild_calls_init(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.rebuild()

        assert indexing_service._loader.loaded_paths == [
            "documents/active.md",
            "documents/inactive.md",
        ]
        assert indexing_service._bm25_builder.last_node_doc_ids == {
            "aaaaaaaa",
            "bbbbbbbb",
        }


class TestNodeMetadataOnBuild:
    def test_nodes_carry_required_metadata_fields(
        self, indexing_service: IndexingService
    ) -> None:
        indexing_service.init()

        required_fields = {
            "doc_id",
            "title",
            "source_path",
            "status",
            "doc_type",
            "version",
            "updated_at",
            "source_doc_id",  # parallel key for Chroma where-filtering
        }
        nodes = indexing_service._vector_store._nodes
        for node in nodes:
            assert set(node.metadata.keys()) == required_fields


# ---------------------------------------------------------------------------
# Post-processing pipeline tests
# ---------------------------------------------------------------------------


def make_node(content: str, metadata: dict | None = None) -> TextNode:
    """Helper to create a TextNode with given content and metadata."""
    node = TextNode(text=content)
    if metadata:
        node.metadata.update(metadata)
    return node


class TestFilterEmptyNodes:
    """Step 1: filter out heading-only shell nodes."""

    def test_removes_node_with_only_heading(self):
        node = make_node("## 1. 请假相关\n")
        result = _postprocess_nodes(
            [node], min_chunk_size=150, chunk_size=1024, overlap=80,
            header_path_sep=" > ",
        )
        assert len(result) == 0

    def test_keeps_node_with_substantial_content(self):
        node = make_node(
            "## 1. 适用范围\n\n"
            "本制度适用于因客户拜访产生的差旅费用。"
            "全体员工须在出差结束后五个工作日内完成报销申请。"
        )
        result = _postprocess_nodes(
            [node], min_chunk_size=150, chunk_size=1024, overlap=80,
            header_path_sep=" > ",
        )
        assert len(result) == 1


class TestMergeSmallNodes:
    """Step 2: merge adjacent nodes whose combined content < min_chunk_size."""

    def test_merges_adjacent_small_nodes(self):
        n1 = make_node(
            "### Q1\n"
            "请假需要提前几天提交申请，并经直属上级审批通过后方可休假，"
            "紧急情况可事后补交说明。",
            {"header_path": "/FAQ/请假/"},
        )
        n2 = make_node(
            "### Q2\n"
            "出差报销需附上所有发票原件及出差行程说明单，缺一不可，"
            "电子发票需打印并注明用途。",
            {"header_path": "/FAQ/请假/"},
        )
        result = _postprocess_nodes(
            [n1, n2], min_chunk_size=200, chunk_size=1024, overlap=80,
            header_path_sep=" > ",
        )
        # Each node is small (< 200), merge them into 1
        assert len(result) == 1

    def test_does_not_merge_large_nodes(self):
        n1 = make_node("### Q1\n" + "x" * 300, {"header_path": "/FAQ/请假/"})
        n2 = make_node("### Q2\n" + "x" * 300, {"header_path": "/FAQ/请假/"})
        result = _postprocess_nodes(
            [n1, n2], min_chunk_size=150, chunk_size=1024, overlap=80,
            header_path_sep=" > ",
        )
        assert len(result) == 2  # both > min_chunk_size, no merge


class TestSplitOversizedNodes:
    """Step 3: split nodes whose content > chunk_size using SentenceSplitter."""

    def test_splits_oversized_node(self):
        # SentenceSplitter.chunk_size is in tokens, not characters.
        # "This is sentence N. " is ~5 tokens; 300 reps ~= 1500 tokens.
        body = "".join(f"This is sentence {i}. " for i in range(300))
        big = make_node("### API\n" + body, {"header_path": "/API/"})
        result = _postprocess_nodes(
            [big], min_chunk_size=150, chunk_size=1024, overlap=80,
            header_path_sep=" > ",
        )
        assert len(result) >= 2  # ~1500 tokens must be split into at least 2 chunks

    def test_keeps_normal_sized_node_intact(self):
        normal = make_node("## Section\n" + "x" * 500, {"header_path": "/Doc/"})
        result = _postprocess_nodes(
            [normal], min_chunk_size=150, chunk_size=1024, overlap=80,
            header_path_sep=" > ",
        )
        assert len(result) == 1


class TestInjectBreadcrumb:
    """Step 4: inject heading breadcrumb as content prefix."""

    def test_injects_breadcrumb_from_header_path_and_content_heading(self):
        node = make_node(
            "## 3. 住宿、餐补与交通标准\n\n"
            "| 城市 | 标准 |\n|------|------|\n"
            "| 北京 | 500元/天 |\n| 上海 | 500元/天 |\n"
            "| 广州 | 450元/天 |\n| 深圳 | 450元/天 |",
            {"header_path": "/星环科技差旅与报销制度 v2.0/"},
        )
        result = _postprocess_nodes(
            [node], min_chunk_size=150, chunk_size=1024, overlap=80,
            header_path_sep=" > ",
        )
        content = result[0].get_content()
        assert (
            "[星环科技差旅与报销制度 v2.0 > 3. 住宿、餐补与交通标准]"
            in content
        )

    def test_handles_root_level_header_path(self):
        node = make_node(
            "# 星环科技员工手册\n\n"
            "公司概况：星环科技成立于2018年，专注于企业级数据智能平台研发。"
            "公司总部位于北京，在上海、深圳、成都设有分支机构。",
            {"header_path": "/"},
        )
        result = _postprocess_nodes(
            [node], min_chunk_size=150, chunk_size=1024, overlap=80,
            header_path_sep=" > ",
        )
        content = result[0].get_content()
        assert "[星环科技员工手册]" in content


# ---------------------------------------------------------------------------
# Integration: _build_document_nodes with frontmatter stripping + post-processing
# ---------------------------------------------------------------------------


class TestBuildDocumentNodesIntegration:
    """Verify _build_document_nodes integrates frontmatter stripping and post-processing."""

    def test_build_document_nodes_strips_frontmatter(self, tmp_path):
        from knowflow.indexing.service import MarkdownLoader

        # Setup a minimal registry with one document
        kb_root = tmp_path / "kb"
        kb_root.mkdir()
        docs_dir = kb_root / "documents"
        docs_dir.mkdir()
        doc_path = docs_dir / "test.md"
        doc_path.write_text(
            "---\ntitle: Test\nversion: v1\n---\n\n# Title\n\n## Section 1\n\n"
            "Policy content that describes rules and regulations for this section. "
            "All employees must follow these guidelines when submitting requests.\n\n"
            "## Section 2\n\n"
            "Additional policy content covering edge cases and exceptions to the rules. "
            "Refer to the main handbook for further details on compliance.",
            encoding="utf-8",
        )

        registry_path = kb_root / "registry.json"
        registry_path.write_text(
            '{"documents/test.md": {"doc_id": "aaaaaaaa", "title": "Test Doc", "status": "active", "doc_type": "policy", "version": "v1", "updated_at": "2026-01-01"}}',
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

        # Verify no frontmatter remains in any node content
        for node in nodes:
            assert "title: Test" not in node.get_content()

        # Should produce at least 2 nodes (Section 1 and Section 2)
        assert len(nodes) >= 2

        # Each node should carry document metadata
        for node in nodes:
            assert node.metadata.get("doc_id") == "aaaaaaaa"
