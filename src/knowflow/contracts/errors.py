"""Error contracts are introduced with the Ask API boundary."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ErrorPayload(BaseModel):
    """Shared error model used across service boundaries."""

    model_config = ConfigDict(extra="forbid")

    error_type: Literal["llm_error", "retrieval_error", "context_too_long", "internal_error"]
    message: str
    retryable: bool
