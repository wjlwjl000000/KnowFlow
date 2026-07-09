import pytest
from pydantic import ValidationError

from knowflow.agentic_rag import models as agentic_models
from knowflow.agentic_rag.models import (
    AnswerSlot,
    FinalAnswer,
    KnowFlowAgentState,
    SlotMemoryCard,
    WriteRejections,
    _merge_answer_slots,
    _merge_write_rejections,
    _replace_marker_dicts,
)


class TestKnowFlowAgentState:
    def test_defaults_are_empty_lists_and_dict(self) -> None:
        state = KnowFlowAgentState(
            messages=[],
            sub_queries=[],
            mastered_info=[],
            source_pool=[],
            marker_to_chunk_id={},
            remaining_searches=3,
            answer_slots={},
            final_memory_read=False,
            next_marker_index=0,
            write_rejections=WriteRejections().model_dump(),
            early_final_blocked=False,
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
            answer_slots={},
            final_memory_read=False,
            next_marker_index=0,
            write_rejections=WriteRejections().model_dump(),
            early_final_blocked=False,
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
            answer_slots={},
            final_memory_read=False,
            next_marker_index=0,
            write_rejections=WriteRejections().model_dump(),
            early_final_blocked=False,
        )
        for i in range(3):
            assert state["sub_queries"][i] is not None
            assert state["mastered_info"][i] is not None


class TestAnswerSlot:
    def test_answer_slot_defaults_to_pending(self) -> None:
        slot = AnswerSlot(
            slot_id="lodging_standard_shanghai",
            slot_question="上海出差住宿标准是多少？",
            required=True,
        )

        assert slot.status == "pending"
        assert slot.answer == ""
        assert slot.markers == []
        assert slot.sources == []

    def test_slot_memory_card_keeps_answer_and_sources(self) -> None:
        card = SlotMemoryCard(
            slot_id="overlimit_policy",
            status="answered",
            answer="住宿超标原则上个人承担，例外需部门负责人审批。",
            markers=["c0"],
            sources=[{"chunk_id": "doc_1", "content": "制度原文"}],
        )

        assert card.status == "answered"
        assert card.answer == "住宿超标原则上个人承担，例外需部门负责人审批。"
        assert card.markers == ["c0"]
        assert card.sources[0]["chunk_id"] == "doc_1"


class TestSlotStateFields:
    def test_slot_state_defaults_are_available(self) -> None:
        state = KnowFlowAgentState(
            messages=[],
            sub_queries=[],
            mastered_info=[],
            source_pool=[],
            marker_to_chunk_id={},
            remaining_searches=3,
            answer_slots={},
            final_memory_read=False,
            next_marker_index=0,
            write_rejections=WriteRejections().model_dump(),
            early_final_blocked=False,
        )

        assert state["answer_slots"] == {}
        assert state["final_memory_read"] is False
        assert state["next_marker_index"] == 0
        assert state["write_rejections"]["unknown_marker"] == 0
        assert state["early_final_blocked"] is False

    def test_marker_map_empty_update_replaces_left(self) -> None:
        left = {"c0": {"chunk_id": "doc_1"}}
        assert _replace_marker_dicts(left, {}) == {}

    def test_answer_slot_updates_overwrite_same_slot(self) -> None:
        left = {
            "lodging": {"status": "pending", "answer": ""},
            "transport": {"status": "answered", "answer": "实报实销"},
        }
        right = {
            "lodging": {"status": "answered", "answer": "500元/晚"},
        }

        assert _merge_answer_slots(left, right) == {
            "lodging": {"status": "answered", "answer": "500元/晚"},
            "transport": {"status": "answered", "answer": "实报实销"},
        }

    def test_write_rejections_accumulate_counts(self) -> None:
        left = {"unknown_marker": 2, "invalid_args": 1}
        right = {"unknown_marker": 3, "unknown_slot": 1}

        merged = _merge_write_rejections(left, right)

        assert merged["unknown_marker"] == 5
        assert merged["invalid_args"] == 1
        assert merged["unknown_slot"] == 1

    def test_source_pool_merge_deduplicates_by_content_preserving_order(self) -> None:
        left = [
            {"chunk_id": "doc_1", "content": "same content", "title": "A"},
            {"chunk_id": "doc_2", "content": "old content", "title": "B"},
        ]
        right = [
            {"chunk_id": "doc_3", "content": "same content", "title": "C"},
            {"chunk_id": "doc_4", "content": "new content", "title": "D"},
        ]

        merged = agentic_models._merge_source_pool(left, right)

        assert merged == [
            {"chunk_id": "doc_1", "content": "same content", "title": "A"},
            {"chunk_id": "doc_2", "content": "old content", "title": "B"},
            {"chunk_id": "doc_4", "content": "new content", "title": "D"},
        ]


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
