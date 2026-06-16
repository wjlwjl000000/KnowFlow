"""Integration tests: Ask API delivers RuntimeResult through SSE.

Verifies the full HTTP-to-SSE pipeline: POST /api/ask creates a request,
the background task invokes RuntimeRAGService.ask(), and the result event
arrives via GET /api/ask/{id}/events with the correct shape.
"""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from knowflow.ask.api import router
from knowflow.ask.repository import AskRepository
from knowflow.ask.service import AskService
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.contracts.runtime import Citation, RuntimeResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_runtime_result() -> RuntimeResult:
    """Build a minimal valid RuntimeResult for testing SSE delivery."""
    return RuntimeResult(
        response_type="grounded_answer",
        answer="提交IT工单：在OA系统中进入IT工单模块，填写问题描述并选择紧急程度。",
        citations=[
            Citation(
                doc_id="e2b7815c",
                title="IT 工单处理规范",
                source_path="documents/05_it_ticket_policy.md",
                quote="提交IT工单：在OA系统中进入IT工单模块，填写问题描述并选择紧急程度。",
            )
        ],
        selected_context=[
            CandidateNode(
                content="提交IT工单：在OA系统中进入IT工单模块，填写问题描述并选择紧急程度。",
                metadata=NodeMetadata(
                    doc_id="e2b7815c",
                    title="IT 工单处理规范",
                    source_path="documents/05_it_ticket_policy.md",
                    status="active",
                    doc_type="process",
                    version="v1.0",
                    updated_at=date.today(),
                ),
                score=0.95,
            )
        ],
        total_tokens=200,
        latency_ms=180,
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def app() -> FastAPI:
    """FastAPI test app with mock RuntimeRAGService wired into AskService."""
    mock_rag = MagicMock()
    mock_rag.ask.return_value = _make_runtime_result()
    mock_rag.ask_async = AsyncMock(return_value=_make_runtime_result())
    repo = AskRepository(db_path=":memory:")
    service = AskService(repo=repo, runtime_rag=mock_rag)
    app = FastAPI()
    app.state.ask_service = service
    app.include_router(router)
    return app


# ---------------------------------------------------------------------------
# SSE helpers
# ---------------------------------------------------------------------------


def _post_question(app: FastAPI, question: str) -> str:
    """POST /api/ask and return the request_id."""
    client = TestClient(app)
    response = client.post("/api/ask", json={"question": question})
    assert response.status_code == 202
    return response.json()["request_id"]


def _wait_for_result_event(app: FastAPI, request_id: str) -> dict:
    """Stream SSE events until the completed result event, return its data dict."""
    client = TestClient(app)
    result_data: dict | None = None
    with client.stream("GET", f"/api/ask/{request_id}/events") as response:
        assert response.status_code == 200
        current_event: dict | None = None
        for line in response.iter_lines():
            if line.startswith("event: "):
                current_event = {"event": line[7:]}
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if current_event is not None:
                    if data.get("request_status") == "completed":
                        result_data = data
                        break
                    current_event = None
    if result_data is None:
        raise RuntimeError("No completed result event in SSE stream")
    return result_data


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_ask_api_delivers_runtime_result_through_sse(app: FastAPI) -> None:
    """POST creates a request; SSE stream delivers the RuntimeResult."""
    request_id = _post_question(app, "如何提交 IT 工单？")
    final_event = _wait_for_result_event(app, request_id)

    assert final_event["request_status"] == "completed"
    assert final_event["response_type"] == "grounded_answer"
    assert final_event["request_id"] == request_id
    assert len(final_event["answer"]) > 0
    assert len(final_event["citations"]) >= 1
    assert final_event["citations"][0]["doc_id"] == "e2b7815c"
