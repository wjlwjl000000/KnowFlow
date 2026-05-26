"""Ragas evaluators for the experiment pipeline.

Provides four evaluator factory functions that return Ragas metric instances:
faithfulness, answer_relevancy, context_precision, and context_recall.
"""

from __future__ import annotations

from ragas.metrics import (
    answer_relevancy,
    context_precision,
    context_recall,
    faithfulness,
)


def faithfulness_evaluator():
    """Return the Ragas faithfulness metric."""
    return faithfulness


def answer_relevancy_evaluator():
    """Return the Ragas answer_relevancy metric."""
    return answer_relevancy


def context_precision_evaluator():
    """Return the Ragas context_precision metric."""
    return context_precision


def context_recall_evaluator():
    """Return the Ragas context_recall metric."""
    return context_recall
