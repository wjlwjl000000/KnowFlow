"""Unit tests for evaluation evaluators."""

from knowflow.evaluation.evaluators import (
    answer_relevancy_evaluator,
    context_precision_evaluator,
    context_recall_evaluator,
    faithfulness_evaluator,
)


def test_faithfulness_evaluator_is_ragas_metric():
    """faithfulness_evaluator returns a Ragas metric instance with a name."""
    evaluator = faithfulness_evaluator()
    assert evaluator is not None
    assert hasattr(evaluator, "name")
    assert evaluator.name == "faithfulness"


def test_answer_relevancy_evaluator_is_ragas_metric():
    """answer_relevancy_evaluator returns a Ragas metric instance."""
    evaluator = answer_relevancy_evaluator()
    assert evaluator is not None
    assert hasattr(evaluator, "name")
    assert evaluator.name == "answer_relevancy"


def test_context_precision_evaluator_is_ragas_metric():
    """context_precision_evaluator returns a Ragas metric instance."""
    evaluator = context_precision_evaluator()
    assert evaluator is not None
    assert hasattr(evaluator, "name")
    assert evaluator.name == "context_precision"


def test_context_recall_evaluator_is_ragas_metric():
    """context_recall_evaluator returns a Ragas metric instance."""
    evaluator = context_recall_evaluator()
    assert evaluator is not None
    assert hasattr(evaluator, "name")
    assert evaluator.name == "context_recall"
