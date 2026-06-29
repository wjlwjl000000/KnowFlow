"""KnowFlow retrieval data contracts.

Defines NodeMetadata: the canonical set of metadata fields attached to every
LlamaIndex node produced by the indexing pipeline.  This contract validates
the seven required fields but does NOT wrap LlamaIndex node objects.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class NodeMetadata(BaseModel):
    """Canonical metadata attached to every chunked node in the knowledge base.

    The seven fields mirror the document registry fields plus ``source_path``
    so that each node can be traced back to its source document.
    """

    model_config = ConfigDict(extra="forbid")

    doc_id: str = Field(pattern=r"^[0-9a-f]{8}$")
    title: str = Field(min_length=1)
    source_path: str = Field(min_length=1)
    status: Literal["active", "inactive"]
    doc_type: Literal["policy", "process", "faq", "api_reference", "other"]
    version: str = Field(min_length=1)
    updated_at: date
    header_path: str = Field(default="")


class CandidateNode(BaseModel):
    """A single retrieval result with validated metadata.

    Wraps content, metadata, and an optional relevance score.  Every
    third-party retriever result must be converted to a ``CandidateNode``
    at the retrieval service boundary so that downstream consumers always
    receive validated data.
    """

    content: str = Field(min_length=1)
    metadata: NodeMetadata
    score: float | None = None

    @field_validator("score")
    @classmethod
    def _score_must_be_finite_or_none(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError(
                f"score must be a finite number or None, got {v!r}"
            )
        return v
