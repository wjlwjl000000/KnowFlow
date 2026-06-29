"""BM25Loader: load a persisted bm25s index and wrap it in a BM25Retriever.

Allows metadata filters to be injected at construction time so that
inactive documents are excluded at the retriever level.
"""

from __future__ import annotations

import json
from pathlib import Path

import bm25s
import jieba
from llama_index.core import QueryBundle
from llama_index.core.vector_stores.types import MetadataFilters
from llama_index.core.vector_stores.utils import build_metadata_filter_fn
from llama_index.retrievers.bm25 import BM25Retriever


class ChineseBM25Retriever(BM25Retriever):
    """BM25Retriever with jieba Chinese word segmentation for queries.

    The default bm25s token_pattern ``r"(?u)\\b\\w\\w+\\b"`` does not
    work for Chinese text because Chinese characters have no ``\\b``
    word boundaries.  This retriever pre-segments the query string with
    jieba before passing it to the underlying BM25 retriever so that
    tokenization matches the index-side segmentation.
    """

    def _retrieve(self, query_bundle):
        segmented = " ".join(jieba.cut(query_bundle.query_str))
        new_bundle = QueryBundle(query_str=segmented)
        return super()._retrieve(new_bundle)


class BM25Loader:
    """Loads a persisted bm25s.BM25 index and wraps it in a LlamaIndex
    ``BM25Retriever`` with the given metadata filters.

    ``persist_dir`` must point to the *index* directory (e.g.
    ``storage/bm25/bm25_index/``).  The companion metadata file
    ``bm25_metadata.json`` is expected one level up (alongside the
    index directory).

    The loader does NOT call ``index()`` -- it assumes the index has already
    been built and persisted (e.g. by the indexing pipeline's
    ``BM25Adapter``).
    """

    def __init__(self, *, persist_dir: Path, top_k: int) -> None:
        self.persist_dir = Path(persist_dir)
        self.top_k = top_k

    def load_filtered(self, filters: MetadataFilters) -> BM25Retriever:
        """Load the persisted BM25 and return a BM25Retriever with *filters*.

        Reads the companion ``bm25_metadata.json`` to reconstruct the
        corpus dicts that ``BM25Retriever`` requires for metadata-based
        filtering and text reconstruction.
        """
        loaded_bm25 = bm25s.BM25.load(str(self.persist_dir), load_corpus=False)

        # Reconstruct corpus from the companion metadata file.
        metadata_path = self.persist_dir.parent / "bm25_metadata.json"
        corpus: list[dict] = []
        if metadata_path.is_file():
            with open(metadata_path, encoding="utf-8") as f:
                corpus = json.load(f)

        retriever = ChineseBM25Retriever(
            existing_bm25=loaded_bm25,
            similarity_top_k=self.top_k,
            token_pattern=r"\S+",
        )

        # Bypass the built-in filter logic (which ran with corpus=None) and
        # re-apply filters after setting the corpus manually.
        retriever.corpus = corpus

        if filters and retriever.corpus:
            _corpus_dict = {
                corpus_token["node_id"]: corpus_token
                for corpus_token in retriever.corpus
            }
            _query_filter_fn = build_metadata_filter_fn(
                lambda node_id: _corpus_dict[node_id], filters
            )
            retriever.corpus_weight_mask = [
                int(_query_filter_fn(corpus_token["node_id"]))
                for corpus_token in retriever.corpus
            ]

        return retriever
