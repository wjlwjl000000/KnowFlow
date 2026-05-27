"""Integration tests for experiment task adapter."""

from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.contracts.runtime import Citation
from knowflow.evaluation.experiment import rag_task


def test_experiment_task_calls_runtime_rag():
    """rag_task calls runtime.ask() with the user_input and returns structured output."""
    runtime = Mock()
    runtime.ask.return_value = Mock(
        answer="",
        response_type="no_evidence",
        citations=[],
        selected_context=[],
    )

    result = rag_task({"user_input": "差旅额度是多少？"}, runtime)

    runtime.ask.assert_called_once_with("差旅额度是多少？")
    assert result["answer"] == ""
    assert result["response_type"] == "no_evidence"
    assert result["citations"] == []
    assert result["selected_context"] == []


def test_experiment_task_rejects_invalid_response_type():
    runtime = Mock()
    runtime.ask.return_value = Mock(
        answer="答案",
        response_type="unexpected",
        citations=[],
        selected_context=[],
    )

    with pytest.raises(ValidationError):
        rag_task({"user_input": "问题"}, runtime)


def test_experiment_task_returns_json_serializable_context_metadata():
    runtime = Mock()
    runtime.ask.return_value = Mock(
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
    )

    result = rag_task({"user_input": "差旅额度是多少？"}, runtime)

    assert result["selected_context"][0]["metadata"]["updated_at"] == "2026-05-27"
