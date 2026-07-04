"""Ask API models — request, response, SSE event, and persistence contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


class AskRequest(BaseModel):
    """Incoming ask request body."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1)
    mode: str = Field(default="runtime_rag")


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------


class AskAccepted(BaseModel):
    """Returned immediately after a question is accepted for processing."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    request_status: Literal["running"]


# ---------------------------------------------------------------------------
# SSE events
# ---------------------------------------------------------------------------


class StatusEvent(BaseModel):
    """Emitted at every pipeline stage transition."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    request_status: Literal["running", "completed", "failed"]
    stage: Literal["queued", "retrieving", "selecting_context", "building_prompt", "generating", "researching", "synthesizing"]


class TraceEvent(BaseModel):
    """Emitted once with the Phoenix trace URL."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    trace_url: str


class ResultEvent(BaseModel):
    """Emitted when processing completes successfully."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    request_status: Literal["completed"]
    mode: str
    response_type: str = ""
    answer: str
    citations: list = []
    unanswerable: str | None = None
    sources: list | None = None
    total_tokens: int = 0
    latency_ms: int = 0


class AskErrorEvent(BaseModel):
    """Emitted when processing fails.

    ``request_status`` MUST be ``"failed"`` — the model enforces this via
    a Literal type so that constructing an error event with any other status
    raises a ``ValidationError``.
    """

    model_config = ConfigDict(extra="forbid")

    request_id: str
    request_status: Literal["failed"]
    error_type: str
    message: str
    stage: str
    retryable: bool


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


class AskRequestRecord(BaseModel):
    """Row in the ``ask_requests`` SQLite table."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    request_status: str
    mode: str = "runtime_rag"
    stage: str | None
    trace_ref_json: str | None
    answer_json: str | None
    error_json: str | None
    created_at: str
    updated_at: str
