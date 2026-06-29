"""Runtime internal models.

LLMAnswerDecision is the structured output schema used inside
RuntimeRAGService.  It is NOT part of the public contracts module.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LLMAnswerDecision(BaseModel):
    """Structured output returned by the LLM for each ask() invocation.

    The service validates this output before assembling a RuntimeResult:
    - grounded_answer: answer non-empty, used_context_indices non-empty and valid
    - partial_evidence: answer == "" and used_context_indices == []
    """

    model_config = ConfigDict(extra="forbid")

    response_type: Literal["grounded_answer", "partial_evidence"]
    answer: str = Field(default="")
    used_context_indices: list[int] = Field(default_factory=list)
