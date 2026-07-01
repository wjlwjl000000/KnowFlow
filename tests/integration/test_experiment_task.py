"""Integration tests for experiment task adapter."""

from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.contracts.runtime import Citation
from knowflow.evaluation.experiment import agentic_rag_task, rag_task


def test_experiment_task_calls_runtime_rag():
    """rag_task calls runtime.ask_async() with the user_input and returns structured output."""
    runtime = Mock()
    runtime.ask_async = AsyncMock(
        return_value=Mock(
            answer="",
            response_type="no_evidence",
            citations=[],
            selected_context=[],
            total_tokens=0,
            latency_ms=0,
        )
    )

    result = rag_task({"user_input": "差旅额度是多少？"}, runtime)

    runtime.ask_async.assert_called_once_with("差旅额度是多少？")
    assert result["answer"] == ""
    assert result["response_type"] == "no_evidence"
    assert result["citations"] == []
    assert result["selected_context"] == []


def test_experiment_task_rejects_invalid_response_type():
    runtime = Mock()
    runtime.ask_async = AsyncMock(
        return_value=Mock(
            answer="答案",
            response_type="unexpected",
            citations=[],
            selected_context=[],
            total_tokens=0,
            latency_ms=0,
        )
    )

    with pytest.raises(ValidationError):
        rag_task({"user_input": "问题"}, runtime)


def test_experiment_task_returns_json_serializable_context_metadata():
    runtime = Mock()
    runtime.ask_async = AsyncMock(
        return_value=Mock(
            answer="差旅补贴每天 500 元。",
            response_type="grounded_answer",
            citations=[
                Citation(
                    doc_id="aaaaaaaa",
                    title="差旅制度",
                    source_path="documents/travel.md",
                    quote="差旅补贴每天 500 元。",
                )
            ],
            selected_context=[
                CandidateNode(
                    content="差旅补贴每天 500 元。",
                    metadata=NodeMetadata(
                        doc_id="aaaaaaaa",
                        title="差旅制度",
                        source_path="documents/travel.md",
                        status="active",
                        doc_type="policy",
                        version="1.0",
                        updated_at="2026-05-27",
                    ),
                    score=0.9,
                )
            ],
            total_tokens=0,
            latency_ms=0,
        )
    )

    result = rag_task({"user_input": "差旅额度是多少？"}, runtime)

    assert result["selected_context"][0]["metadata"]["updated_at"] == "2026-05-27"


# --- agentic_rag_task integration tests (T6, T11, T12) ---


def test_agentic_rag_task_calls_service_and_returns_output():
    """T6: agentic_rag_task calls service.ask() and returns AgenticTaskOutput dict."""
    service = Mock()
    service.ask = AsyncMock(
        return_value=Mock(
            answerable="正确答案。",
            unanswerable=None,
            sources=["source1", "source2"],
        )
    )

    result = agentic_rag_task({"user_input": "差旅额度是多少？"}, service)

    service.ask.assert_called_once_with("差旅额度是多少？")
    assert result["answer"] == "正确答案。"
    assert result["sources"] == ["source1", "source2"]


def test_agentic_rag_task_concatenates_unanswerable():
    """T11: When unanswerable is not None, answer = answerable + newline + unanswerable."""
    service = Mock()
    service.ask = AsyncMock(
        return_value=Mock(
            answerable="我能回答的部分。",
            unanswerable="这部分无法回答。",
            sources=["source1"],
        )
    )

    result = agentic_rag_task({"user_input": "复杂问题？"}, service)

    assert result["answer"] == "我能回答的部分。\n这部分无法回答。"
    assert result["sources"] == ["source1"]


def test_agentic_rag_task_empty_sources_is_none():
    """T12: When service returns sources=None (empty source_pool), output sources is None."""
    service = Mock()
    service.ask = AsyncMock(
        return_value=Mock(
            answerable="答案。",
            unanswerable=None,
            sources=None,
        )
    )

    result = agentic_rag_task({"user_input": "问题？"}, service)

    assert result["answer"] == "答案。"
    assert result["sources"] is None
