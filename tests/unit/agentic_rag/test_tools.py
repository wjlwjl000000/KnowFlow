import asyncio
from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest

from langchain_core.messages import ToolMessage
from langgraph.types import Command

from knowflow.agentic_rag.tools import (
    _build_search_results_xml,
    make_search_knowledge_base,
    make_upsert_answer_slots,
    make_write_answer,
)
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata


def _make_metadata(**overrides) -> NodeMetadata:
    defaults = {
        "doc_id": "a1b2c3d4",
        "title": "测试文档",
        "source_path": "/test/doc.md",
        "status": "active",
        "doc_type": "policy",
        "version": "v1",
        "updated_at": date(2026, 1, 1),
        "header_path": "",
    }
    defaults.update(overrides)
    return NodeMetadata(**defaults)


def _make_candidate_node(doc_id: str = "a1b2c3d4", content: str = "", score: float = 0.9) -> CandidateNode:
    return CandidateNode(
        content=content,
        score=score,
        metadata=_make_metadata(doc_id=doc_id),
    )


def _make_fake_runtime(state: dict):
    """Simulate LangChain ToolRuntime with state dict."""
    runtime = MagicMock()
    runtime.state = state
    runtime.tool_call_id = "test_call_1"
    return runtime


class TestAssignMarkers:
    def test_assigns_sequential_markers(self) -> None:
        nodes = [
            _make_candidate_node("a1b2c3d4", "content A"),
            _make_candidate_node("e5f6a7b8", "content B"),
        ]
        marker_map: dict[str, dict] = {}
        chunks_xml = _assign_markers(nodes, marker_map, start=0)

        assert "[c0]" in chunks_xml
        assert "[c1]" in chunks_xml
        assert marker_map["[c0]"]["chunk_id"] == "a1b2c3d4"
        assert marker_map["[c0]"]["content"] == "content A"
        assert marker_map["[c1]"]["chunk_id"] == "e5f6a7b8"
        assert marker_map["[c1]"]["content"] == "content B"

    def test_continues_from_given_start(self) -> None:
        nodes = [_make_candidate_node("a1b2c3e4", "content X")]
        marker_map: dict[str, dict] = {}
        chunks_xml = _assign_markers(nodes, marker_map, start=5)

        assert "[c5]" in chunks_xml
        assert marker_map["[c5]"]["chunk_id"] == "a1b2c3e4"
        assert marker_map["[c5]"]["content"] == "content X"


class TestBuildSearchResultsXML:
    def test_builds_xml_for_sub_queries(self) -> None:
        sub_queries = ["差旅报销上限？"]
        results = [[_make_candidate_node("a1b2c3d4", "住宿500元/晚", 0.92)]]
        marker_map: dict[str, dict] = {}

        xml = _build_search_results_xml(
            sub_queries, results, marker_map, start_offset=0
        )

        assert "<search_results>" in xml
        assert 'index="0"' in xml
        assert 'query="差旅报销上限？"' in xml
        assert 'marker="[c0]"' in xml
        assert "a1b2c3d4" in xml
        assert "住宿500元/晚" in xml
        assert len(marker_map) == 1

    def test_includes_duplicates_section(self) -> None:
        sub_queries = ["q1"]
        results = [[_make_candidate_node("a1b2c3d4", "content", 0.9)]]
        marker_map: dict[str, dict] = {}

        xml = _build_search_results_xml(
            sub_queries,
            results,
            marker_map,
            start_offset=0,
            duplicates=["重复的问题"],
        )

        assert "<duplicates_skipped>" in xml
        assert "重复的问题" in xml


class TestUpsertAnswerSlots:
    def test_creates_pending_slots(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["lodging_standard_shanghai", "overlimit_policy"],
            slot_questions=["上海出差住宿标准是多少？", "住宿超标时如何处理？"],
            required=[True, True],
            runtime=runtime,
        )

        slots = result.update["answer_slots"]
        assert slots["lodging_standard_shanghai"]["status"] == "pending"
        assert slots["overlimit_policy"]["required"] is True
        assert slots["lodging_standard_shanghai"]["answer"] == ""
        assert slots["lodging_standard_shanghai"]["markers"] == []
        assert slots["lodging_standard_shanghai"]["sources"] == []
        assert "已登记 2 个回答槽位" in result.update["messages"][0].content

    def test_rejects_mismatched_lengths(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["one"],
            slot_questions=["问题一？", "问题二？"],
            required=[True],
            runtime=runtime,
        )

        assert "长度不一致" in result.update["messages"][0].content
        assert "answer_slots" not in result.update

    def test_preserves_existing_answer_state_on_reupsert(self) -> None:
        tool = make_upsert_answer_slots()
        existing_markers = ["c0"]
        existing_sources = [{"chunk_id": "doc_1", "content": "原文"}]
        runtime = _make_fake_runtime({
            "answer_slots": {
                "lodging_standard_shanghai": {
                    "slot_id": "lodging_standard_shanghai",
                    "slot_question": "旧问题？",
                    "required": True,
                    "status": "answered",
                    "answer": "上海住宿标准为 500 元/晚。",
                    "markers": existing_markers,
                    "sources": existing_sources,
                }
            }
        })

        result = tool(
            slot_ids=["lodging_standard_shanghai"],
            slot_questions=["新问题？"],
            required=[False],
            runtime=runtime,
        )

        slot = result.update["answer_slots"]["lodging_standard_shanghai"]
        assert slot["slot_question"] == "新问题？"
        assert slot["required"] is False
        assert slot["status"] == "answered"
        assert slot["answer"] == "上海住宿标准为 500 元/晚。"
        assert slot["markers"] == ["c0"]
        assert slot["sources"] == [{"chunk_id": "doc_1", "content": "原文"}]
        assert slot["markers"] is not existing_markers
        assert slot["sources"] is not existing_sources
        assert slot["sources"][0] is not existing_sources[0]

    def test_rejects_invalid_slot_id(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["Slot One"],
            slot_questions=["问题一？"],
            required=[True],
            runtime=runtime,
        )

        assert "非法 slot_id" in result.update["messages"][0].content


class TestSearchKnowledgeBase:
    def test_adds_sub_queries_and_placeholders(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("a1b2c3d4", "content", 0.9)]
        )

        dedup_llm = MagicMock()

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(
            search_fn(sub_queries=["差旅报销上限？"], runtime=runtime)
        )

        assert isinstance(result, Command)
        assert result.update["sub_queries"] == ["差旅报销上限？"]
        assert result.update["mastered_info"] == ["[待查证]"]
        assert result.update["remaining_searches"] == 2
        assert "marker_to_chunk_id" in result.update
        msgs = result.update["messages"]
        assert len(msgs) == 1
        assert "<search_results>" in msgs[0].content

    def test_skips_duplicate_sub_queries(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("a1b2c3d4", "content", 0.9)]
        )

        dedup_llm = MagicMock()
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[0]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": ["差旅报销上限？"],
            "mastered_info": ["住宿500元/晚"],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(
            search_fn(
                sub_queries=["差旅报销标准？", "审批人是谁？"],
                runtime=runtime,
            )
        )

        assert isinstance(result, Command)
        # Only "审批人是谁？" should be added
        assert len(result.update["sub_queries"]) == 2
        assert "审批人是谁？" in result.update["sub_queries"]


class TestWriteAnswer:
    def test_records_answers_and_resolves_markers(self) -> None:
        state: dict = {
            "sub_queries": ["q0", "q1"],
            "mastered_info": ["[待查证]", "[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "住宿原文", "title": "差旅制度", "source_path": "/docs/a.md"},
                "[c1]": {"chunk_id": "id_b", "content": "审批原文", "title": "审批制度", "source_path": "/docs/b.md"},
            },
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0, 1],
            answers=["住宿500元/晚", "部门总监审批"],
            markers=[["[c0]"], ["[c1]"]],
            runtime=runtime,
        )

        assert isinstance(result, Command)
        assert result.update["mastered_info"][0] == "住宿500元/晚"
        assert result.update["mastered_info"][1] == "部门总监审批"
        assert result.update["marker_to_chunk_id"] == {}
        assert any(item["chunk_id"] == "id_a" for item in result.update["source_pool"])
        assert any(item["chunk_id"] == "id_b" for item in result.update["source_pool"])
        msgs = result.update["messages"]
        assert any(
            isinstance(m, ToolMessage) and "已记录" in str(m.content)
            for m in msgs
        )

    def test_dedup_source_pool(self) -> None:
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [{"chunk_id": "id_a", "content": "原文A", "title": "标题A"}],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "原文A", "title": "标题A"},
                "[c1]": {"chunk_id": "id_b", "content": "原文B", "title": "标题B"},
            },
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0],
            answers=["完整答案"],
            markers=[["[c0]", "[c1]"]],
            runtime=runtime,
        )

        assert isinstance(result, Command)
        # Dedup by chunk_id: id_a should appear only once
        id_a_count = sum(1 for item in result.update["source_pool"] if item["chunk_id"] == "id_a")
        assert id_a_count == 1
        assert any(item["chunk_id"] == "id_b" for item in result.update["source_pool"])

    def test_missing_marker_is_tolerated(self) -> None:
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {},
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0],
            answers=["无法回答此问题：知识库无相关内容"],
            markers=[[]],
            runtime=runtime,
        )

        assert isinstance(result, Command)
        assert result.update["mastered_info"][0] == "无法回答此问题：知识库无相关内容"
        assert result.update["source_pool"] == []


class TestSearchKnowledgeBaseEdgeCases:
    def test_empty_sub_queries_list(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock()

        dedup_llm = MagicMock()

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(sub_queries=[], runtime=runtime))
        assert isinstance(result, Command)
        assert result.update["remaining_searches"] == 2

    def test_remaining_searches_decremented(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("a1b2c3d4", "content", 0.9)]
        )
        dedup_llm = MagicMock()
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(sub_queries=["q1"], runtime=runtime))
        assert result.update["remaining_searches"] == 2

        # Simulate graph applying Command.update to state between calls
        state.update({k: v for k, v in result.update.items() if k != "messages"})
        state["remaining_searches"] = result.update["remaining_searches"]

        result = asyncio.run(search_fn(sub_queries=["q2"], runtime=runtime))
        assert result.update["remaining_searches"] == 1

    def test_all_duplicates_returns_valid_xml(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock()

        dedup_llm = MagicMock()
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[0, 1]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": ["已有问题"],
            "mastered_info": ["已有答案"],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(
            search_fn(sub_queries=["重复问题1", "重复问题2"], runtime=runtime)
        )
        assert isinstance(result, Command)
        msgs = result.update["messages"]
        assert len(msgs) == 1
        assert "<duplicates_skipped>" in msgs[0].content

    def test_retrieval_zero_results(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(return_value=[])

        dedup_llm = MagicMock()
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(sub_queries=["无结果问题"], runtime=runtime))
        msgs = result.update["messages"]
        assert len(msgs) == 1
        assert "<chunks_retrieved>0</chunks_retrieved>" in msgs[0].content

    def test_retrieval_failure_returns_error_xml(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            side_effect=RuntimeError("connection refused")
        )

        dedup_llm = MagicMock()
        dedup_llm.ainvoke = AsyncMock(return_value=MagicMock(content="[]"))

        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=dedup_llm,
            retriever_config=MagicMock(),
        )

        state: dict = {
            "sub_queries": [],
            "mastered_info": [],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(sub_queries=["q"], runtime=runtime))
        msgs = result.update["messages"]
        assert len(msgs) == 1
        assert "<error>" in msgs[0].content
        assert "connection refused" in msgs[0].content
        assert result.update["remaining_searches"] == 2


class TestWriteAnswerEdgeCases:
    def test_out_of_bounds_index_returns_error(self) -> None:
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {},
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[5],
            answers=["答案"],
            markers=[[]],
            runtime=runtime,
        )
        assert isinstance(result, Command)
        msgs = result.update["messages"]
        assert len(msgs) == 1
        assert "越界" in msgs[0].content

    def test_mismatched_lengths_returns_error(self) -> None:
        state: dict = {
            "sub_queries": ["q0", "q1"],
            "mastered_info": ["[待查证]", "[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {},
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0, 1],
            answers=["只有一个答案"],
            markers=[[], []],
            runtime=runtime,
        )
        assert isinstance(result, Command)
        msgs = result.update["messages"]
        assert len(msgs) == 1
        assert "长度不一致" in msgs[0].content

    def test_tool_message_clearing(self) -> None:
        from langchain_core.messages import ToolMessage, RemoveMessage

        old_tool_msg = ToolMessage(
            content="old chunk content",
            tool_call_id="call_1",
            name="search_knowledge_base",
            id="msg_1",
        )

        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {},
            "messages": [old_tool_msg],
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0],
            answers=["已回答"],
            markers=[[]],
            runtime=runtime,
        )

        assert isinstance(result, Command)
        msgs = result.update["messages"]
        # Should contain: RemoveMessage for old search msg, replacement ToolMessage,
        # and the current ToolMessage (total ≥ 3)
        assert any(isinstance(m, RemoveMessage) for m in msgs)
        assert any(
            isinstance(m, ToolMessage)
            and m.content == "[已记录到草稿记忆]"
            for m in msgs
        )
        assert any(
            isinstance(m, ToolMessage) and "已记录" in str(m.content)
            for m in msgs
        )

    def test_tool_message_includes_draft_memory(self) -> None:
        """write_answer ToolMessage should include <draft_memory>."""
        state: dict = {
            "sub_queries": ["q0", "q1"],
            "mastered_info": ["[待查证]", "[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "c0", "title": "t0", "source_path": ""},
                "[c1]": {"chunk_id": "id_b", "content": "c1", "title": "t1", "source_path": ""},
            },
            "remaining_searches": 2,
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0, 1],
            answers=["答0", "答1"],
            markers=[["[c0]"], ["[c1]"]],
            runtime=runtime,
        )

        assert isinstance(result, Command)
        msgs = result.update["messages"]
        summary_msgs = [
            m for m in msgs
            if isinstance(m, ToolMessage) and "已记录" in str(m.content)
        ]
        assert len(summary_msgs) == 1
        content = summary_msgs[0].content
        assert "<draft_memory>" in content
        assert "| 0 | q0 | 答0 |" in content
        assert "| 1 | q1 | 答1 |" in content
        assert "</draft_memory>" in content

    def test_tool_message_includes_exit_prompt_when_no_remaining(self) -> None:
        """write_answer should emit a SystemMessage with <exit_prompt> when remaining_searches == 0."""
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "c0", "title": "t0", "source_path": ""},
            },
            "remaining_searches": 0,
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0],
            answers=["答0"],
            markers=[["[c0]"]],
            runtime=runtime,
        )

        msgs = result.update["messages"]
        from langchain_core.messages import SystemMessage
        sys_msgs = [m for m in msgs if isinstance(m, SystemMessage)]
        assert len(sys_msgs) == 1
        assert "<exit_prompt>" in sys_msgs[0].content
        assert "检索轮数已达上限" in sys_msgs[0].content

    def test_tool_message_no_exit_prompt_when_remaining_positive(self) -> None:
        """write_answer ToolMessage should NOT include <exit_prompt> when remaining_searches > 0."""
        state: dict = {
            "sub_queries": ["q0"],
            "mastered_info": ["[待查证]"],
            "source_pool": [],
            "marker_to_chunk_id": {
                "[c0]": {"chunk_id": "id_a", "content": "c0", "title": "t0", "source_path": ""},
            },
            "remaining_searches": 2,
        }

        write_answer_fn = make_write_answer()
        runtime = _make_fake_runtime(state)

        result = write_answer_fn(
            indexes=[0],
            answers=["答0"],
            markers=[["[c0]"]],
            runtime=runtime,
        )

        msgs = result.update["messages"]
        summary_msgs = [
            m for m in msgs
            if isinstance(m, ToolMessage) and "已记录" in str(m.content)
        ]
        assert len(summary_msgs) == 1
        assert "检索轮数已达上限" not in summary_msgs[0].content
