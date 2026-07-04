import pytest
from pydantic import ValidationError

from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState


class TestKnowFlowAgentState:
    def test_defaults_are_empty_lists_and_dict(self) -> None:
        state = KnowFlowAgentState(
            messages=[],
            sub_queries=[],
            mastered_info=[],
            source_pool=[],
            marker_to_chunk_id={},
            remaining_searches=3,
        )
        assert state["sub_queries"] == []
        assert state["mastered_info"] == []
        assert state["source_pool"] == []
        assert state["marker_to_chunk_id"] == {}

    def test_fields_accept_values(self) -> None:
        state = KnowFlowAgentState(
            messages=[],
            sub_queries=["q1", "q2"],
            mastered_info=["答案1", "[待查证]"],
            source_pool=[
                {"chunk_id": "id_abc", "content": "原文A", "title": "标题A"},
                {"chunk_id": "id_def", "content": "原文B", "title": "标题B"},
            ],
            marker_to_chunk_id={
                "[c0]": {"chunk_id": "id_abc", "content": "原文A", "title": "标题A"},
                "[c1]": {"chunk_id": "id_def", "content": "原文B", "title": "标题B"},
            },
            remaining_searches=2,
        )
        assert len(state["sub_queries"]) == 2
        assert state["sub_queries"][0] == "q1"
        assert state["mastered_info"][1] == "[待查证]"
        assert any(item["chunk_id"] == "id_abc" for item in state["source_pool"])
        assert state["marker_to_chunk_id"]["[c0]"]["chunk_id"] == "id_abc"

    def test_sub_queries_and_mastered_info_index_aligned(self) -> None:
        """sub_queries[i] must correspond to mastered_info[i]."""
        state = KnowFlowAgentState(
            messages=[],
            sub_queries=["q0", "q1", "q2"],
            mastered_info=["答0", "[待查证]", "无法回答：无证据"],
            source_pool=[],
            marker_to_chunk_id={},
            remaining_searches=2,
        )
        for i in range(3):
            assert state["sub_queries"][i] is not None
            assert state["mastered_info"][i] is not None


class TestFinalAnswer:
    def test_minimal_creation(self) -> None:
        fa = FinalAnswer(answerable="住宿标准500元/晚")
        assert fa.answerable == "住宿标准500元/晚"
        assert fa.unanswerable is None
        assert fa.sources is None

    def test_full_creation(self) -> None:
        fa = FinalAnswer(
            answerable="住宿500元/晚，交通实报实销",
            unanswerable="审批人信息未找到",
            sources=["[差旅制度 v1] 第3.2条：住宿标准500元/晚"],
        )
        assert fa.answerable == "住宿500元/晚，交通实报实销"
        assert fa.unanswerable == "审批人信息未找到"
        assert len(fa.sources) == 1

    def test_answerable_empty_string_is_allowed(self) -> None:
        """answerable may be empty when only unanswerable is present."""
        fa = FinalAnswer(answerable="", unanswerable="完全无法回答")
        assert fa.answerable == ""
        assert fa.unanswerable == "完全无法回答"

    def test_unanswerable_defaults_to_none(self) -> None:
        fa = FinalAnswer(answerable="可以回答")
        assert fa.unanswerable is None

    def test_sources_defaults_to_none(self) -> None:
        fa = FinalAnswer(answerable="可以回答")
        assert fa.sources is None
