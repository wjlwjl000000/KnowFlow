"""Local ONNX cross-encoder reranker (bge-reranker-base) as LlamaIndex postprocessor.

Wrapped as a ``BaseNodePostprocessor`` so OpenInference automatically captures
every chunk's rerank score in Phoenix traces — no manual span management needed.
"""

from __future__ import annotations

import torch
from llama_index.core.postprocessor.types import BaseNodePostprocessor
from llama_index.core.schema import NodeWithScore, QueryBundle
from optimum.onnxruntime import ORTModelForSequenceClassification
from transformers import AutoTokenizer


class OnnxReranker(BaseNodePostprocessor):
    """Cross-encoder reranker using bge-reranker-base ONNX model.

    Scores (query, chunk) pairs via full cross-attention and returns
    nodes ordered by relevance score descending.
    """

    def __init__(self, model_path: str) -> None:
        super().__init__()
        self._tokenizer = AutoTokenizer.from_pretrained(model_path)
        self._model = ORTModelForSequenceClassification.from_pretrained(
            model_path, subfolder="onnx", file_name="model.onnx"
        )

    @classmethod
    def class_name(cls) -> str:
        return "OnnxReranker"

    @torch.no_grad()
    def _postprocess_nodes(
        self,
        nodes: list[NodeWithScore],
        query_bundle: QueryBundle | None = None,
    ) -> list[NodeWithScore]:
        """Rerank nodes by cross-encoder relevance score descending."""
        if not nodes or query_bundle is None:
            return nodes

        query = query_bundle.query_str
        chunks = [node.get_content() for node in nodes]

        pairs = [[query, chunk] for chunk in chunks]
        inputs = self._tokenizer(
            pairs, padding=True, truncation=True, return_tensors="pt",
            max_length=512,
        )
        scores = self._model(**inputs, return_dict=True).logits.view(-1).float()

        for node, score in zip(nodes, scores.tolist()):
            node.score = score

        nodes.sort(key=lambda n: n.score or 0, reverse=True)
        return nodes
