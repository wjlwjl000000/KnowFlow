"""FastAPI routes for the Ask API.

- ``POST /api/ask`` — accept a new question, returns 202 with request_id.
- ``GET  /api/ask/{request_id}/events`` — SSE stream of status/trace/result.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import StreamingResponse

from knowflow.ask.models import AskAccepted, AskRequest
from knowflow.ask.service import AskService

router = APIRouter()


def _get_service(request: Request) -> AskService:
    """Dependency that retrieves the AskService from app state."""
    return request.app.state.ask_service  # type: ignore[no-any-return]


@router.post("/api/ask", status_code=202)
async def create_ask(
    payload: AskRequest,
    background_tasks: BackgroundTasks,
    service: AskService = Depends(_get_service),
) -> AskAccepted:
    """Accept a question for async processing.

    Returns 202 with the request_id immediately.  The RAG pipeline runs in a
    background task; clients should stream ``/api/ask/{request_id}/events``
    for progress and results.
    """
    record = service.create(payload.question, mode=payload.mode)
    background_tasks.add_task(service.run, record.request_id, payload.question, mode=payload.mode)
    return AskAccepted(
        request_id=record.request_id,
        request_status="running",
    )


@router.get("/api/ask/{request_id}/events")
async def stream_events(
    request_id: str,
    service: AskService = Depends(_get_service),
) -> StreamingResponse:
    """SSE endpoint streaming status, trace, result, and error events."""
    return StreamingResponse(
        service.events(request_id),
        media_type="text/event-stream",
    )
