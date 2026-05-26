"""Integration tests: all 4 retriever strategies filter inactive nodes.

Uses real Chroma + persisted BM25 stores with a mix of active and inactive
documents.  Verifies that every strategy excludes inactive docs at the
retriever-construction level.
"""

from __future__ import annotations

import os
import tempfile
from datetime import date
from pathlib import Path

import pytest
from llama_index.core.embeddings.mock_embed_model import MockEmbedding
from llama_index.core.schema import TextNode

from knowflow.config import HybridConfig, RetrieverConfig
from knowflow.contracts.retrieval import NodeMetadata
from knowflow.indexing.service import BM25Adapter, ChromaAdapter
from knowflow.retrieval.bm25_loader import BM25Loader
from knowflow.retrieval.service import RetrievalService

# QueryFusionRetriever resolves an LLM in __init__ even when num_queries=1.
# Set IS_TESTING so llama_index uses MockLLM instead of requiring openai.
if "IS_TESTING" not in os.environ:
    os.environ["IS_TESTING"] = "1"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_node(text: str, *, doc_id: str, status: str) -> TextNode:
    metadata = NodeMetadata(
        doc_id=doc_id,
        title=f"Test {doc_id}",
        source_path=f"documents/{doc_id}.md",
        status=status,
        doc_type="policy",
        version="v1.0",
        updated_at=date.today(),
    )
    meta_dict = metadata.model_dump(mode="json")
    meta_dict["source_doc_id"] = meta_dict["doc_id"]
    return TextNode(text=text, metadata=meta_dict)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def embed_model() -> MockEmbedding:
    return MockEmbedding(embed_dim=384)


@pytest.fixture
def indexed_stores(embed_model: MockEmbedding) -> tuple:
    """Create Chroma + BM25 stores with both active and inactive documents.

    Returns (chroma_adapter, persist_base_dir).
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        base = Path(tmpdir)
        chroma_dir = base / "chroma"
        bm25_dir = base / "bm25"

        active_node = _make_node(
            "请假流程：员工请年假需提前一周在OA系统提交，经直属上级审批。",
            doc_id="aaaaaaaa",
            status="active",
        )
        inactive_node = _make_node(
            "已废弃的差旅报销流程：纸质单据已不再使用（该系统已于2023年下线）。",
            doc_id="bbbbbbbb",
            status="inactive",
        )
        all_nodes = [active_node, inactive_node]

        # Chroma
        chroma = ChromaAdapter(chroma_dir, embed_model)
        chroma.rebuild(all_nodes)

        # BM25
        bm25 = BM25Adapter(bm25_dir)
        bm25.rebuild_and_persist(all_nodes)

        yield chroma, base


def _build_service(
    strategy: str,
    chroma: ChromaAdapter,
    base_dir: Path,
    embed_model: MockEmbedding,
    top_k: int = 10,
) -> RetrievalService:
    """Construct a RetrievalService with the given strategy."""
    hybrid = None
    if strategy == "hybrid_weighted":
        hybrid = HybridConfig(dense_weight=0.5, sparse_weight=0.5)

    collection = chroma._client.get_collection("knowflow_v1")
    from llama_index.vector_stores.chroma import ChromaVectorStore
    vector_store = ChromaVectorStore(chroma_collection=collection)

    bm25_loader = BM25Loader(
        persist_dir=base_dir / "bm25" / "bm25_index",
        top_k=top_k,
    )

    return RetrievalService(
        vector_store=vector_store,
        bm25_loader=bm25_loader,
        embed_model=embed_model,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestRetrievalStrategies:
    def test_vector_strategy_filters_inactive_nodes(
        self, indexed_stores: tuple, embed_model: MockEmbedding
    ) -> None:
        """Vector strategy must only return active nodes from Chroma."""
        chroma, base = indexed_stores
        service = _build_service("vector", chroma, base, embed_model)
        config = RetrieverConfig(strategy="vector", top_k=10)

        results = service.retrieve("请假流程", config=config)
        assert len(results) > 0
        assert all(
            node.metadata.status == "active" for node in results
        ), f"Found inactive nodes: {[n.metadata.status for n in results]}"

        from knowflow.contracts.retrieval import CandidateNode
        assert all(isinstance(n, CandidateNode) for n in results)

    def test_bm25_strategy_filters_inactive_nodes(
        self, indexed_stores: tuple, embed_model: MockEmbedding
    ) -> None:
        """BM25 strategy must only return active nodes."""
        chroma, base = indexed_stores
        service = _build_service("bm25", chroma, base, embed_model)
        config = RetrieverConfig(strategy="bm25", top_k=10)

        results = service.retrieve("请假流程", config=config)
        assert all(
            node.metadata.status == "active" for node in results
        ), f"Found inactive nodes: {[n.metadata.status for n in results]}"

    def test_hybrid_rrf_filters_inactive_nodes(
        self, indexed_stores: tuple, embed_model: MockEmbedding
    ) -> None:
        """Hybrid RRF strategy must only return active nodes."""
        chroma, base = indexed_stores
        service = _build_service("hybrid_rrf", chroma, base, embed_model)
        config = RetrieverConfig(strategy="hybrid_rrf", top_k=10)

        results = service.retrieve("请假流程", config=config)
        assert all(
            node.metadata.status == "active" for node in results
        ), f"Found inactive nodes: {[n.metadata.status for n in results]}"

    def test_hybrid_weighted_filters_inactive_nodes(
        self, indexed_stores: tuple, embed_model: MockEmbedding
    ) -> None:
        """Hybrid weighted strategy must only return active nodes."""
        chroma, base = indexed_stores
        service = _build_service("hybrid_weighted", chroma, base, embed_model)
        config = RetrieverConfig(
            strategy="hybrid_weighted",
            top_k=10,
            hybrid=HybridConfig(dense_weight=0.5, sparse_weight=0.5),
        )

        results = service.retrieve("请假流程", config=config)
        assert all(
            node.metadata.status == "active" for node in results
        ), f"Found inactive nodes: {[n.metadata.status for n in results]}"
