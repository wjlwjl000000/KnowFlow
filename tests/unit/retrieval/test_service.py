"""Unit tests for retrieval service and CandidateNode contract."""

from __future__ import annotations

import os
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from knowflow.config import HybridConfig, QueryRewriterConfig, RetrieverConfig
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.retrieval.bm25_loader import BM25Loader
from knowflow.retrieval.service import QueryRewriter, RetrievalService, build_retriever


def test_query_rewriter_uses_deterministic_temperature(monkeypatch):
    calls = []

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr("knowflow.retrieval.service.ChatOpenAI", FakeChatOpenAI)

    rewriter = QueryRewriter(QueryRewriterConfig(enabled=True, provider="openai", model="rewrite-model"))
    rewriter._init_llm()

    assert calls[0]["temperature"] == 0


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def active_node_metadata() -> NodeMetadata:
    return NodeMetadata(
        doc_id="0f4a9b21",
        title="测试文档",
        source_path="documents/test.md",
        status="active",
        doc_type="policy",
        version="v1.0",
        updated_at=date.today(),
    )


@pytest.fixture
def inactive_node_metadata() -> NodeMetadata:
    return NodeMetadata(
        doc_id="bbbbbbbb",
        title="已停用文档",
        source_path="documents/inactive.md",
        status="inactive",
        doc_type="other",
        version="v1.0",
        updated_at=date.today(),
    )


@pytest.fixture
def mock_bm25_loader() -> MagicMock:
    loader = MagicMock(spec=BM25Loader)
    loader.top_k = 10
    return loader


@pytest.fixture
def retrieval_service(mock_bm25_loader: MagicMock) -> RetrievalService:
    """Create a RetrievalService with mocked vector store and BM25 loader."""
    with patch("knowflow.retrieval.service.VectorStoreIndex") as mock_vsi_cls:
        mock_index = MagicMock()
        mock_vsi_cls.from_vector_store.return_value = mock_index
        with patch("knowflow.retrieval.service.VectorIndexRetriever") as mock_vir_cls:
            mock_vir_cls.return_value = MagicMock()
            with patch.dict(os.environ, {"IS_TESTING": "1"}):
                service = RetrievalService(
                    vector_store=MagicMock(),
                    bm25_loader=mock_bm25_loader,
                    embed_model=MagicMock(),
                )
                yield service


# ---------------------------------------------------------------------------
# CandidateNode validation tests
# ---------------------------------------------------------------------------


class TestCandidateNode:
    def test_rejects_non_finite_score(self, active_node_metadata: NodeMetadata) -> None:
        with pytest.raises(ValidationError):
            CandidateNode(
                content="证据", metadata=active_node_metadata, score=float("nan")
            )

    def test_rejects_positive_infinity_score(
        self, active_node_metadata: NodeMetadata
    ) -> None:
        with pytest.raises(ValidationError):
            CandidateNode(
                content="证据", metadata=active_node_metadata, score=float("inf")
            )

    def test_rejects_negative_infinity_score(
        self, active_node_metadata: NodeMetadata
    ) -> None:
        with pytest.raises(ValidationError):
            CandidateNode(
                content="证据", metadata=active_node_metadata, score=float("-inf")
            )

    def test_accepts_none_score(
        self, active_node_metadata: NodeMetadata
    ) -> None:
        node = CandidateNode(content="证据", metadata=active_node_metadata, score=None)
        assert node.score is None

    def test_accepts_valid_score(
        self, active_node_metadata: NodeMetadata
    ) -> None:
        node = CandidateNode(
            content="证据", metadata=active_node_metadata, score=0.95
        )
        assert node.score == 0.95

    def test_rejects_empty_content(
        self, active_node_metadata: NodeMetadata
    ) -> None:
        with pytest.raises(ValidationError):
            CandidateNode(content="", metadata=active_node_metadata, score=None)

    def test_preserves_metadata_fields(
        self, active_node_metadata: NodeMetadata
    ) -> None:
        node = CandidateNode(content="内容", metadata=active_node_metadata, score=0.8)
        assert node.metadata.doc_id == "0f4a9b21"
        assert node.metadata.title == "测试文档"
        assert node.metadata.status == "active"

    def test_score_zero_is_finite(
        self, active_node_metadata: NodeMetadata
    ) -> None:
        node = CandidateNode(content="证据", metadata=active_node_metadata, score=0.0)
        assert node.score == 0.0

    def test_rejects_missing_content(
        self, active_node_metadata: NodeMetadata
    ) -> None:
        with pytest.raises(ValidationError):
            CandidateNode(metadata=active_node_metadata, score=None)  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# RetrievalFactory tests
# ---------------------------------------------------------------------------


class TestRetrievalFactory:
    def test_rrf_uses_query_fusion_without_weights(
        self, retrieval_service: RetrievalService
    ) -> None:
        from llama_index.core.retrievers.fusion_retriever import FUSION_MODES

        config = RetrieverConfig(strategy="hybrid_rrf", top_k=10)
        retriever = retrieval_service.build_retriever(config)

        assert retriever.mode == FUSION_MODES.RECIPROCAL_RANK
        assert retriever.num_queries == 1

    def test_weighted_uses_relative_score_with_configured_weights(
        self, retrieval_service: RetrievalService
    ) -> None:
        from llama_index.core.retrievers.fusion_retriever import FUSION_MODES

        config = RetrieverConfig(
            strategy="hybrid_weighted",
            top_k=10,
            hybrid=HybridConfig(dense_weight=0.5, sparse_weight=0.5),
        )
        retriever = retrieval_service.build_retriever(config)

        assert retriever.mode == FUSION_MODES.RELATIVE_SCORE
        assert retriever._retriever_weights == [0.5, 0.5]

    def test_vector_strategy_bypasses_bm25_loader(
        self, mock_bm25_loader: MagicMock
    ) -> None:
        """Vector strategy should NOT call bm25_loader.load_filtered."""
        with patch("knowflow.retrieval.service.VectorStoreIndex") as mock_vsi_cls:
            mock_index = MagicMock()
            mock_vsi_cls.from_vector_store.return_value = mock_index
            with patch(
                "knowflow.retrieval.service.VectorIndexRetriever"
            ) as mock_vir_cls:
                mock_vir_cls.return_value = MagicMock()
                config = RetrieverConfig(strategy="vector", top_k=10)
                build_retriever(
                    config,
                    MagicMock(),
                    mock_bm25_loader,
                    MagicMock(),
                )
                mock_bm25_loader.load_filtered.assert_not_called()

    def test_bm25_strategy_uses_bm25_loader(
        self, mock_bm25_loader: MagicMock
    ) -> None:
        """BM25 strategy should use bm25_loader.load_filtered with status filter."""
        with patch("knowflow.retrieval.service.VectorStoreIndex") as mock_vsi_cls:
            mock_index = MagicMock()
            mock_vsi_cls.from_vector_store.return_value = mock_index
            with patch(
                "knowflow.retrieval.service.VectorIndexRetriever"
            ) as mock_vir_cls:
                mock_vir_cls.return_value = MagicMock()
                config = RetrieverConfig(strategy="bm25", top_k=10)
                build_retriever(
                    config,
                    MagicMock(),
                    mock_bm25_loader,
                    MagicMock(),
                )
                mock_bm25_loader.load_filtered.assert_called_once()

    def test_all_strategies_pass_status_filter_to_vector(
        self, retrieval_service: RetrievalService
    ) -> None:
        """Every strategy must create VectorIndexRetriever with status filter."""
        import llama_index.core.vector_stores as vs

        config = RetrieverConfig(strategy="vector", top_k=10)
        retrieval_service.build_retriever(config)

        # Verify filter was applied
        from knowflow.retrieval.service import VectorIndexRetriever as VIR

        call_kwargs = VIR.call_args[1]  # type: ignore[attr-defined]
        assert "filters" in call_kwargs
        filters = call_kwargs["filters"]
        assert len(filters.filters) == 1
        assert filters.filters[0].key == "status"
        assert filters.filters[0].value == "active"

    def test_retrieve_converts_to_candidate_node(
        self, retrieval_service: RetrievalService, active_node_metadata: NodeMetadata
    ) -> None:
        """retrieve() must return CandidateNode objects."""
        from llama_index.core.schema import NodeWithScore, TextNode

        text_node = TextNode(
            text="请假需要OA系统提交",
            metadata={
                "doc_id": "0f4a9b21",
                "title": "测试文档",
                "source_path": "documents/test.md",
                "status": "active",
                "doc_type": "policy",
                "version": "v1.0",
                "updated_at": "2026-05-24",
            },
        )
        fake_result = [NodeWithScore(node=text_node, score=0.92)]

        config = RetrieverConfig(strategy="vector", top_k=10)
        retriever = retrieval_service.build_retriever(config)
        retriever.retrieve.return_value = fake_result  # type: ignore[attr-defined]

        results = retrieval_service.retrieve("请假流程", config=config)
        assert len(results) == 1
        assert isinstance(results[0], CandidateNode)
        assert results[0].content == "请假需要OA系统提交"
        assert results[0].score == 0.92


# ---------------------------------------------------------------------------
# BM25Loader tests
# ---------------------------------------------------------------------------


class TestBM25Loader:
    @pytest.fixture
    def bm25_setup_dir(self) -> Path:
        """Create a persisted bm25s index with companion metadata JSON."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            import bm25s

            base = Path(tmpdir)
            persist_dir = base / "bm25_index"

            corpus = ["测试文档内容", "另一份测试内容"]
            tokens = bm25s.tokenization.tokenize(corpus)
            bm25 = bm25s.BM25()
            bm25.index(tokens)
            bm25.save(str(persist_dir))

            # Write companion metadata JSON with full node serialization.
            import json as _json
            metadata = [
                {
                    "_node_content": _json.dumps(
                        {"text": corpus[0], "metadata": {"status": "active"}}
                    ),
                    "_node_type": "TextNode",
                    "node_id": "node-0",
                    "status": "active",
                },
                {
                    "_node_content": _json.dumps(
                        {"text": corpus[1], "metadata": {"status": "inactive"}}
                    ),
                    "_node_type": "TextNode",
                    "node_id": "node-1",
                    "status": "inactive",
                },
            ]
            with open(base / "bm25_metadata.json", "w", encoding="utf-8") as f:
                _json.dump(metadata, f, ensure_ascii=False)

            yield persist_dir

    def test_load_filtered_returns_bm25_retriever(
        self, bm25_setup_dir: Path
    ) -> None:
        """Verify BM25Loader.load_filtered wraps persisted BM25 in BM25Retriever."""
        from llama_index.core.vector_stores import FilterOperator, MetadataFilter, MetadataFilters
        from llama_index.retrievers.bm25 import BM25Retriever as LlamaBM25Retriever

        loader = BM25Loader(persist_dir=bm25_setup_dir, top_k=5)
        filters = MetadataFilters(
            filters=[
                MetadataFilter(key="status", value="active", operator=FilterOperator.EQ)
            ]
        )
        retriever = loader.load_filtered(filters)

        assert isinstance(retriever, LlamaBM25Retriever)
        # top_k may be capped by number of nodes (2), so just check it's set
        assert retriever.similarity_top_k > 0
        # corpus should have been set from metadata JSON
        assert retriever.corpus is not None
        assert len(retriever.corpus) == 2

    def test_load_filtered_applies_status_filter(
        self, bm25_setup_dir: Path
    ) -> None:
        """The status filter must be applied via corpus_weight_mask."""
        from llama_index.core.vector_stores import FilterOperator, MetadataFilter, MetadataFilters

        loader = BM25Loader(persist_dir=bm25_setup_dir, top_k=3)
        filters = MetadataFilters(
            filters=[
                MetadataFilter(key="status", value="active", operator=FilterOperator.EQ)
            ]
        )
        retriever = loader.load_filtered(filters)

        # corpus_weight_mask should mark only the active node (0) as included
        assert retriever.corpus_weight_mask is not None
        assert retriever.corpus_weight_mask == [1, 0]
