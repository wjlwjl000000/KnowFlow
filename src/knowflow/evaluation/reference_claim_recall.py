"""Reference claim coverage metric for answer evaluation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ragas.metrics.collections.base import BaseMetric
from ragas.metrics.collections.factual_correctness.util import (
    ClaimDecompositionInput,
    ClaimDecompositionOutput,
    ClaimDecompositionPrompt,
    NLIStatementInput,
    NLIStatementOutput,
    NLIStatementPrompt,
)
from ragas.metrics.result import MetricResult

if TYPE_CHECKING:
    from ragas.llms.base import InstructorBaseRagasLLM


class ReferenceClaimRecall(BaseMetric):
    """Score the fraction of reference claims entailed by the answer.

    The answer is never decomposed, so additional answer content cannot raise
    or lower the score. Faithfulness remains responsible for judging whether
    those additional claims are supported by retrieved evidence.
    """

    llm: "InstructorBaseRagasLLM"

    def __init__(
        self,
        llm: "InstructorBaseRagasLLM",
        name: str = "reference_claim_recall",
        **kwargs,
    ) -> None:
        self.llm = llm
        self.claim_prompt = ClaimDecompositionPrompt()
        self.nli_prompt = NLIStatementPrompt()
        super().__init__(name=name, **kwargs)

    async def ascore(self, response: str, reference: str) -> MetricResult:
        if not response:
            raise ValueError("response is missing. Please add response to the test sample.")
        if not reference:
            raise ValueError("reference is missing. Please add reference to the test sample.")

        claims = await self._reference_claims(reference)
        if not claims:
            return MetricResult(value=0.0)

        verdicts = await self._verify_reference_claims(claims, response)
        covered = sum(bool(statement.verdict) for statement in verdicts.statements)
        return MetricResult(value=covered / len(claims))

    async def _reference_claims(self, reference: str) -> list[str]:
        prompt_input = ClaimDecompositionInput(
            response=reference,
            atomicity="high",
            coverage="high",
        )
        result = await self.llm.agenerate(
            self.claim_prompt.to_string(prompt_input),
            ClaimDecompositionOutput,
        )
        return result.claims

    async def _verify_reference_claims(
        self, claims: list[str], response: str
    ) -> NLIStatementOutput:
        prompt_input = NLIStatementInput(context=response, statements=claims)
        return await self.llm.agenerate(
            self.nli_prompt.to_string(prompt_input),
            NLIStatementOutput,
        )
