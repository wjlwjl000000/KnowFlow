"""Experiment task adapter.

Provides rag_task(), which wraps a RuntimeRAGService.ask_async() call into the
format expected by Phoenix experiments and Ragas evaluation.
"""

from __future__ import annotations

import asyncio
from typing import Any

from knowflow.evaluation.models import AgenticTaskOutput, ExperimentTaskOutput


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


def agentic_rag_task(
    example: dict[str, Any],
    service: Any,
) -> dict[str, Any]:
    """Call AgenticRAGService.ask() and return a structured result for evaluation.

    Constructs answer from answerable + unanswerable, extracts sources as-is.
    """
    result = asyncio.run(service.ask(example["user_input"]))

    # Build answer: answerable + unanswerable (if present)
    answer = result.answerable
    if result.unanswerable:
        answer += "\n" + result.unanswerable

    return AgenticTaskOutput(
        answer=answer,
        sources=result.sources,
    ).model_dump(mode="json")
