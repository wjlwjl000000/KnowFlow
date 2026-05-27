"""Phoenix-compatible adapters for the four Ragas evaluation metrics."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


MetricFactory = Callable[[], Any]


def _context_contents(output: dict[str, Any]) -> list[str]:
    return [context["content"] for context in output["selected_context"]]


def _score(metric_factory: MetricFactory, **inputs: Any) -> float:
    return float(metric_factory().score(**inputs).value)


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
