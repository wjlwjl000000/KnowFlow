"""Evaluation data models.

Defines RagasDatasetRow for CSV row validation and ExperimentTaskOutput
for the experiment task adapter output.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from knowflow.contracts.retrieval import CandidateNode
from knowflow.contracts.runtime import Citation


NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class RagasDatasetRow(BaseModel):
    """A single row of the Ragas-generated CSV dataset.

    Validates that reference_contexts is a valid JSON list.
    """

    user_input: NonEmptyText
    reference_contexts: str  # JSON string that must parse to a list
    reference: NonEmptyText
    persona_name: str
    query_style: str
    query_length: str
    synthesizer_name: str
    test_category: str
    source: str

    @field_validator("reference_contexts")
    @classmethod
    def validate_reference_contexts(cls, v: str) -> str:
        """Ensure reference_contexts is a valid JSON list."""
        parsed = json.loads(v)
        if not isinstance(parsed, list):
            raise ValueError("reference_contexts must be a JSON list")
        return v


class ExperimentTaskOutput(BaseModel):
    """Output model for the rag_task experiment adapter.

    Captures the relevant fields from RuntimeResult for evaluation.
    """

    model_config = ConfigDict(extra="forbid")

    answer: str
    response_type: Literal["grounded_answer", "partial_evidence", "no_evidence"]
    citations: list[Citation]
    selected_context: list[CandidateNode]


class AgenticTaskOutput(BaseModel):
    """Output model for the agentic_rag_task experiment adapter.

    Captures answer and sources from FinalAnswer for evaluation.
    """

    model_config = ConfigDict(extra="forbid")

    answer: str
    sources: list[str] | None
    cache_hit_rate: float | None = None
