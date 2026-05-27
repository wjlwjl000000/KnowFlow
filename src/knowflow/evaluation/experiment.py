"""Experiment task adapter.

Provides rag_task(), which wraps a RuntimeRAGService.ask() call into the
format expected by Phoenix experiments and Ragas evaluation.
"""

from __future__ import annotations

from typing import Any

from knowflow.evaluation.models import ExperimentTaskOutput


def rag_task(
    example: dict[str, Any],
    runtime: Any,
) -> dict[str, Any]:
    """Call runtime.ask() and return a structured result for evaluation.

    Parameters
    ----------
    example:
        A dataset example dict. Must contain ``user_input``.
    runtime:
        A RuntimeRAGService instance with an ``ask(question) -> RuntimeResult`` method.

    Returns
    -------
    dict
        Structured output matching ExperimentTaskOutput schema.
    """
    result = runtime.ask(example["user_input"])
    return ExperimentTaskOutput(
        answer=result.answer,
        response_type=result.response_type,
        citations=result.citations,
        selected_context=result.selected_context,
    ).model_dump(mode="json")
