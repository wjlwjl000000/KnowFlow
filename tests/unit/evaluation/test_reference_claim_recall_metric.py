import asyncio
from unittest.mock import patch

import knowflow._compat  # noqa: F401
from ragas.metrics.collections.base import BaseMetric
from ragas.metrics.collections.factual_correctness.util import (
    ClaimDecompositionOutput,
    NLIStatementOutput,
    StatementFaithfulnessAnswer,
)

from knowflow.evaluation.reference_claim_recall import ReferenceClaimRecall


class FakeLLM:
    def __init__(self) -> None:
        self.output_models: list[type] = []

    async def agenerate(self, prompt, output_model):
        self.output_models.append(output_model)
        if output_model is ClaimDecompositionOutput:
            return ClaimDecompositionOutput(claims=["claim one", "claim two"])
        return NLIStatementOutput(
            statements=[
                StatementFaithfulnessAnswer(
                    statement="claim one", reason="covered", verdict=1
                ),
                StatementFaithfulnessAnswer(
                    statement="claim two", reason="missing", verdict=0
                ),
            ]
        )


def test_scores_reference_claims_without_decomposing_answer() -> None:
    llm = FakeLLM()
    with patch.object(BaseMetric, "_validate_llm"):
        metric = ReferenceClaimRecall(llm=llm)

    result = asyncio.run(
        metric.ascore(
            response="claim one plus unrelated but grounded detail",
            reference="claim one and claim two",
        )
    )

    assert result.value == 0.5
    assert llm.output_models == [ClaimDecompositionOutput, NLIStatementOutput]
