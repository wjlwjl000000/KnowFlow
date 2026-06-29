"""Local ONNX embedding adapter for llama_index and ragas.

Uses onnxruntime + HuggingFace tokenizer to load a BERT-style ONNX model
(e.g. bge-large-zh-v1.5) and exposes it as:
- a llama_index BaseEmbedding (LocalONNXEmbedding)
- a ragas modern BaseRagasEmbedding (RagasLocalEmbedding)
"""

from __future__ import annotations

import sys
from typing import Any, List, Optional

import numpy as np
from llama_index.core.base.embeddings.base import BaseEmbedding, Embedding

# -- compat shim: ragas 0.4.3 imports ChatVertexAI from the old
#    langchain_community.chat_models.vertexai path.  langchain-community
#    >=0.3 moved it into langchain-google-vertexai.  Bridge the old path
#    so ragas resolves without downgrading langchain-community. ----------
if "langchain_community.chat_models.vertexai" not in sys.modules:
    from langchain_google_vertexai.chat_models import (  # type: ignore[import-not-found]
        ChatVertexAI,
    )

    _shim = type(sys)("langchain_community.chat_models.vertexai")
    _shim.ChatVertexAI = ChatVertexAI
    sys.modules["langchain_community.chat_models.vertexai"] = _shim
# ----------------------------------------------------------------------

from ragas.embeddings.base import BaseRagasEmbedding


class LocalONNXEmbedding(BaseEmbedding):
    """llama_index BaseEmbedding backed by a local ONNX model.

    Parameters
    ----------
    model_path : str
        Path to the directory containing config.json, tokenizer files, and
        the ``onnx/`` subdirectory with ``model.onnx``.
    embed_batch_size : int
        Maximum batch size for embedding calls (default 32).
    max_length : int
        Maximum token length (default 512).
    """

    # BGE Chinese instruction prefix for queries
    _QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："

    _model_path: str
    _max_length: int = 512
    _tokenizer: Any = None
    _session: Any = None

    def __init__(
        self,
        model_path: str,
        embed_batch_size: int = 32,
        max_length: int = 512,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model_name=f"local-onnx:{model_path}",
            embed_batch_size=embed_batch_size,
            **kwargs,
        )
        self._model_path = model_path
        self._max_length = max_length
        self._init_model()

    def _init_model(self) -> None:
        import os
        import onnxruntime as ort
        from transformers import AutoTokenizer

        self._tokenizer = AutoTokenizer.from_pretrained(self._model_path)
        onnx_path = os.path.join(self._model_path, "onnx", "model.onnx")
        sess_options = ort.SessionOptions()
        sess_options.intra_op_num_threads = 4
        sess_options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(onnx_path, sess_options)

    # ------------------------------------------------------------------
    # Required abstract methods
    # ------------------------------------------------------------------

    def _get_query_embedding(self, query: str) -> Embedding:
        """Embed a query with BGE instruction prefix."""
        instructed = self._QUERY_INSTRUCTION + query
        return self._get_text_embedding(instructed)

    async def _aget_query_embedding(self, query: str) -> Embedding:
        return self._get_query_embedding(query)

    def _get_text_embedding(self, text: str) -> Embedding:
        result = self._embed_batch([text])
        return result[0]

    def _get_text_embeddings(self, texts: List[str]) -> List[Embedding]:
        """Batch embed *texts* — this is called by the parent's
        ``get_text_embedding_batch`` for each sub-batch."""
        return self._embed_batch(texts)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _embed_batch(self, texts: List[str]) -> List[Embedding]:
        """Tokenize + infer + pool + normalize a single batch."""
        inputs = self._tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=self._max_length,
            return_tensors="np",
        )

        outputs = self._session.run(
            None,
            {
                "input_ids": inputs["input_ids"].astype(np.int64),
                "attention_mask": inputs["attention_mask"].astype(np.int64),
                "token_type_ids": np.zeros_like(inputs["input_ids"], dtype=np.int64),
            },
        )

        token_embeddings = outputs[0]  # (batch, seq_len, hidden)
        attention_mask = inputs["attention_mask"]

        # Mean pooling
        mask_expanded = np.expand_dims(attention_mask, axis=-1)
        summed = (token_embeddings * mask_expanded).sum(axis=1)
        counts = np.maximum(mask_expanded.sum(axis=1), 1e-9)
        embeddings = summed / counts

        # L2 normalize
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        embeddings = (embeddings / np.maximum(norms, 1e-12)).astype(np.float32)

        return [emb.tolist() for emb in embeddings]

    @classmethod
    def class_name(cls) -> str:
        return "LocalONNXEmbedding"


class RagasLocalEmbedding(BaseRagasEmbedding):
    """Modern ragas ``BaseRagasEmbedding`` adapter for LocalONNXEmbedding.

    ragas 0.4.x collections metrics (AnswerRelevancy, Faithfulness, etc.)
    reject legacy wrappers like ``LlamaIndexEmbeddingsWrapper``.  This class
    implements the modern ``BaseRagasEmbedding`` interface so the local ONNX
    model can be used directly with those metrics.

    Parameters
    ----------
    model_path : str
        Path to the directory containing config.json, tokenizer files, and
        the ``onnx/`` subdirectory with ``model.onnx``.
    embed_batch_size : int
        Maximum batch size for embedding calls (default 32).
    max_length : int
        Maximum token length (default 512).
    """

    def __init__(
        self,
        model_path: str,
        embed_batch_size: int = 32,
        max_length: int = 512,
    ) -> None:
        super().__init__()
        self._onnx = LocalONNXEmbedding(
            model_path,
            embed_batch_size=embed_batch_size,
            max_length=max_length,
        )

    def embed_text(self, text: str, **kwargs: Any) -> List[float]:
        return self._onnx.get_text_embedding(text)

    async def aembed_text(self, text: str, **kwargs: Any) -> List[float]:
        return self._onnx.get_text_embedding(text)

    def embed_texts(self, texts: List[str], **kwargs: Any) -> List[List[float]]:
        return self._onnx.get_text_embedding_batch(texts)
