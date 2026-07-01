"""Unit tests for Phoenix-compatible Ragas evaluator adapters."""

from types import SimpleNamespace

import pytest

from knowflow.evaluation.evaluators import (
    context_precision_evaluator,
    context_recall_evaluator,
    factual_correctness_evaluator,
    faithfulness_evaluator,
)


class FakeMetric:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def score(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(value=0.75)


class FakeAsyncClient:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class FakeMetricWithAsyncClient(FakeMetric):
    def __init__(self) -> None:
        super().__init__()
        self.client = FakeAsyncClient()


class FakeFailingAsyncClient:
    def __init__(self) -> None:
        self.close_attempted = False

    async def close(self) -> None:
        self.close_attempted = True
        raise RuntimeError("Event loop is closed")


class FakeMetricWithFailingAsyncClient(FakeMetric):
    def __init__(self) -> None:
        super().__init__()
        self.client = FakeFailingAsyncClient()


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


def test_factual_correctness_evaluator_returns_float() -> None:
    metric = FakeMetric()

    result = factual_correctness_evaluator(
        INPUT, OUTPUT, EXPECTED, metric_factory=lambda: metric
    )

    assert result == 0.75
    assert isinstance(result, float)
    assert metric.calls == [{
        "response": "每天 500 元。",
        "reference": "每天 500 元。",
    }]


def test_factual_correctness_evaluator_handles_missing_reference() -> None:
    metric = FakeMetric()

    with pytest.raises(KeyError):
        factual_correctness_evaluator(
            INPUT, OUTPUT, {}, metric_factory=lambda: metric
        )


def test_context_contents_uses_sources_when_present() -> None:
    from knowflow.evaluation.evaluators import _context_contents

    result = _context_contents({"sources": ["原文内容1", "原文内容2"]})
    assert result == ["原文内容1", "原文内容2"]


def test_context_contents_returns_empty_when_sources_is_empty_list() -> None:
    from knowflow.evaluation.evaluators import _context_contents

    result = _context_contents({"sources": []})
    assert result == []


def test_context_contents_falls_back_to_selected_context() -> None:
    from knowflow.evaluation.evaluators import _context_contents

    result = _context_contents({"selected_context": [{"content": "检索内容"}]})
    assert result == ["检索内容"]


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


def test_evaluator_closes_metric_async_client() -> None:
    metric = FakeMetricWithAsyncClient()

    result = faithfulness_evaluator(
        INPUT, OUTPUT, EXPECTED, metric_factory=lambda: metric
    )

    assert result == 0.75
    assert metric.client.closed is True


def test_evaluator_ignores_async_client_close_failure() -> None:
    metric = FakeMetricWithFailingAsyncClient()

    result = faithfulness_evaluator(
        INPUT, OUTPUT, EXPECTED, metric_factory=lambda: metric
    )

    assert result == 0.75
    assert metric.client.close_attempted is True
