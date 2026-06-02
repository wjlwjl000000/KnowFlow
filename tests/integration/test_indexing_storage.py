from __future__ import annotations

import json
import tempfile
from datetime import date
from pathlib import Path

import pytest
from llama_index.core.embeddings.mock_embed_model import MockEmbedding
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import TextNode

from knowflow.indexing.service import (
    BM25Adapter,
    ChromaAdapter,
    IndexingService,
    MarkdownLoader,
)
from knowflow.knowledge_base.models import RegisteredDocument
from knowflow.knowledge_base.registry import DocumentRegistry


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_document(
    *,
    source_path: str = "test.md",
    doc_id: str = "0f4a9b21",
    title: str = "Test Document",
    status: str = "active",
    doc_type: str = "policy",
    version: str = "v1.0",
) -> RegisteredDocument:
    return RegisteredDocument(
        doc_id=doc_id,
        title=title,
        status=status,
        doc_type=doc_type,
        version=version,
        updated_at=date.today(),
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


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_kb_dir() -> Path:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def embed_model() -> MockEmbedding:
    return MockEmbedding(embed_dim=384)


@pytest.fixture
def parser() -> SentenceSplitter:
    return SentenceSplitter(chunk_size=512, chunk_overlap=80)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestBM25Adapter:
    def test_rebuild_and_persist_creates_files(self, tmp_kb_dir: Path) -> None:
        persist_dir = tmp_kb_dir / "bm25"
        adapter = BM25Adapter(persist_dir)

        node = TextNode(text="这是测试文本内容。", metadata={"doc_id": "0f4a9b21"})
        adapter.rebuild_and_persist([node])

        assert (persist_dir / "bm25_index").exists()
        assert (persist_dir / "bm25_metadata.json").exists()

    def test_rebuild_and_persist_saves_metadata(self, tmp_kb_dir: Path) -> None:
        persist_dir = tmp_kb_dir / "bm25"
        adapter = BM25Adapter(persist_dir)

        node = TextNode(
            text="测试内容",
            metadata={
                "doc_id": "0f4a9b21",
                "title": "Test",
                "source_path": "docs/test.md",
                "status": "active",
                "doc_type": "policy",
                "version": "v1.0",
                "updated_at": "2026-05-24",
            },
        )
        adapter.rebuild_and_persist([node])

        with open(persist_dir / "bm25_metadata.json", encoding="utf-8") as f:
            saved = json.load(f)
        assert len(saved) == 1
        assert saved[0]["doc_id"] == "0f4a9b21"


class TestChromaAdapter:
    def test_rebuild_creates_collection(
        self, tmp_kb_dir: Path, embed_model: MockEmbedding
    ) -> None:
        adapter = ChromaAdapter(tmp_kb_dir / "chroma", embed_model)

        node = TextNode(
            text="测试文本",
            metadata={"doc_id": "0f4a9b21", "source_doc_id": "0f4a9b21"},
        )
        adapter.rebuild([node])

        collection = adapter._client.get_collection("knowflow_v1")
        assert collection.count() == 1

    def test_add_inserts_nodes(
        self, tmp_kb_dir: Path, embed_model: MockEmbedding
    ) -> None:
        adapter = ChromaAdapter(tmp_kb_dir / "chroma", embed_model)

        node1 = TextNode(
            text="文档1",
            metadata={"doc_id": "aaaaaaaa", "source_doc_id": "aaaaaaaa"},
        )
        node2 = TextNode(
            text="文档2",
            metadata={"doc_id": "bbbbbbbb", "source_doc_id": "bbbbbbbb"},
        )
        adapter.rebuild([node1])
        adapter.add([node2])

        collection = adapter._client.get_collection("knowflow_v1")
        assert collection.count() == 2

    def test_delete_by_doc_id_removes_nodes(
        self, tmp_kb_dir: Path, embed_model: MockEmbedding
    ) -> None:
        adapter = ChromaAdapter(tmp_kb_dir / "chroma", embed_model)

        node1 = TextNode(
            text="文档1",
            metadata={"doc_id": "aaaaaaaa", "source_doc_id": "aaaaaaaa"},
        )
        node2 = TextNode(
            text="文档2",
            metadata={"doc_id": "bbbbbbbb", "source_doc_id": "bbbbbbbb"},
        )
        adapter.rebuild([node1, node2])
        adapter.delete_by_doc_id("aaaaaaaa")

        collection = adapter._client.get_collection("knowflow_v1")
        assert collection.count() == 1


class TestIndexingStorageIntegration:
    def test_init_indexes_all_documents(
        self, tmp_kb_dir: Path, embed_model: MockEmbedding, parser: SentenceSplitter
    ) -> None:
        # Create two markdown files
        docs_dir = tmp_kb_dir / "documents"
        docs_dir.mkdir(parents=True)
        (docs_dir / "doc_a.md").write_text("# Doc A\n\nContent of document A. This is a test document with enough text to pass the minimum content threshold.", encoding="utf-8")
        (docs_dir / "doc_b.md").write_text("# Doc B\n\nContent of document B. This is a test document with enough text to pass the minimum content threshold.", encoding="utf-8")

        # Create registry
        doc_a = _make_document(
            source_path="documents/doc_a.md",
            doc_id="aaaaaaaa",
            title="Document A",
            status="active",
        )
        doc_b = _make_document(
            source_path="documents/doc_b.md",
            doc_id="bbbbbbbb",
            title="Document B",
            status="inactive",
        )
        registry = _make_registry(doc_a, doc_b)

        # Create service
        loader = MarkdownLoader(kb_root=tmp_kb_dir)
        vector_adapter = ChromaAdapter(tmp_kb_dir / "chroma", embed_model)
        bm25_adapter = BM25Adapter(tmp_kb_dir / "bm25")

        service = IndexingService(
            registry=registry,
            loader=loader,
            parser=parser,
            vector_store=vector_adapter,
            bm25_builder=bm25_adapter,
        )

        service.init()

        # Verify Chroma has nodes from both active and inactive docs
        collection = vector_adapter._client.get_collection("knowflow_v1")
        assert collection.count() >= 2

        # Verify BM25 metadata was saved
        with open(tmp_kb_dir / "bm25" / "bm25_metadata.json", encoding="utf-8") as f:
            saved = json.load(f)
        doc_ids_in_bm25 = {item["doc_id"] for item in saved}
        assert doc_ids_in_bm25 == {"aaaaaaaa", "bbbbbbbb"}

    def test_inactive_nodes_are_indexed(
        self, tmp_kb_dir: Path, embed_model: MockEmbedding, parser: SentenceSplitter
    ) -> None:
        # Create an inactive document
        docs_dir = tmp_kb_dir / "documents"
        docs_dir.mkdir(parents=True)
        (docs_dir / "inactive_doc.md").write_text(
            "# Inactive\n\nThis document is inactive. It has enough body text to pass the minimum content threshold for indexing.", encoding="utf-8"
        )

        doc = _make_document(
            source_path="documents/inactive_doc.md",
            doc_id="cccccccc",
            title="Inactive Document",
            status="inactive",
        )
        registry = _make_registry(doc)

        loader = MarkdownLoader(kb_root=tmp_kb_dir)
        vector_adapter = ChromaAdapter(tmp_kb_dir / "chroma", embed_model)
        bm25_adapter = BM25Adapter(tmp_kb_dir / "bm25")

        service = IndexingService(
            registry=registry,
            loader=loader,
            parser=parser,
            vector_store=vector_adapter,
            bm25_builder=bm25_adapter,
        )

        service.init()

        # Verify inactive document IS indexed
        collection = vector_adapter._client.get_collection("knowflow_v1")
        assert collection.count() >= 1

        with open(tmp_kb_dir / "bm25" / "bm25_metadata.json", encoding="utf-8") as f:
            saved = json.load(f)
        assert any(item["status"] == "inactive" for item in saved)

    def test_add_inserts_new_document(
        self, tmp_kb_dir: Path, embed_model: MockEmbedding, parser: SentenceSplitter
    ) -> None:
        docs_dir = tmp_kb_dir / "documents"
        docs_dir.mkdir(parents=True)
        (docs_dir / "existing.md").write_text("# Existing\n\nExisting document with enough body text to pass the minimum content threshold.", encoding="utf-8")
        (docs_dir / "new.md").write_text("# New\n\nNew document with enough body text to pass the minimum content threshold.", encoding="utf-8")

        existing_doc = _make_document(
            source_path="documents/existing.md",
            doc_id="aaaaaaaa",
            title="Existing",
            status="active",
        )
        new_doc = _make_document(
            source_path="documents/new.md",
            doc_id="bbbbbbbb",
            title="New",
            status="active",
        )
        registry = _make_registry(existing_doc, new_doc)

        loader = MarkdownLoader(kb_root=tmp_kb_dir)
        vector_adapter = ChromaAdapter(tmp_kb_dir / "chroma", embed_model)
        bm25_adapter = BM25Adapter(tmp_kb_dir / "bm25")

        service = IndexingService(
            registry=registry,
            loader=loader,
            parser=parser,
            vector_store=vector_adapter,
            bm25_builder=bm25_adapter,
        )

        # First, only index existing
        service.init()

        # Then add new
        service.add("documents/new.md")

        collection = vector_adapter._client.get_collection("knowflow_v1")
        # New doc should have nodes in the collection
        assert collection.count() >= 2

    def test_update_replaces_document(
        self, tmp_kb_dir: Path, embed_model: MockEmbedding, parser: SentenceSplitter
    ) -> None:
        docs_dir = tmp_kb_dir / "documents"
        docs_dir.mkdir(parents=True)
        doc_path = docs_dir / "updatable.md"
        doc_path.write_text("# Original\n\nOriginal document with enough body text to pass the minimum content threshold.", encoding="utf-8")

        doc = _make_document(
            source_path="documents/updatable.md",
            doc_id="aaaaaaaa",
            title="Updatable",
            status="active",
        )
        registry = _make_registry(doc)

        loader = MarkdownLoader(kb_root=tmp_kb_dir)
        vector_adapter = ChromaAdapter(tmp_kb_dir / "chroma", embed_model)
        bm25_adapter = BM25Adapter(tmp_kb_dir / "bm25")

        service = IndexingService(
            registry=registry,
            loader=loader,
            parser=parser,
            vector_store=vector_adapter,
            bm25_builder=bm25_adapter,
        )

        service.init()

        # Modify the file content
        doc_path.write_text("# Updated\n\nUpdated document with enough body text to pass the minimum content threshold.", encoding="utf-8")

        # Update the index
        service.update("documents/updatable.md")

        collection = vector_adapter._client.get_collection("knowflow_v1")
        # Still has nodes (old deleted, new inserted)
        assert collection.count() >= 1
