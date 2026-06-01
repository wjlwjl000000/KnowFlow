"""Phoenix-compatible adapters for the four Ragas evaluation metrics."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from typing import Any


MetricFactory = Callable[[], Any]


def _context_contents(output: dict[str, Any]) -> list[str]:
    return [context["content"] for context in output["selected_context"]]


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


def _score(metric_factory: MetricFactory, **inputs: Any) -> float:
    metric = metric_factory()
    try:
        return float(metric.score(**inputs).value)
    finally:
        _close_metric_clients(metric)


def faithfulness_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> float:
    """Score whether the answer is supported by its retrieved contexts."""
    return _score(
        metric_factory,
        user_input=input["user_input"],
        response=output["answer"],
        retrieved_contexts=_context_contents(output),
    )


def answer_relevancy_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> float:
    """Score whether the answer addresses the question."""
    return _score(
        metric_factory,
        user_input=input["user_input"],
        response=output["answer"],
    )


def context_precision_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> float:
    """Score precision of retrieved contexts against the reference answer."""
    return _score(
        metric_factory,
        user_input=input["user_input"],
        reference=expected["reference"],
        retrieved_contexts=_context_contents(output),
    )


def context_recall_evaluator(
    input: dict[str, Any],
    output: dict[str, Any],
    expected: dict[str, Any],
    *,
    metric_factory: MetricFactory,
    **kwargs: Any,
) -> float:
    """Score recall of retrieved contexts against the reference answer."""
    return _score(
        metric_factory,
        user_input=input["user_input"],
        reference=expected["reference"],
        retrieved_contexts=_context_contents(output),
    )
