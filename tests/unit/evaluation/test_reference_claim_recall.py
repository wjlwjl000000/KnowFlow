from types import SimpleNamespace

from knowflow.evaluation.evaluators import reference_claim_recall_evaluator


class FakeMetric:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def score(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(value=0.75)


def test_scores_only_reference_claim_coverage() -> None:
    metric = FakeMetric()

    result = reference_claim_recall_evaluator(
        {"user_input": "????????"},
        {"answer": "?? 500 ?????????"},
        {"reference": "?? 500 ??"},
        metric_factory=lambda: metric,
    )

    assert result == {"score": 0.75, "explanation": ""}
    assert metric.calls == [{
        "response": "?? 500 ?????????",
        "reference": "?? 500 ??",
    }]
