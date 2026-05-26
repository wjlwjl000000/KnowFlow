"""KnowFlow runtime data contracts.

Defines Citation and RuntimeResult, the canonical output contracts shared
by the Ask API and the Evaluation pipeline.  RuntimeResult enforces
response-type consistency via a model_validator.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from knowflow.contracts.retrieval import CandidateNode

#: Prefix prepended to the answer when the LLM returns partial_evidence.
PARTIAL_PREFIX = (
    "## 部分证据\n\n"
    "检索到的信息不足以完整、可靠地回答您的问题，以下内容供您参考：\n\n"
)


class Citation(BaseModel):
    """A tracked citation linking a claim in the answer to a source document."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    source_path: str = Field(min_length=1)
    quote: str = Field(min_length=1)


class RuntimeResult(BaseModel):
    """The canonical output of the RuntimeRAGService.ask() flow.

    Enforces structural invariants: grounded_answer must carry an answer
    and citations; partial_evidence must carry citations whose quotes all
    appear inside the assembled answer; no_evidence must be empty across
    all payload fields.
    """

    model_config = ConfigDict(extra="forbid")

    response_type: Literal["grounded_answer", "partial_evidence", "no_evidence"]
    answer: str
    citations: list[Citation]
    selected_context: list[CandidateNode]
    total_tokens: int
    latency_ms: int

    @model_validator(mode="after")
    def validate_response_consistency(self) -> "RuntimeResult":
        if self.response_type == "grounded_answer":
            if not self.answer:
                raise ValueError(
                    "grounded_answer: answer must not be empty"
                )
            if not self.citations:
                raise ValueError(
                    "grounded_answer: citations must not be empty"
                )
            if not self.selected_context:
                raise ValueError(
                    "grounded_answer: selected_context must not be empty"
                )
            for citation in self.citations:
                if citation.quote not in self.answer:
                    raise ValueError(
                        f"grounded_answer: citation quote must appear in answer. "
                        f"quote={citation.quote!r}"
                    )

        elif self.response_type == "partial_evidence":
            if not self.answer:
                raise ValueError(
                    "partial_evidence: answer must not be empty"
                )
            for citation in self.citations:
                if citation.quote not in self.answer:
                    raise ValueError(
                        f"partial_evidence: citation quote must appear in answer. "
                        f"quote={citation.quote!r}"
                    )

        elif self.response_type == "no_evidence":
            if self.answer:
                raise ValueError(
                    "no_evidence: answer must be empty"
                )
            if self.citations:
                raise ValueError(
                    "no_evidence: citations must be empty"
                )
            if self.selected_context:
                raise ValueError(
                    "no_evidence: selected_context must be empty"
                )

        return self
