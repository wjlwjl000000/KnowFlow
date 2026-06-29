"""Integration tests for the Ask API endpoints."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from knowflow.ask.api import router
from knowflow.ask.models import AskErrorEvent
from knowflow.ask.repository import AskRepository
from knowflow.ask.service import AskService
from knowflow.contracts.runtime import Citation, RuntimeResult
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from datetime import date


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_runtime_result() -> RuntimeResult:
    """Build a minimal valid RuntimeResult for testing."""
    return RuntimeResult(
        response_type="grounded_answer",
        answer="测试答案：请假需要OA审批。",
        citations=[
            Citation(
                doc_id="aaaaaaaa",
                title="请假制度",
                source_path="documents/leave.md",
                quote="请假需要OA审批",
            )
        ],
        selected_context=[
            CandidateNode(
                content="请假需要OA审批",
                metadata=NodeMetadata(
                    doc_id="aaaaaaaa",
                    title="请假制度",
                    source_path="documents/leave.md",
                    status="active",
                    doc_type="policy",
                    version="v1.0",
                    updated_at=date.today(),
                ),
                score=0.95,
            )
        ],
        total_tokens=150,
        latency_ms=320,
    )


def _read_sse_events(client: TestClient, path: str) -> list[dict]:
    """Read SSE events from a streaming endpoint into a list of parsed dicts."""
    events: list[dict] = []
    with client.stream("GET", path) as response:
        assert response.status_code == 200
        current_event: dict | None = None
        for line in response.iter_lines():
            if line.startswith("event: "):
                current_event = {"event": line[7:]}
            elif line.startswith("data: "):
                if current_event is not None:
                    current_event["data"] = json.loads(line[6:])
                    events.append(current_event)
                current_event = None
    return events


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_runtime_rag() -> MagicMock:
    """Mock RuntimeRAGService returning a valid result immediately."""
    mock = MagicMock()
    mock.ask.return_value = _make_runtime_result()
    mock.ask_async = AsyncMock(return_value=_make_runtime_result())
    return mock


@pytest.fixture
def app(mock_runtime_rag: MagicMock) -> FastAPI:
    """Create a FastAPI test app with in-memory repository and mock RAG."""
    repo = AskRepository(db_path=":memory:")
    service = AskService(repo=repo, runtime_rag=mock_runtime_rag)
    app = FastAPI()
    app.state.ask_service = service
    app.include_router(router)
    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    """TestClient wrapping the FastAPI test app."""
    return TestClient(app)


def _create_request(client: TestClient) -> str:
    """POST /api/ask and return the request_id."""
    response = client.post("/api/ask", json={"question": "差旅报销需要什么材料？"})
    assert response.status_code == 202
    data = response.json()
    assert data["request_status"] == "running"
    return data["request_id"]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_post_ask_returns_202_running_request(client: TestClient) -> None:
    response = client.post(
        "/api/ask", json={"question": "差旅报销需要什么材料？"}
    )
    assert response.status_code == 202
    data = response.json()
    assert data["request_status"] == "running"
    assert "request_id" in data


def test_post_ask_rejects_empty_question(client: TestClient) -> None:
    response = client.post("/api/ask", json={"question": ""})
    assert response.status_code == 422


def test_events_emits_status_trace_and_result(
    client: TestClient, mock_runtime_rag: MagicMock
) -> None:
    request_id = _create_request(client)
    events = _read_sse_events(client, f"/api/ask/{request_id}/events")

    status_events = [e for e in events if e["event"] == "status"]
    result_events = [e for e in events if e["event"] == "result"]

    assert len(status_events) >= 1
    assert len(result_events) == 1

    # First status event should be "queued"
    assert status_events[0]["data"] == {
        "request_id": request_id,
        "request_status": "running",
        "stage": "queued",
    }

    # A trace event should be emitted
    assert any(e["event"] == "trace" for e in events)

    assert result_events[0]["data"]["request_status"] == "completed"
    assert result_events[0]["data"]["request_id"] == request_id
    assert result_events[0]["data"]["answer"] == "测试答案：请假需要OA审批。"


def test_error_event_rejects_invalid_request_status() -> None:
    with pytest.raises(ValidationError):
        AskErrorEvent(
            request_id="test",
            request_status="completed",
            error_type="llm_error",
            message="失败",
            stage="retrieving",
            retryable=True,
        )
