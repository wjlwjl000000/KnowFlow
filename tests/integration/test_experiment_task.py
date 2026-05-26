"""Integration tests for experiment task adapter."""

from unittest.mock import Mock

from knowflow.evaluation.experiment import rag_task


def test_experiment_task_calls_runtime_rag():
    """rag_task calls runtime.ask() with the user_input and returns structured output."""
    runtime = Mock()
    runtime.ask.return_value = Mock(
        answer="出差额度为每天500元。",
        response_type="grounded_answer",
        citations=[],
        selected_context=[],
    )

    result = rag_task({"user_input": "差旅额度是多少？"}, runtime)

    runtime.ask.assert_called_once_with("差旅额度是多少？")
    assert result["answer"] == "出差额度为每天500元。"
    assert result["response_type"] == "grounded_answer"
    assert result["citations"] == []
    assert result["selected_context"] == []
