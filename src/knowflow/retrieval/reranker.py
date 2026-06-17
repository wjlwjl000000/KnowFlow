"""Local ONNX cross-encoder reranker (bge-reranker-base)."""

from __future__ import annotations

import torch
from optimum.onnxruntime import ORTModelForSequenceClassification
from transformers import AutoTokenizer


class OnnxReranker:
    """Cross-encoder reranker using bge-reranker-base ONNX model.

    Scores (query, chunk) pairs via full cross-attention and returns
    results ordered by relevance score descending.
    """

    def __init__(self, model_path: str) -> None:
        self._tokenizer = AutoTokenizer.from_pretrained(model_path)
        self._model = ORTModelForSequenceClassification.from_pretrained(
            model_path, subfolder="onnx", file_name="model.onnx"
        )

    @torch.no_grad()
    def rerank(self, query: str, chunks: list[str]) -> list[tuple[int, float]]:
        """Return ``[(original_index, score), ...]`` sorted by score descending.

        Each chunk is scored as a (query, chunk) pair via the cross-encoder.
        """
        if not chunks:
            return []

        pairs = [[query, chunk] for chunk in chunks]
        inputs = self._tokenizer(
            pairs, padding=True, truncation=True, return_tensors="pt",
            max_length=512,
        )
        scores = self._model(**inputs, return_dict=True).logits.view(-1).float()
        # Sort by score descending, keep original indices
        ranked = sorted(
            enumerate(scores.tolist()), key=lambda x: x[1], reverse=True
        )
        return ranked
