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
    """Call AgenticRAGService.ask() and return a structured result for evaluation."""
    result = asyncio.run(service.ask(example["user_input"]))

    answer_parts = [result.answerable] if result.answerable else []
    if result.unanswerable:
        answer_parts.append(result.unanswerable)

    cache_stats = getattr(service, "last_cache_stats", None) or {}
    if not isinstance(cache_stats, dict):
        cache_stats = {}
    cache_hit_rate = cache_stats.get("cache_hit_rate")
    hit_rate = cache_hit_rate / 100 if cache_hit_rate is not None else None

    ans_preview = result.answerable[:100] if result.answerable else ""
    sources_n = len(result.sources or [])
    unans = "set" if result.unanswerable else "None"
    print(
        f"[eval] answer_len={len(result.answerable)}, "
        f"answer_preview={ans_preview!r}, "
        f"unanswerable={unans}, "
        f"sources={sources_n}, "
        f"cache_hit={hit_rate}"
    )

    return AgenticTaskOutput(
        answer="\n".join(answer_parts),
        sources=result.sources,
        cache_hit_rate=hit_rate,
    ).model_dump(mode="json")
