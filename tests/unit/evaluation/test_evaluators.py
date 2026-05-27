"""Unit tests for Phoenix-compatible Ragas evaluator adapters."""

from types import SimpleNamespace

from knowflow.evaluation.evaluators import (
    answer_relevancy_evaluator,
    context_precision_evaluator,
    context_recall_evaluator,
    faithfulness_evaluator,
)


class FakeMetric:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def score(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(value=0.75)


INPUT = {"user_input": "差旅额度是多少？"}
OUTPUT = {
    "answer": "每天 500 元。",
    "selected_context": [{"content": "差旅补贴每天 500 元。"}],
}
EXPECTED = {
    "reference": "每天 500 元。",
    "reference_contexts": '["差旅补贴每天 500 元。"]',
}


def test_faithfulness_evaluator_returns_float_and_maps_context() -> None:
    metric = FakeMetric()

    result = faithfulness_evaluator(
        INPUT, OUTPUT, EXPECTED, metric_factory=lambda: metric
    )

    assert result == 0.75
    assert isinstance(result, float)
    assert metric.calls == [{
        "user_input": "差旅额度是多少？",
        "response": "每天 500 元。",
        "retrieved_contexts": ["差旅补贴每天 500 元。"],
    }]


def test_answer_relevancy_evaluator_returns_float() -> None:
    metric = FakeMetric()

    result = answer_relevancy_evaluator(
        INPUT, OUTPUT, EXPECTED, metric_factory=lambda: metric
    )

    assert result == 0.75
    assert metric.calls == [{
        "user_input": "差旅额度是多少？",
        "response": "每天 500 元。",
    }]


def test_context_precision_evaluator_uses_reference_answer() -> None:
    metric = FakeMetric()

    result = context_precision_evaluator(
        INPUT, OUTPUT, EXPECTED, metric_factory=lambda: metric
    )

    assert result == 0.75
    assert metric.calls == [{
        "user_input": "差旅额度是多少？",
        "reference": "每天 500 元。",
        "retrieved_contexts": ["差旅补贴每天 500 元。"],
    }]


def test_context_recall_evaluator_uses_reference_answer() -> None:
    metric = FakeMetric()

    result = context_recall_evaluator(
        INPUT, OUTPUT, EXPECTED, metric_factory=lambda: metric
    )

    assert result == 0.75
    assert metric.calls == [{
        "user_input": "差旅额度是多少？",
        "reference": "每天 500 元。",
        "retrieved_contexts": ["差旅补贴每天 500 元。"],
    }]
