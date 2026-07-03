"""AskService: orchestrates ask requests with SSE streaming.

Each request gets an ``asyncio.Queue`` per request that buffers SSE events.
``create`` (called from the POST handler) creates the queue and DB record.
``run`` (background task) executes the RAG / AgenticRAG pipeline, pushes
structured events into the queue, and signals completion with a ``None``
sentinel.
``events`` (async generator) reads from the queue and yields SSE-formatted
strings.

Supports two modes:
- ``runtime_rag``: single-pass retrieval → generation (RuntimeRAGService)
- ``agentic_rag``: iterative LLM-driven research (AgenticRAGService)
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, Literal

from knowflow.ask.models import (
    AskErrorEvent,
    AskRequestRecord,
    ResultEvent,
    StatusEvent,
    TraceEvent,
)
from knowflow.ask.repository import AskRepository
from knowflow.contracts.errors import ErrorPayload


class AskService:
    """Orchestrates an ask request from creation through SSE streaming.

    Supports two modes:
    - ``runtime_rag``: single-pass retrieval → generation (RuntimeRAGService)
    - ``agentic_rag``: iterative LLM-driven research (AgenticRAGService)
    """

    def __init__(
        self,
        *,
        repo: AskRepository,
        runtime_rag,  # RuntimeRAGService
        agentic_rag=None,  # AgenticRAGService | None
        phoenix=None,  # PhoenixIntegration | None
    ) -> None:
        self._repo = repo
        self._runtime_rag = runtime_rag
        self._agentic_rag = agentic_rag
        self._phoenix = phoenix
        #: Per-request queue: request_id -> asyncio.Queue of (event_type, data_dict)
        self._queues: dict[str, asyncio.Queue[Any]] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def create(self, question: str, mode: str = "runtime_rag") -> AskRequestRecord:
        """Create a DB record and an asyncio.Queue for *question*."""
        request_id = uuid.uuid4().hex
        record = self._repo.create(request_id, mode=mode)
        self._queues[request_id] = asyncio.Queue()
        return record

    async def run(
        self, request_id: str, question: str, mode: str = "runtime_rag"
    ) -> None:
        """Execute the RAG pipeline as a background task.

        Dispatches to the appropriate service based on *mode*.
        Pushes structured ``(event_type, data_dict)`` tuples, then ``None``.
        """
        if mode == "agentic_rag":
            await self._run_agentic(request_id, question)
        else:
            await self._run_runtime(request_id, question)

    # ------------------------------------------------------------------
    # RuntimeRAG pipeline
    # ------------------------------------------------------------------

    async def _run_runtime(self, request_id: str, question: str) -> None:
        """Single-pass retrieval → generation pipeline."""
        queue = self._queues.get(request_id)
        if queue is None:
            return

        current_stage = "queued"

        try:
            # --- queued ---
            await _put(queue, "status", StatusEvent(
                request_id=request_id,
                request_status="running",
                stage="queued",
            ).model_dump())

            # --- retrieving ---
            current_stage = "retrieving"
            self._repo.update_stage(request_id, current_stage)
            await _put(queue, "status", StatusEvent(
                request_id=request_id,
                request_status="running",
                stage=current_stage,
            ).model_dump())

            tracer = None
            if self._phoenix is not None:
                from opentelemetry import trace as otel_trace
                tracer = otel_trace.get_tracer("knowflow")

            t_start = time.perf_counter()
            if tracer is not None:
                with tracer.start_as_current_span("rag_ask") as span:
                    result = await self._runtime_rag.ask_async(question)
                    trace_id_hex = format(span.get_span_context().trace_id, "032x")
            else:
                result = await self._runtime_rag.ask_async(question)
                trace_id_hex = ""
            latency_ms = int((time.perf_counter() - t_start) * 1000)

            # --- selecting_context ---
            current_stage = "selecting_context"
            self._repo.update_stage(request_id, current_stage)
            await _put(queue, "status", StatusEvent(
                request_id=request_id,
                request_status="running",
                stage=current_stage,
            ).model_dump())

            # --- building_prompt ---
            current_stage = "building_prompt"
            self._repo.update_stage(request_id, current_stage)
            await _put(queue, "status", StatusEvent(
                request_id=request_id,
                request_status="running",
                stage=current_stage,
            ).model_dump())

            # --- generating ---
            current_stage = "generating"
            self._repo.update_stage(request_id, current_stage)
            await _put(queue, "status", StatusEvent(
                request_id=request_id,
                request_status="running",
                stage=current_stage,
            ).model_dump())

            # --- trace ---
            trace_url = ""
            if self._phoenix is not None and trace_id_hex:
                trace_url = self._phoenix.build_trace_url(trace_id_hex)
            self._repo.set_trace_ref(
                request_id,
                json.dumps({"trace_url": trace_url}),
            )
            await _put(queue, "trace", TraceEvent(
                request_id=request_id,
                trace_url=trace_url,
            ).model_dump())

            # --- completed ---
            answer_json = result.model_dump_json()
            self._repo.complete(request_id, answer_json)
            await _put(queue, "result", ResultEvent(
                request_id=request_id,
                request_status="completed",
                mode="runtime_rag",
                response_type=result.response_type,
                answer=result.answer,
                citations=[c.model_dump() for c in result.citations],
                total_tokens=result.total_tokens,
                latency_ms=latency_ms,
            ).model_dump())

        except Exception as exc:
            await _handle_error(queue, self._repo, request_id, exc, current_stage)

        finally:
            try:
                await queue.put(None)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # AgenticRAG pipeline
    # ------------------------------------------------------------------

    async def _run_agentic(self, request_id: str, question: str) -> None:
        """Iterative LLM-driven research pipeline."""
        if self._agentic_rag is None:
            await _handle_error(
                self._queues.get(request_id), self._repo, request_id,
                RuntimeError("AgenticRAG service is not configured"),
                "queued",
            )
            return

        queue = self._queues.get(request_id)
        if queue is None:
            return

        current_stage = "queued"

        try:
            # --- queued ---
            await _put(queue, "status", StatusEvent(
                request_id=request_id,
                request_status="running",
                stage="queued",
            ).model_dump())

            # --- researching ---
            current_stage = "researching"
            self._repo.update_stage(request_id, current_stage)
            await _put(queue, "status", StatusEvent(
                request_id=request_id,
                request_status="running",
                stage=current_stage,
            ).model_dump())

            t_start = time.perf_counter()
            result = await self._agentic_rag.ask(question)
            latency_ms = int((time.perf_counter() - t_start) * 1000)

            # --- synthesizing ---
            current_stage = "synthesizing"
            self._repo.update_stage(request_id, current_stage)
            await _put(queue, "status", StatusEvent(
                request_id=request_id,
                request_status="running",
                stage=current_stage,
            ).model_dump())

            # --- completed ---
            citations = result.citations or []
            result_data = {
                "answer": result.answerable,
                "unanswerable": result.unanswerable,
                "sources": result.sources,
                "citations": citations,
            }
            self._repo.complete(request_id, json.dumps(result_data, ensure_ascii=False))
            await _put(queue, "result", ResultEvent(
                request_id=request_id,
                request_status="completed",
                mode="agentic_rag",
                answer=result.answerable,
                unanswerable=result.unanswerable,
                sources=result.sources,
                citations=citations,
                total_tokens=0,
                latency_ms=latency_ms,
            ).model_dump())

        except Exception as exc:
            await _handle_error(queue, self._repo, request_id, exc, current_stage)

        finally:
            try:
                await queue.put(None)
            except Exception:
                pass

    async def events(self, request_id: str) -> asyncio.AsyncGenerator[str, None]:
        """Async generator yielding SSE-formatted event strings.

        Blocks until the per-request queue is created, then yields each
        event as ``event: <type>\\ndata: <json>\\n\\n`` until the
        ``None`` sentinel.
        """
        # Wait for queue to exist (created by create())
        while request_id not in self._queues:
            await asyncio.sleep(0.01)

        queue = self._queues[request_id]
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                event_type, data = item
                yield (
                    f"event: {event_type}\n"
                    f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
                )
        finally:
            self._queues.pop(request_id, None)


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------


async def _put(queue: asyncio.Queue[Any], event_type: str, data: dict) -> None:
    """Push a structured event tuple into *queue*."""
    await queue.put((event_type, data))


async def _handle_error(
    queue: asyncio.Queue[Any] | None,
    repo: Any,
    request_id: str,
    exc: Exception,
    stage: str,
) -> None:
    """Report an error via SSE and persist it to the repository."""
    error = _classify_error(exc, stage)
    error_json = error.model_dump_json()
    repo.fail(request_id, error_json)
    if queue is not None:
        await _put(queue, "error", AskErrorEvent(
            request_id=request_id,
            request_status="failed",
            error_type=error.error_type,
            message=error.message,
            stage=stage,
            retryable=error.retryable,
        ).model_dump())


def _classify_error(exc: Exception, stage: str) -> ErrorPayload:
    """Map a Python exception to an ``ErrorPayload``."""
    msg = str(exc) or type(exc).__name__
    msg_lower = msg.lower()

    if "context too long" in msg_lower:
        return ErrorPayload(
            error_type="context_too_long", message=msg, retryable=False,
        )
    if "retrieval" in msg_lower:
        return ErrorPayload(
            error_type="retrieval_error", message=msg, retryable=True,
        )
    if "retries" in msg_lower or "llm" in msg_lower:
        return ErrorPayload(
            error_type="llm_error", message=msg, retryable=True,
        )
    return ErrorPayload(
        error_type="internal_error", message=msg, retryable=False,
    )
