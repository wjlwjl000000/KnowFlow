"""Evaluation data models.

Defines RagasDatasetRow for CSV row validation and ExperimentTaskOutput
for the experiment task adapter output.
"""

from __future__ import annotations

import json

from pydantic import BaseModel, Field, field_validator


class RagasDatasetRow(BaseModel):
    """A single row of the Ragas-generated CSV dataset.

    Validates that reference_contexts is a valid JSON list.
    """

    user_input: str = Field(min_length=1)
    reference_contexts: str  # JSON string that must parse to a list
    reference: str = Field(min_length=1)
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

    answer: str
    response_type: str
    citations: list
    selected_context: list  # serialized CandidateNode dicts
