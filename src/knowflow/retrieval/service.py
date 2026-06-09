"""RetrievalService: multi-strategy retriever factory.

Builds vector, BM25, hybrid_rrf and hybrid_weighted retrievers.  Every
strategy is filtered to ``status == "active"`` at the retriever-construction
level so that inactive nodes never occupy return slots.
"""

from __future__ import annotations

from llama_index.core import VectorStoreIndex
from llama_index.core.indices.vector_store.retrievers.retriever import (
    VectorIndexRetriever,
)
from llama_index.core.retrievers.fusion_retriever import (
    FUSION_MODES,
    QueryFusionRetriever,
)
from llama_index.core.vector_stores import FilterOperator, MetadataFilter, MetadataFilters

from llama_index.core.llms.mock import MockLLM

from knowflow.config import RetrieverConfig
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.retrieval.bm25_loader import BM25Loader


def active_status_filter() -> MetadataFilters:
    """Return a MetadataFilters that restricts results to status=="active"."""
    return MetadataFilters(
        filters=[
            MetadataFilter(key="status", value="active", operator=FilterOperator.EQ)
        ]
    )


def _to_candidate_node(node_with_score) -> CandidateNode:
    """Convert a llama_index NodeWithScore to a validated CandidateNode.

    Chroma stores a ``source_doc_id`` parallel key in metadata for
    where-filtering.  The converter strips it before constructing the
    ``NodeMetadata`` contract, which forbids extra fields.
    """
    node = node_with_score.node
    # Strip keys that are not part of the NodeMetadata contract.
    node_metadata = {
        k: v
        for k, v in node.metadata.items()
        if k in NodeMetadata.model_fields
    }
    return CandidateNode(
        content=node.get_content(),
        metadata=NodeMetadata(**node_metadata),
        score=node_with_score.score,
    )


def build_retriever(
    config: RetrieverConfig,
    vector_store,
    bm25_loader: BM25Loader,
    embed_model,
):
    """Build a llama-index retriever for the given strategy.

    All strategies filter to ``status == "active"``.  The filter is injected
    at retriever construction time (Chroma metadata filter for vector,
    ``BM25Retriever`` filter for sparse), so inactive nodes cannot consume
    hybrid-fusion top_k slots.

    Returns one of:
      - ``VectorIndexRetriever`` (strategy="vector")
      - ``BM25Retriever``      (strategy="bm25")
      - ``QueryFusionRetriever`` (strategy="hybrid_rrf" / "hybrid_weighted")
    """
    filters = active_status_filter()

    index = VectorStoreIndex.from_vector_store(
        vector_store, embed_model=embed_model
    )
    vector_retriever = VectorIndexRetriever(
        index=index,
        similarity_top_k=config.top_k,
        filters=filters,
    )

    if config.strategy == "vector":
        return vector_retriever

    bm25_retriever = bm25_loader.load_filtered(filters=filters)

    if config.strategy == "bm25":
        return bm25_retriever

    if config.strategy == "hybrid_rrf":
        return QueryFusionRetriever(
            [vector_retriever, bm25_retriever],
            similarity_top_k=config.top_k,
            num_queries=1,
            mode=FUSION_MODES.RECIPROCAL_RANK,
            llm=MockLLM(),
        )

    # hybrid_weighted (validated by RetrieverConfig to have hybrid weights)
    return QueryFusionRetriever(
        [vector_retriever, bm25_retriever],
        similarity_top_k=config.top_k,
        num_queries=1,
        mode=FUSION_MODES.RELATIVE_SCORE,
        retriever_weights=[
            config.hybrid.dense_weight,
            config.hybrid.sparse_weight,
        ],
        llm=MockLLM(),
    )


class RetrievalService:
    """Unified retrieval service with configurable strategies.

    Builds the appropriate retriever from a ``RetrieverConfig`` and converts
    all third-party results to validated ``CandidateNode`` objects at the
    service boundary.
    """

    def __init__(
        self,
        *,
        vector_store,
        bm25_loader: BM25Loader,
        embed_model,
    ) -> None:
        self._vector_store = vector_store
        self._bm25_loader = bm25_loader
        self._embed_model = embed_model

    def build_retriever(self, config: RetrieverConfig):
        """Return a llama-index retriever for *config*."""
        return build_retriever(
            config,
            self._vector_store,
            self._bm25_loader,
            self._embed_model,
        )

    def retrieve(self, query: str, *, config: RetrieverConfig) -> list[CandidateNode]:
        """Retrieve top-k nodes and convert them to CandidateNode.

        Applies a post-retrieval status filter as a safety net: even if a
        retriever implementation returns inactive nodes (e.g. bm25s weight
        mask that zeroes but does not exclude), they are dropped here so
        that inactive nodes never surface to callers.
        """
        retriever = self.build_retriever(config)
        nodes = retriever.retrieve(query)
        candidates = [_to_candidate_node(n) for n in nodes]
        return [c for c in candidates if c.metadata.status == "active"]
