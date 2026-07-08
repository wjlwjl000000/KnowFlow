from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from knowflow.evaluation.experiment import agentic_rag_task
from knowflow.evaluation.models import AgenticTaskOutput


def test_agentic_adapter_combines_answerable_and_unanswerable(capsys) -> None:
    service = Mock()
    service.ask = AsyncMock(
        return_value=Mock(
            answerable="可以回答的部分。",
            unanswerable="无法回答的部分。",
            sources=["source1"],
        )
    )
    service.last_cache_stats = {"cache_hit_rate": 75.0}

    result = agentic_rag_task({"user_input": "复杂问题？"}, service)

    assert result["answer"] == "可以回答的部分。\n无法回答的部分。"
    assert result["sources"] == ["source1"]
    assert result["cache_hit_rate"] == 0.75
    assert capsys.readouterr().out == ""


def test_agentic_task_output_rejects_postponed_metric_fields() -> None:
    with pytest.raises(ValidationError, match="slot_coverage_rate"):
        AgenticTaskOutput(
            answer="答案",
            sources=["source"],
            cache_hit_rate=0.8,
            slot_coverage_rate=1.0,
        )
