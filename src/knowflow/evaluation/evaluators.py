"""Phoenix-compatible adapters for the four Ragas evaluation metrics."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from typing import Any


MetricFactory = Callable[[], Any]


def _context_contents(output: dict[str, Any]) -> list[str]:
    # AgenticRAG path: sources already contains raw content strings
    if output.get("sources") is not None:
        return output["sources"]
    # RuntimeRAG path (existing logic)
    if "selected_context" in output:
        return [context["content"] for context in output["selected_context"]]
    return []


def _close_async_client(obj: Any) -> None:
    close = getattr(obj, "close", None)
    if not callable(close) or not inspect.iscoroutinefunction(close):
        return
    try:
        asyncio.run(close())
    except RuntimeError:
        return


def _close_metric_clients(metric: Any) -> None:
    targets = [
        metric,
        getattr(metric, "client", None),
        getattr(metric, "llm", None),
        getattr(getattr(metric, "llm", None), "client", None),
        getattr(getattr(getattr(metric, "llm", None), "client", None), "client", None),
        getattr(metric, "embeddings", None),
        getattr(getattr(metric, "embeddings", None), "client", None),
    ]
    seen: set[int] = set()
    for target in targets:
        if target is None or id(target) in seen:
            continue
        seen.add(id(target))
        _close_async_client(target)


def _score(metric_factory: MetricFactory, **inputs: Any) -> tuple[float, str]:
    metric = metric_factory()
    # Metrics with a sync .score() method (LLM-based) return a MetricResult
    # with .value (float) and .reason (str).
    if hasattr(metric, "score"):
        result = metric.score(**inputs)
        reason = getattr(result, "reason", "") or ""
        return float(result.value), str(reason)
    # SingleTurnMetric subclasses (e.g. NonLLMContextRecall) only expose
    # _ascore(row, callbacks) which returns float directly — no reason.
    return float(asyncio.run(metric._ascore(row=inputs, callbacks=None))), ""


def faithfulness_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> dict:
    """Score whether the answer is supported by its retrieved contexts."""
    score, reason = _score(
        metric_factory,
        user_input=input["user_input"],
        response=output["answer"],
        retrieved_contexts=_context_contents(output),
    )
    return {"score": score, "explanation": reason}


def factual_correctness_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> dict:
    """Score factual recall of answer against reference answer."""
    metric = metric_factory()
    try:
        result = metric.score(
            response=output["answer"],
            reference=expected["reference"],
        )
        reason = getattr(result, "reason", "") or ""
        return {"score": float(result.value), "explanation": str(reason)}
    finally:
        _close_metric_clients(metric)


def context_precision_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> dict:
    """Score precision of retrieved contexts against the reference answer."""
    score, reason = _score(
        metric_factory,
        user_input=input["user_input"],
        reference=expected["reference"],
        retrieved_contexts=_context_contents(output),
    )
    return {"score": score, "explanation": reason}


def context_recall_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> dict:
    """Score recall of retrieved contexts against the reference **answer**.

    Uses LLM-based ContextRecall: breaks the reference answer into claims
    and checks whether each claim can be attributed to the retrieved
    contexts.  Evaluates "can the retrieved chunks support the expected
    answer?" — NOT "were the expected chunks retrieved?".
    """
    score, reason = _score(
        metric_factory,
        user_input=input["user_input"],
        reference=expected["reference"],
        retrieved_contexts=_context_contents(output),
    )
    return {"score": score, "explanation": reason}


def non_llm_context_recall_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> float:
    """Score what fraction of golden reference contexts were actually retrieved.

    Uses NonLLMContextRecall: for each reference_context (golden chunk),
    checks whether at least one retrieved context exceeds the string
    similarity threshold (default 0.5).  No LLM required.

    Evaluates "did we retrieve the expected chunks?" — traditional IR recall.
    """
    return _score(
        metric_factory,
        retrieved_contexts=_context_contents(output),
        reference_contexts=expected["reference_contexts"],
    )


def cache_hit_rate_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    **kwargs: Any,
) -> float:
    """Return the agent LLM cache hit rate (0-1) for this request.

    No LLM required — reads directly from AgenticTaskOutput.cache_hit_rate.
    """
    return float(output.get("cache_hit_rate", 0.0))
