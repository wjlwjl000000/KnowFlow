"""Experiment task adapter.

Provides rag_task(), which wraps a RuntimeRAGService.ask_async() call into the
format expected by Phoenix experiments and Ragas evaluation.
"""

from __future__ import annotations

import asyncio
from typing import Any

from knowflow.evaluation.models import ExperimentTaskOutput


def rag_task(
    example: dict[str, Any],
    runtime: Any,
) -> dict[str, Any]:
    """Call runtime.ask_async() and return a structured result for evaluation.

    Uses ask_async() to benefit from query rewriting and dual-path retrieval.
    """
    result = asyncio.run(runtime.ask_async(example["user_input"]))
    return ExperimentTaskOutput(
        answer=result.answer,
        response_type=result.response_type,
        citations=result.citations,
        selected_context=result.selected_context,
    ).model_dump(mode="json")
