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
from typing import TYPE_CHECKING

from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.retrieval.bm25_loader import BM25Loader

if TYPE_CHECKING:
    from knowflow.retrieval.reranker import OnnxReranker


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
    """Rewrite user queries into BM25/keyword-optimized form.

    Uses a fast LLM via OpenAI-compatible API.  Only the BM25/keyword
    query is rewritten; vector retrieval uses the original question.
    """

    def __init__(self, config: QueryRewriterConfig) -> None:
        self._config = config
        self._llm: ChatOpenAI | None = None
        self._bm25_prompt: str | None = None

    @property
    def enabled(self) -> bool:
        return self._config.enabled

    async def rewrite(self, question: str) -> str:
        """Return BM25-optimized rewritten query."""
        if self._llm is None:
            self._init_llm()
        response = await self._llm.ainvoke([
            SystemMessage(content=self._bm25_prompt),
            HumanMessage(content=question),
        ])
        return response.content.strip()

    def _init_llm(self) -> None:
        """Lazy-init LLM and load prompt template from disk."""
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
        reranker: OnnxReranker | None = None,
    ) -> None:
        self._vector_store = vector_store
        self._bm25_loader = bm25_loader
        self._embed_model = embed_model
        self._reranker = reranker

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
        """Retrieve with optional dual-path query rewriting and reranking.

        Dual-path mode (rewriter enabled):
        1. Rewrite query for BM25; vector uses original question.
        2. Run BM25 query against BM25 retriever.
        3. Run original query against vector retriever.
        4. Rerank each channel (cross-encoder) if reranker available.
        5. Merge by rerank score + dedup.

        Fallback mode (no rewriter): original hybrid retriever + optional rerank.
        """
        if rewriter is not None and rewriter.enabled:
            bm25_query = await rewriter.rewrite(query)

            bm25_retriever = self._bm25_loader.load_filtered(
                filters=active_status_filter()
            )
            vector_retriever = _build_vector_retriever(
                self._vector_store, self._embed_model, config
            )

            bm25_nodes = bm25_retriever.retrieve(bm25_query)
            vector_nodes = vector_retriever.retrieve(query)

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

            # Rerank each channel, then merge by cross-encoder score + dedup
            return _rerank_and_merge(
                self._reranker,
                bm25_query, bm25_candidates,
                query, vector_candidates,
                config.top_k,
            )

        # Fallback: original hybrid retriever with single query
        retriever = self.build_retriever(config)
        nodes = retriever.retrieve(query)
        candidates = [_to_candidate_node(n) for n in nodes]
        candidates = [c for c in candidates if c.metadata.status == "active"]

        # Optional rerank on fallback results
        if self._reranker is not None:
            candidates = _apply_reranker(self._reranker, query, candidates, channel="hybrid")

        return candidates


# ------------------------------------------------------------------
# Rerank helpers
# ------------------------------------------------------------------


def _apply_reranker(
    reranker: OnnxReranker,
    query: str,
    candidates: list[CandidateNode],
    *,
    channel: str = "",
) -> list[CandidateNode]:
    """Rerank *candidates* with cross-encoder scores.

    Returns candidates in the reranked order, with ``.score`` set to the
    cross-encoder relevance score.  When an OpenTelemetry tracer is available
    the rerank call is wrapped in a span (``rerank`` or ``rerank.{channel}``).
    """
    if not candidates:
        return candidates

    span_name = f"rerank.{channel}" if channel else "rerank"
    try:
        from opentelemetry import trace
        tracer = trace.get_tracer("knowflow")
        span = tracer.start_span(span_name)
    except Exception:
        span = None

    try:
        chunks = [c.content for c in candidates]
        ranked = reranker.rerank(query, chunks)
        result: list[CandidateNode] = []
        for idx, score in ranked:
            node = candidates[idx]
            node.score = score
            result.append(node)

        if span is not None:
            span.set_attribute("rerank.channel", channel or "unknown")
            span.set_attribute("rerank.input_count", len(candidates))
            span.set_attribute("rerank.output_count", len(result))
    finally:
        if span is not None:
            span.end()

    return result


def _rerank_and_merge(
    reranker: OnnxReranker | None,
    bm25_query: str,
    bm25_candidates: list[CandidateNode],
    vector_query: str,
    vector_candidates: list[CandidateNode],
    top_k: int,
) -> list[CandidateNode]:
    """Rerank each channel, then merge by cross-encoder score + dedup.

    Both channels share the same reranker model, so scores are on an
    identical scale and can be directly compared.  When *reranker* is None,
    falls back to BM25-first concatenation + dedup.
    """
    if reranker is None:
        seen: set[str] = set()
        merged: list[CandidateNode] = []
        for node in bm25_candidates + vector_candidates:
            key = node.content
            if key not in seen:
                seen.add(key)
                merged.append(node)
        return merged[:top_k]

    bm25_reranked = _apply_reranker(reranker, bm25_query, bm25_candidates, channel="bm25")
    vector_reranked = _apply_reranker(reranker, vector_query, vector_candidates, channel="vector")

    # Merge by score descending, dedup (keep higher score on collision)
    seen: set[str] = set()
    merged: list[CandidateNode] = []
    for node in sorted(
        bm25_reranked + vector_reranked,
        key=lambda n: n.score or 0,
        reverse=True,
    ):
        key = node.content
        if key not in seen:
            seen.add(key)
            merged.append(node)

    return merged[:top_k]
