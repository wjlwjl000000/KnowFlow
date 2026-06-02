from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pytest

from knowflow.indexing.service import IndexingService, _strip_frontmatter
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
