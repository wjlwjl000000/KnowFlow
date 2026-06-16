"""RetrievalService: multi-strategy retriever factory with query rewriting.

Builds vector, BM25, hybrid_rrf and hybrid_weighted retrievers.  Every
strategy is filtered to ``status == "active"`` at the retriever-construction
level so that inactive nodes never occupy return slots.

When ``query_rewriter.enabled`` is True, the original query is rewritten
into separate BM25-optimized and vector-optimized versions via an async
LLM call, then each version is run against its own retriever and merged.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from llama_index.core import VectorStoreIndex
from llama_index.core.indices.vector_store.retrievers.retriever import (
    VectorIndexRetriever,
)
from llama_index.core.retrievers.fusion_retriever import (
    FUSION_MODES,
    QueryFusionRetriever,
)
from llama_index.core.vector_stores import (
    FilterOperator,
    MetadataFilter,
    MetadataFilters,
)

from llama_index.core.llms.mock import MockLLM

from knowflow.config import (
    QueryRewriterConfig,
    RetrieverConfig,
    resolve_llm_env,
)
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.retrieval.bm25_loader import BM25Loader

_PROMPTS_DIR = Path("configs/prompts")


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


# ------------------------------------------------------------------
# Individual retriever builders
# ------------------------------------------------------------------


def _build_vector_retriever(
    vector_store,
    embed_model,
    config: RetrieverConfig,
) -> VectorIndexRetriever:
    """Build a pure vector (dense) retriever."""
    index = VectorStoreIndex.from_vector_store(vector_store, embed_model=embed_model)
    return VectorIndexRetriever(
        index=index,
        similarity_top_k=config.top_k,
        filters=active_status_filter(),
    )


# ------------------------------------------------------------------
# build_retriever (preserved for backward compat)
# ------------------------------------------------------------------


def build_retriever(
    config: RetrieverConfig,
    vector_store,
    bm25_loader: BM25Loader,
    embed_model,
):
    """Build a llama-index retriever for the given strategy.

    All strategies filter to ``status == "active"``.  The filter is injected
    at retriever construction time so inactive nodes cannot consume
    hybrid-fusion top_k slots.

    Returns one of:
      - ``VectorIndexRetriever`` (strategy="vector")
      - ``BM25Retriever``      (strategy="bm25")
      - ``QueryFusionRetriever`` (strategy="hybrid_rrf" / "hybrid_weighted")
    """
    vector_retriever = _build_vector_retriever(vector_store, embed_model, config)

    if config.strategy == "vector":
        return vector_retriever

    bm25_retriever = bm25_loader.load_filtered(filters=active_status_filter())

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


# ------------------------------------------------------------------
# QueryRewriter
# ------------------------------------------------------------------


class QueryRewriter:
    """Rewrite user queries into BM25/keyword and vector/semantic versions.

    Uses a fast LLM (Gemini 2.5 Flash default) via OpenAI-compatible API.
    Two rewrites run concurrently via ``asyncio.gather`` so wall-clock time
    equals a single LLM call.
    """

    def __init__(self, config: QueryRewriterConfig) -> None:
        self._config = config
        self._llm: ChatOpenAI | None = None
        self._bm25_prompt: str | None = None
        self._vector_prompt: str | None = None

    @property
    def enabled(self) -> bool:
        return self._config.enabled

    async def rewrite(self, question: str) -> tuple[str, str]:
        """Return ``(bm25_query, vector_query)`` in parallel."""
        if self._llm is None:
            self._init_llm()
        bm25_q, vec_q = await asyncio.gather(
            self._rewrite_one(question, self._bm25_prompt),
            self._rewrite_one(question, self._vector_prompt),
        )
        return bm25_q, vec_q

    async def _rewrite_one(self, question: str, system_prompt: str) -> str:
        """Call LLM for one rewrite, return stripped response text."""
        response = await self._llm.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=question),
        ])
        return response.content.strip()

    def _init_llm(self) -> None:
        """Lazy-init LLM and load prompt templates from disk."""
        api_key, base_url = resolve_llm_env(self._config)
        extra: dict[str, str] = {}
        if api_key:
            extra["openai_api_key"] = api_key
        if base_url:
            extra["openai_api_base"] = base_url
        self._llm = ChatOpenAI(model=self._config.model, **extra)

        self._bm25_prompt = (
            _PROMPTS_DIR / "rewrite_bm25.md"
        ).read_text(encoding="utf-8")
        self._vector_prompt = (
            _PROMPTS_DIR / "rewrite_vector.md"
        ).read_text(encoding="utf-8")


# ------------------------------------------------------------------
# RetrievalService
# ------------------------------------------------------------------


class RetrievalService:
    """Unified retrieval service with configurable strategies.

    Builds the appropriate retriever from a ``RetrieverConfig`` and converts
    all third-party results to validated ``CandidateNode`` objects at the
    service boundary.

    Supports dual-path retrieval: when a ``QueryRewriter`` is provided
    and enabled, the question is rewritten into BM25-optimized and
    vector-optimized versions, each run against its own retriever, and
    the two result lists are merged.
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

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def retrieve(
        self,
        query: str,
        *,
        config: RetrieverConfig,
        rewriter: QueryRewriter | None = None,
    ) -> list[CandidateNode]:
        """Sync wrapper: run the async dual-path retrieve in an event loop.

        When *rewriter* is None or disabled, falls back to the original
        hybrid retriever for full backward compatibility.
        """
        return asyncio.run(
            self.retrieve_async(query, config=config, rewriter=rewriter)
        )

    async def retrieve_async(
        self,
        query: str,
        *,
        config: RetrieverConfig,
        rewriter: QueryRewriter | None = None,
    ) -> list[CandidateNode]:
        """Retrieve with optional dual-path query rewriting.

        Dual-path mode (rewriter enabled):
        1. Rewrite query → ``(bm25_query, vector_query)`` (async parallel).
        2. Run BM25 query against BM25 retriever.
        3. Run vector query against vector retriever.
        4. Merge with RRF (Reciprocal Rank Fusion) + dedup.

        Fallback mode (no rewriter): original single-query hybrid retriever.
        """
        if rewriter is not None and rewriter.enabled:
            bm25_query, vector_query = await rewriter.rewrite(query)

            bm25_retriever = self._bm25_loader.load_filtered(
                filters=active_status_filter()
            )
            vector_retriever = _build_vector_retriever(
                self._vector_store, self._embed_model, config
            )

            # Retrievers are sync (no API calls), but query rewriting was async
            bm25_nodes = bm25_retriever.retrieve(bm25_query)
            vector_nodes = vector_retriever.retrieve(vector_query)

            bm25_candidates = [
                c
                for c in (_to_candidate_node(n) for n in bm25_nodes)
                if c.metadata.status == "active"
            ]
            vector_candidates = [
                c
                for c in (_to_candidate_node(n) for n in vector_nodes)
                if c.metadata.status == "active"
            ]

            return _merge_dual_results(bm25_candidates, vector_candidates, config.top_k)

        # Fallback: original hybrid retriever with single query
        retriever = self.build_retriever(config)
        nodes = retriever.retrieve(query)
        candidates = [_to_candidate_node(n) for n in nodes]
        return [c for c in candidates if c.metadata.status == "active"]


# ------------------------------------------------------------------
# Merge helpers
# ------------------------------------------------------------------


def _chunk_key(node: CandidateNode) -> str:
    """Deterministic key for deduplication."""
    return node.content


def _merge_dual_results(
    bm25_list: list[CandidateNode],
    vector_list: list[CandidateNode],
    top_k: int,
) -> list[CandidateNode]:
    """Merge BM25 and vector results via Reciprocal Rank Fusion (RRF).

    RRF score = 1/(k + rank).  Uses k=60 (same as llama_index default).
    Rank is 1-based.  A chunk appearing in both lists accumulates RRF
    scores from both channels.  Results are ordered by RRF score
    descending and truncated to *top_k*.
    """
    RRF_K = 60

    # Key → accumulated RRF score, node reference
    rrf_scores: dict[str, float] = {}
    nodes: dict[str, CandidateNode] = {}

    for rank, node in enumerate(bm25_list, start=1):
        key = _chunk_key(node)
        score = 1.0 / (RRF_K + rank)
        rrf_scores[key] = rrf_scores.get(key, 0.0) + score
        nodes.setdefault(key, node)

    for rank, node in enumerate(vector_list, start=1):
        key = _chunk_key(node)
        score = 1.0 / (RRF_K + rank)
        rrf_scores[key] = rrf_scores.get(key, 0.0) + score
        nodes.setdefault(key, node)

    ranked = sorted(rrf_scores.items(), key=lambda item: item[1], reverse=True)
    return [nodes[key] for key, _ in ranked[:top_k]]
