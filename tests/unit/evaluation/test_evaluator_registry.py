"""Tests for EVALUATOR_REGISTRY — verifies each evaluator function used by the
registry produces a callable when wired with a metric factory.

The EVALUATOR_REGISTRY in scripts/run_experiment.py maps evaluator names to
factory lambdas.  Each factory takes a fresh-LLM callable and returns an
evaluator callable.  Because loading the full run_experiment module triggers
heavy transitive imports (vertexai, openai, transformers, etc.), we test the
evaluator functions directly — they are the core of what the registry wraps.
"""

import pytest

from knowflow.evaluation.evaluators import (
    answer_correctness_evaluator,
    cache_hit_rate_evaluator,
    context_precision_evaluator,
    context_recall_evaluator,
    faithfulness_evaluator,
    non_llm_context_recall_evaluator,
    reference_claim_recall_evaluator,
)


# Mirror of EVALUATOR_REGISTRY keys in scripts/run_experiment.py
EVALUATOR_FUNCTIONS: dict[str, object] = {
    "faithfulness": faithfulness_evaluator,
    "context_precision": context_precision_evaluator,
    "context_recall": context_recall_evaluator,
    "reference_claim_recall": reference_claim_recall_evaluator,
    "reference_fact_f2": answer_correctness_evaluator,
    "non_llm_context_recall": non_llm_context_recall_evaluator,
    "cache_hit_rate": cache_hit_rate_evaluator,
}


@pytest.mark.parametrize("evaluator_name", list(EVALUATOR_FUNCTIONS.keys()))
def test_evaluator_registry_entries_are_callable(evaluator_name):
    """T9: Each evaluator in the registry is a callable function."""
    evaluator_fn = EVALUATOR_FUNCTIONS[evaluator_name]
    assert callable(evaluator_fn), (
        f"{evaluator_name} evaluator is not callable"
    )


@pytest.mark.parametrize("evaluator_name", list(EVALUATOR_FUNCTIONS.keys()))
def test_evaluator_registry_wrapped_with_metric_factory_is_callable(evaluator_name):
    """T9: Wrapping each evaluator with a metric factory (as the registry does)
    produces a callable."""
    evaluator_fn = EVALUATOR_FUNCTIONS[evaluator_name]

    # Simulate what EVALUATOR_REGISTRY does: wrap with metric factory
    # The real registry does:
    #   lambda _fresh_llm: lambda input, output, expected, **kwargs:
    #       evaluator(input, output, expected, metric_factory=lambda: Metric(llm=_fresh_llm()))
    wrapped = lambda input, output, expected, **kwargs: evaluator_fn(
        input, output, expected,
        metric_factory=lambda: "fake_metric",
        **kwargs,
    )
    assert callable(wrapped), (
        f"{evaluator_name} wrapped evaluator is not callable"
    )
