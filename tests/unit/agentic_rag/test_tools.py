import asyncio
from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.messages import RemoveMessage, ToolMessage
from langchain.tools import tool as create_tool
from langgraph.types import Command

from knowflow.agentic_rag.tools import (
    _build_search_results_xml,
    make_read_slot_memory,
    make_search_knowledge_base,
    make_upsert_answer_slots,
    make_write_answer,
    make_write_slot_answers,
)
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata


def _make_metadata(**overrides) -> NodeMetadata:
    defaults = {
        "doc_id": "a1b2c3d4",
        "title": "Test Document",
        "source_path": "/test/doc.md",
        "status": "active",
        "doc_type": "policy",
        "version": "v1",
        "updated_at": date(2026, 1, 1),
        "header_path": "",
    }
    defaults.update(overrides)
    return NodeMetadata(**defaults)


def _make_candidate_node(
    doc_id: str = "a1b2c3d4",
    content: str = "",
    score: float = 0.9,
) -> CandidateNode:
    return CandidateNode(
        content=content,
        score=score,
        metadata=_make_metadata(doc_id=doc_id),
    )


def _make_fake_runtime(state: dict):
    runtime = MagicMock()
    runtime.state = state
    runtime.tool_call_id = "test_call_1"
    return runtime


def _slot(slot_id: str, required: bool = True) -> dict:
    return {
        "slot_id": slot_id,
        "slot_question": f"{slot_id}?",
        "required": required,
        "status": "pending",
        "answer": "",
        "markers": [],
        "sources": [],
    }


class TestToolSchemas:
    def test_runtime_is_injected_not_agent_facing(self) -> None:
        tools = [
            make_upsert_answer_slots(),
            make_search_knowledge_base(
                retrieval_service=MagicMock(),
                dedup_llm=MagicMock(),
                retriever_config=MagicMock(),
            ),
            make_write_slot_answers(),
            make_read_slot_memory(),
            make_write_answer(),
        ]

        for tool_fn in tools:
            schema = create_tool(tool_fn).tool_call_schema.model_json_schema()
            assert "runtime" not in schema.get("properties", {})
            assert "runtime" not in schema.get("required", [])

    def test_write_slot_answers_docstring_describes_optional_markers(self) -> None:
        docstring = make_write_slot_answers().__doc__ or ""

        assert "markers are optional" in docstring
        assert "source_pool is populated" in docstring
        assert "search_knowledge_base" in docstring
        assert "The agent" in docstring
        assert "does not need to cite every supporting chunk" in docstring


class TestBuildSearchResultsXML:
    def test_builds_xml_with_candidate_slots(self) -> None:
        slot_ids = ["lodging_standard_shanghai"]
        slot_questions = ["Shanghai <tier 1> & lodging standard?"]
        results = [[_make_candidate_node("a1b2c3d4", "Lodging <500> per night & receipt", 0.92)]]
        marker_map: dict[str, dict] = {}

        xml = _build_search_results_xml(
            slot_ids=slot_ids,
            slot_questions=slot_questions,
            results=results,
            marker_map=marker_map,
            start_offset=0,
        )

        assert "<search_results>" in xml
        assert "<candidate_slots>" in xml
        assert 'marker="c0"' in xml
        assert 'id="lodging_standard_shanghai"' in xml
        assert 'question="Shanghai &lt;tier 1&gt; &amp; lodging standard?"' in xml
        assert "Lodging &lt;500&gt; per night &amp; receipt" in xml
        assert marker_map["c0"]["candidate_slots"] == ["lodging_standard_shanghai"]

    def test_deduplicates_chunks_across_slots(self) -> None:
        slot_ids = ["lodging_standard_shanghai", "overlimit_policy"]
        slot_questions = ["Shanghai lodging?", "Overlimit handling?"]
        node = _make_candidate_node("a1b2c3d4", "Same policy paragraph", 0.92)
        results = [[node], [node]]
        marker_map: dict[str, dict] = {}

        xml = _build_search_results_xml(
            slot_ids=slot_ids,
            slot_questions=slot_questions,
            results=results,
            marker_map=marker_map,
            start_offset=0,
        )

        assert "<chunks_retrieved>1</chunks_retrieved>" in xml
        assert len(marker_map) == 1
        assert marker_map["c0"]["candidate_slots"] == [
            "lodging_standard_shanghai",
            "overlimit_policy",
        ]


class TestUpsertAnswerSlots:
    def test_creates_pending_slots(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["lodging_standard_shanghai", "overlimit_policy"],
            slot_questions=["Shanghai lodging standard?", "How to handle lodging over limit?"],
            required=[True, True],
            runtime=runtime,
        )

        slots = result.update["answer_slots"]
        assert slots["lodging_standard_shanghai"]["status"] == "pending"
        assert slots["overlimit_policy"]["required"] is True
        assert slots["lodging_standard_shanghai"]["answer"] == ""
        assert slots["lodging_standard_shanghai"]["markers"] == []
        assert slots["lodging_standard_shanghai"]["sources"] == []

    def test_rejects_mismatched_lengths(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["one"],
            slot_questions=["Question one?", "Question two?"],
            required=[True],
            runtime=runtime,
        )

        assert "answer_slots" not in result.update

    def test_preserves_existing_answer_state_on_reupsert(self) -> None:
        tool = make_upsert_answer_slots()
        existing_markers = ["c0"]
        existing_sources = [{"chunk_id": "doc_1", "content": "Text"}]
        runtime = _make_fake_runtime({
            "answer_slots": {
                "lodging_standard_shanghai": {
                    "slot_id": "lodging_standard_shanghai",
                    "slot_question": "Old question?",
                    "required": True,
                    "status": "answered",
                    "answer": "Shanghai lodging standard is 500.",
                    "markers": existing_markers,
                    "sources": existing_sources,
                }
            }
        })

        result = tool(
            slot_ids=["lodging_standard_shanghai"],
            slot_questions=["New question?"],
            required=[False],
            runtime=runtime,
        )

        slot = result.update["answer_slots"]["lodging_standard_shanghai"]
        assert slot["slot_question"] == "New question?"
        assert slot["required"] is False
        assert slot["status"] == "answered"
        assert slot["answer"] == "Shanghai lodging standard is 500."
        assert slot["markers"] == ["c0"]
        assert slot["sources"] == [{"chunk_id": "doc_1", "content": "Text"}]
        assert slot["markers"] is not existing_markers
        assert slot["sources"] is not existing_sources

    def test_rejects_invalid_slot_id(self) -> None:
        tool = make_upsert_answer_slots()
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = tool(
            slot_ids=["Slot One"],
            slot_questions=["Question one?"],
            required=[True],
            runtime=runtime,
        )

        assert "answer_slots" not in result.update


class TestSearchKnowledgeBase:
    def test_searches_existing_slot_questions(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("a1b2c3d4", "Lodging 500 per night", 0.9)]
        )
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {
                "lodging_standard_shanghai": {
                    "slot_id": "lodging_standard_shanghai",
                    "slot_question": "Shanghai lodging standard?",
                    "required": True,
                    "status": "pending",
                    "answer": "",
                    "markers": [],
                    "sources": [],
                }
            },
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=["lodging_standard_shanghai"], runtime=runtime))

        assert isinstance(result, Command)
        retrieval_service.retrieve_async.assert_awaited_once()
        assert retrieval_service.retrieve_async.await_args.args[0] == "Shanghai lodging standard?"
        assert result.update["remaining_searches"] == 2
        assert result.update["next_marker_index"] == 1
        assert result.update["marker_to_chunk_id"]["c0"]["candidate_slots"] == [
            "lodging_standard_shanghai"
        ]
        assert "sub_queries" not in result.update
        assert "mastered_info" not in result.update
        assert "<candidate_slots>" in result.update["messages"][0].content

    def test_search_adds_all_unique_chunks_to_source_pool(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[
                _make_candidate_node("aaaaaaaa", "Shared policy paragraph", 0.9),
                _make_candidate_node("bbbbbbbb", "Second supporting paragraph", 0.8),
                _make_candidate_node("cccccccc", "Shared policy paragraph", 0.7),
            ]
        )
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {
                "slot_one": _slot("slot_one"),
                "slot_two": _slot("slot_two"),
            },
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=["slot_one", "slot_two"], runtime=runtime))

        assert result.update["source_pool"] == [
            {
                "chunk_id": "aaaaaaaa",
                "content": "Shared policy paragraph",
                "title": "Test Document",
                "source_path": "/test/doc.md",
            },
            {
                "chunk_id": "bbbbbbbb",
                "content": "Second supporting paragraph",
                "title": "Test Document",
                "source_path": "/test/doc.md",
            },
        ]

    def test_search_source_pool_skips_chunks_already_in_state(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[
                _make_candidate_node("aaaaaaaa", "Already recalled paragraph", 0.9),
                _make_candidate_node("bbbbbbbb", "New recalled paragraph", 0.8),
            ]
        )
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [
                {
                    "chunk_id": "aaaaaaaa",
                    "content": "Already recalled paragraph",
                    "title": "Test Document",
                    "source_path": "/test/doc.md",
                }
            ],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=["slot_one"], runtime=runtime))

        assert result.update["source_pool"] == [
            {
                "chunk_id": "bbbbbbbb",
                "content": "New recalled paragraph",
                "title": "Test Document",
                "source_path": "/test/doc.md",
            }
        ]

    def test_rejects_unknown_slot_id(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock()
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        runtime = _make_fake_runtime({"answer_slots": {}, "remaining_searches": 3})

        result = asyncio.run(search_fn(slot_ids=["missing_slot"], runtime=runtime))

        retrieval_service.retrieve_async.assert_not_called()
        assert "missing_slot" in result.update["messages"][0].content

    def test_empty_slot_ids_returns_zero_chunk_xml(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock()
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {},
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 5,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=[], runtime=runtime))

        retrieval_service.retrieve_async.assert_not_called()
        assert result.update["remaining_searches"] == 2
        assert result.update["next_marker_index"] == 5
        assert result.update["marker_to_chunk_id"] == {}
        assert "<chunks_retrieved>0</chunks_retrieved>" in result.update["messages"][0].content

    def test_remaining_searches_decremented(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("a1b2c3d4", "content", 0.9)]
        )
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=["slot_one"], runtime=runtime))
        assert result.update["remaining_searches"] == 2

        state.update({k: v for k, v in result.update.items() if k != "messages"})

        result = asyncio.run(search_fn(slot_ids=["slot_one"], runtime=runtime))
        assert result.update["remaining_searches"] == 1

    def test_repeated_searches_use_monotonic_markers(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            side_effect=[
                [_make_candidate_node("a1b2c3d4", "first evidence", 0.9)],
                [_make_candidate_node("e5f6a7b8", "second evidence", 0.8)],
            ]
        )
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        first = asyncio.run(search_fn(slot_ids=["slot_one"], runtime=runtime))
        state.update({k: v for k, v in first.update.items() if k != "messages"})

        second = asyncio.run(search_fn(slot_ids=["slot_one"], runtime=runtime))

        assert 'marker="c0"' in first.update["messages"][0].content
        assert 'marker="c1"' in second.update["messages"][0].content
        assert 'marker="c0"' not in second.update["messages"][0].content
        assert second.update["marker_to_chunk_id"]["c0"]["chunk_id"] == "a1b2c3d4"
        assert second.update["marker_to_chunk_id"]["c1"]["chunk_id"] == "e5f6a7b8"
        assert second.update["next_marker_index"] == 2

    def test_retrieval_zero_results(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(return_value=[])
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=["slot_one"], runtime=runtime))

        assert result.update["remaining_searches"] == 2
        assert result.update["next_marker_index"] == 0
        assert result.update["marker_to_chunk_id"] == {}
        assert "<chunks_retrieved>0</chunks_retrieved>" in result.update["messages"][0].content

    def test_retrieval_failure_returns_error_xml(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(side_effect=RuntimeError("connection refused"))
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 3,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=["slot_one"], runtime=runtime))

        assert "<error>" in result.update["messages"][0].content
        assert "connection refused" in result.update["messages"][0].content
        assert result.update["remaining_searches"] == 2
        assert result.update["marker_to_chunk_id"] == {}
        assert result.update["next_marker_index"] == 0

    def test_rejects_search_after_remaining_searches_exhausted(self) -> None:
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(
            return_value=[_make_candidate_node("a1b2c3d4", "content", 0.9)]
        )
        search_fn = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=MagicMock(),
            retriever_config=MagicMock(),
        )
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {},
            "remaining_searches": 0,
            "next_marker_index": 0,
        }
        runtime = _make_fake_runtime(state)

        result = asyncio.run(search_fn(slot_ids=["slot_one"], runtime=runtime))

        retrieval_service.retrieve_async.assert_not_called()
        assert result.update["remaining_searches"] == 0
        assert result.update["marker_to_chunk_id"] == {}
        assert result.update["next_marker_index"] == 0
        assert "<exit_prompt>" in result.update["messages"][0].content
        assert "不得再调用 search_knowledge_base" in result.update["messages"][0].content


class TestWriteSlotAnswers:
    def test_writes_answered_slot_and_optional_debug_sources(self) -> None:
        state: dict = {
            "answer_slots": {"lodging_standard_shanghai": _slot("lodging_standard_shanghai")},
            "source_pool": [],
            "marker_to_chunk_id": {
                "c0": {
                    "chunk_id": "doc_1",
                    "content": "Shanghai lodging is 500 per night.",
                    "title": "Travel Policy",
                    "source_path": "/docs/travel.md",
                    "candidate_slots": ["lodging_standard_shanghai"],
                }
            },
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=["lodging_standard_shanghai"],
            statuses=["answered"],
            answers=[" 上海住宿标准为500元每晚。 "],
            markers=[["[c0]"]],
            runtime=runtime,
        )

        assert isinstance(result, Command)
        slot = result.update["answer_slots"]["lodging_standard_shanghai"]
        assert slot["status"] == "answered"
        assert slot["answer"] == "上海住宿标准为500元每晚。"
        assert slot["markers"] == ["c0"]
        assert slot["sources"] == [
            {
                "chunk_id": "doc_1",
                "content": "Shanghai lodging is 500 per night.",
                "title": "Travel Policy",
                "source_path": "/docs/travel.md",
            }
        ]
        assert result.update["source_pool"] == []
        assert result.update["marker_to_chunk_id"] == {}
        assert "<slot_memory" not in result.update["messages"][0].content

    def test_writes_answered_slot_without_markers(self) -> None:
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [
                {
                    "chunk_id": "doc_1",
                    "content": "Search already populated the source pool.",
                    "title": "Doc",
                    "source_path": "/docs/doc.md",
                }
            ],
            "marker_to_chunk_id": {},
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=["slot_one"],
            statuses=["answered"],
            answers=["Answer written from recalled evidence."],
            runtime=runtime,
        )

        slot = result.update["answer_slots"]["slot_one"]
        assert slot["status"] == "answered"
        assert slot["answer"] == "Answer written from recalled evidence."
        assert slot["markers"] == []
        assert slot["sources"] == []
        assert result.update["source_pool"] == []
        assert result.update["marker_to_chunk_id"] == {}

    def test_accepts_parsed_answer_with_json_unsafe_punctuation(self) -> None:
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {
                "c0": {
                    "chunk_id": "doc_1",
                    "content": "Answer text",
                    "title": "Doc",
                    "source_path": "/docs/doc.md",
                    "candidate_slots": ["slot_one"],
                }
            },
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=["slot_one"],
            statuses=["answered"],
            answers=['需要主管审批，禁止使用"JSON"或A\\B格式。'],
            markers=[["c0"]],
            runtime=runtime,
        )

        slot = result.update["answer_slots"]["slot_one"]
        assert slot["status"] == "answered"
        assert slot["answer"] == '需要主管审批，禁止使用"JSON"或A\\B格式。'
        assert result.update["marker_to_chunk_id"] == {}

    def test_replaces_search_tool_messages_after_successful_write(self) -> None:
        search_message = ToolMessage(
            content="<search_results>large evidence payload</search_results>",
            tool_call_id="search_call_1",
            name="search_knowledge_base",
            id="search_msg_1",
        )
        state: dict = {
            "messages": [search_message],
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {
                "c0": {
                    "chunk_id": "doc_1",
                    "content": "Answer text",
                    "title": "Doc",
                    "source_path": "/docs/doc.md",
                    "candidate_slots": ["slot_one"],
                }
            },
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=["slot_one"],
            statuses=["answered"],
            answers=["需要主管审批。"],
            markers=[["c0"]],
            runtime=runtime,
        )

        messages = result.update["messages"]
        assert isinstance(messages[0], RemoveMessage)
        assert messages[0].id == "search_msg_1"
        assert isinstance(messages[1], ToolMessage)
        assert messages[1].content == "[search results replaced by slot memory]"
        assert messages[1].name == "search_knowledge_base"
        assert messages[-1].content == "Wrote 1 answer slot(s). Search marker map cleared."

    def test_includes_exit_prompt_when_search_budget_exhausted(self) -> None:
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {
                "c0": {
                    "chunk_id": "doc_1",
                    "content": "Answer text",
                    "title": "Doc",
                    "source_path": "/docs/doc.md",
                    "candidate_slots": ["slot_one"],
                }
            },
            "remaining_searches": 0,
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=["slot_one"],
            statuses=["answered"],
            answers=["Answer"],
            markers=[["c0"]],
            runtime=runtime,
        )

        assert "<exit_prompt>" in result.update["messages"][0].content
        assert "只允许调用 read_slot_memory(mode=\"final\")" in result.update["messages"][0].content

    def test_rejects_unknown_marker_atomically(self) -> None:
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {},
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=["slot_one"],
            statuses=["answered"],
            answers=["Answer"],
            markers=[["c404"]],
            runtime=runtime,
        )

        assert "answer_slots" not in result.update
        assert "source_pool" not in result.update
        assert "marker_to_chunk_id" not in result.update
        assert result.update["write_rejections"] == {"unknown_marker": 1}

    def test_accepts_cross_slot_marker_when_marker_exists(self) -> None:
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {
                "c0": {
                    "chunk_id": "doc_1",
                    "content": "Answer text",
                    "title": "Doc",
                    "source_path": "/docs/doc.md",
                    "candidate_slots": ["other_slot"],
                }
            },
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=["slot_one"],
            statuses=["answered"],
            answers=["Answer"],
            markers=[["c0"]],
            runtime=runtime,
        )

        slot = result.update["answer_slots"]["slot_one"]
        assert slot["status"] == "answered"
        assert slot["markers"] == ["c0"]
        assert slot["sources"] == [
            {
                "chunk_id": "doc_1",
                "content": "Answer text",
                "title": "Doc",
                "source_path": "/docs/doc.md",
            }
        ]
        assert result.update["marker_to_chunk_id"] == {}

    @pytest.mark.parametrize(
        ("slot_ids", "statuses", "answers", "markers"),
        [
            (["slot_one"], ["answered", "answered"], ["Answer"], [["c0"]]),
            (["slot_one"], ["unsupported"], ["Answer"], [["c0"]]),
        ],
    )
    def test_rejects_invalid_args_or_status(
        self,
        slot_ids: list[str],
        statuses: list[str],
        answers: list[str],
        markers: list[list[str]],
    ) -> None:
        state: dict = {
            "answer_slots": {"slot_one": _slot("slot_one")},
            "source_pool": [],
            "marker_to_chunk_id": {
                "c0": {
                    "chunk_id": "doc_1",
                    "content": "Answer text",
                    "title": "Doc",
                    "source_path": "/docs/doc.md",
                    "candidate_slots": ["slot_one"],
                }
            },
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=slot_ids,
            statuses=statuses,
            answers=answers,
            markers=markers,
            runtime=runtime,
        )

        assert "answer_slots" not in result.update
        assert result.update["write_rejections"] == {"invalid_args": 1}

    def test_rejects_unknown_slot(self) -> None:
        state: dict = {
            "answer_slots": {},
            "source_pool": [],
            "marker_to_chunk_id": {},
            "write_rejections": {},
        }
        runtime = _make_fake_runtime(state)

        result = make_write_slot_answers()(
            slot_ids=["missing_slot"],
            statuses=["unanswerable"],
            answers=["No evidence"],
            markers=[[]],
            runtime=runtime,
        )

        assert "answer_slots" not in result.update
        assert result.update["write_rejections"] == {"unknown_slot": 1}


class TestReadSlotMemory:
    def test_reads_status_mode_compact_xml(self) -> None:
        state: dict = {
            "answer_slots": {
                "slot_one": {
                    **_slot("slot_one"),
                    "status": "answered",
                    "answer": "Answer",
                    "markers": ["c0"],
                    "sources": [{"chunk_id": "doc_1"}],
                }
            }
        }
        runtime = _make_fake_runtime(state)

        result = make_read_slot_memory()(mode="status", runtime=runtime)

        content = result.update["messages"][0].content
        assert '<slot_memory mode="status">' in content
        assert '<slot id="slot_one" required="true" status="answered" sources="1" />' in content
        assert "slot_one?" not in content
        assert "Answer" not in content
        assert "final_memory_read" not in result.update

    def test_final_mode_sets_final_memory_read(self) -> None:
        state: dict = {
            "answer_slots": {
                "required_slot": {
                    **_slot("required_slot"),
                    "status": "answered",
                    "answer": "Required answer",
                    "markers": ["c0"],
                    "sources": [{"chunk_id": "doc_1"}],
                },
                "optional_slot": {
                    **_slot("optional_slot", required=False),
                    "status": "answered",
                    "answer": "Optional answer",
                    "markers": ["c1"],
                    "sources": [{"chunk_id": "doc_2"}],
                },
            }
        }
        runtime = _make_fake_runtime(state)

        result = make_read_slot_memory()(mode="final", runtime=runtime)

        content = result.update["messages"][0].content
        assert result.update["final_memory_read"] is True
        assert 'id="required_slot"' in content
        assert "Required answer" in content
        assert 'id="optional_slot"' not in content
        assert "Optional answer" not in content

    def test_rejects_invalid_mode(self) -> None:
        runtime = _make_fake_runtime({"answer_slots": {}})

        result = make_read_slot_memory()(mode="everything", runtime=runtime)

        assert result.update["messages"][0].content.startswith("Error:")
        assert "final_memory_read" not in result.update
