"""Multi-strategy retrieval layer for KnowFlow.

Exposes a RetrievalService factory that builds vector, BM25, hybrid_rrf,
and hybrid_weighted retrievers, all filtered to status=="active".
"""

from knowflow.retrieval.bm25_loader import BM25Loader
from knowflow.retrieval.service import RetrievalService

__all__ = ["BM25Loader", "RetrievalService"]
