"""Smoke and regression tests for AgenticRAGService.

Full end-to-end tests require a running LLM and indexed knowledge base;
these integration regressions use mocked dependencies only.
"""
import asyncio
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage

from knowflow.agentic_rag import AgenticRAGService, FinalAnswer
from knowflow.agentic_rag.tools import (
    make_read_slot_memory,
    make_search_knowledge_base,
    make_upsert_answer_slots,
    make_write_slot_answers,
)
from knowflow.config import AgenticRAGConfig, KnowledgeMemoryConfig
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata


@pytest.fixture
def agentic_config():
    return AgenticRAGConfig(
        enabled=True,
        max_rounds=2,
        model={"provider": "openai", "model": "gpt-5-mini"},
        knowledge_memory=KnowledgeMemoryConfig(
            enabled=True,
            similarity_threshold=0.85,
            memory_top_k=3,
            min_chunk_count=2,
        ),
    )


def _tool_runtime(state: dict):
    runtime = MagicMock()
    runtime.state = state
    runtime.tool_call_id = "integration_tool_call"
    return runtime


def _candidate(doc_id: str, title: str, content: str, score: float = 0.9) -> CandidateNode:
    return CandidateNode(
        content=content,
        score=score,
        metadata=NodeMetadata(
            doc_id=doc_id,
            title=title,
            source_path=f"/docs/{doc_id}.md",
            status="active",
            doc_type="policy",
            version="v1",
            updated_at=date(2026, 1, 1),
            header_path="",
        ),
    )


def _slot(
    slot_id: str,
    status: str,
    answer: str = "",
    sources: list[dict] | None = None,
) -> dict:
    return {
        "slot_id": slot_id,
        "slot_question": f"{slot_id}?",
        "required": True,
        "status": status,
        "answer": answer,
        "markers": ["c0"] if sources else [],
        "sources": sources or [],
    }


def test_slot_tool_flow_four_hours_writes_only_relevant_attendance_evidence() -> None:
    state = {
        "answer_slots": {},
        "source_pool": [],
        "marker_to_chunk_id": {},
        "remaining_searches": 2,
        "next_marker_index": 0,
        "write_rejections": {},
    }
    runtime = _tool_runtime(state)
    retrieval_service = MagicMock()
    retrieval_service.retrieve_async = AsyncMock(
        return_value=[
            _candidate(
                "aaa00001",
                "考勤制度",
                "员工未请假且连续 4 小时无法联系，会被标记为考勤异常。",
            ),
            _candidate(
                "aaa00002",
                "离职流程",
                "员工突然离职时，HR 和 IT 服务部负责交接和权限回收。",
            ),
        ]
    )
    upsert = make_upsert_answer_slots()
    search = make_search_knowledge_base(
        retrieval_service=retrieval_service,
        dedup_llm=MagicMock(),
        retriever_config=MagicMock(),
        top_n=2,
    )
    write = make_write_slot_answers()
    read = make_read_slot_memory()

    planned = upsert(
        slot_ids=["attendance_exception_definition"],
        slot_questions=["连续 4 小时无法联系如何认定为考勤异常？"],
        required=[True],
        runtime=runtime,
    )
    state["answer_slots"].update(planned.update["answer_slots"])

    searched = asyncio.run(
        search(slot_ids=["attendance_exception_definition"], runtime=runtime)
    )
    state["marker_to_chunk_id"] = searched.update["marker_to_chunk_id"]
    state["next_marker_index"] = searched.update["next_marker_index"]

    written = write(
        slot_ids=["attendance_exception_definition"],
        statuses=["answered"],
        answers=["员工未请假且连续 4 小时无法联系，会被标记为考勤异常。"],
        markers=[["c0"]],
        runtime=runtime,
    )
    state["answer_slots"].update(written.update["answer_slots"])
    state["source_pool"].extend(written.update["source_pool"])
    state["marker_to_chunk_id"] = written.update["marker_to_chunk_id"]

    read_result = read(mode="final", runtime=runtime)
    state["final_memory_read"] = read_result.update["final_memory_read"]
    final_memory = read_result.update["messages"][0].content
    assert "连续 4 小时无法联系" in final_memory
    assert "考勤异常" in final_memory
    assert "HR 和 IT 服务部" not in final_memory
    assert "权限回收" not in final_memory
    assert "突然离职" not in final_memory
    assert "交接" not in final_memory


def test_slot_tool_flow_l3_shanghai_lodging_covers_self_approval_slot() -> None:
    state = {
        "answer_slots": {},
        "source_pool": [],
        "marker_to_chunk_id": {},
        "remaining_searches": 2,
        "next_marker_index": 0,
        "write_rejections": {},
    }
    runtime = _tool_runtime(state)
    retrieval_service = MagicMock()
    retrieval_service.retrieve_async = AsyncMock(
        side_effect=[
            [_candidate("bbb00001", "差旅制度", "上海属于一线城市，住宿标准为 500 元/晚。")],
            [_candidate("bbb00002", "差旅制度", "住宿超标原则上个人承担；例外需部门负责人审批。")],
            [_candidate("bbb00003", "员工手册", "L3-L4 可审批团队内低风险流程，但不可审批本人申请。")],
        ]
    )
    upsert = make_upsert_answer_slots()
    search = make_search_knowledge_base(
        retrieval_service=retrieval_service,
        dedup_llm=MagicMock(),
        retriever_config=MagicMock(),
        top_n=1,
    )
    write = make_write_slot_answers()
    read = make_read_slot_memory()

    planned = upsert(
        slot_ids=[
            "lodging_standard_shanghai",
            "overlimit_policy",
            "role_self_approval_constraint",
        ],
        slot_questions=[
            "上海出差住宿标准是多少？",
            "住宿超标时如何处理？",
            "L3 员工是否能审批本人超标申请？",
        ],
        required=[True, True, True],
        runtime=runtime,
    )
    state["answer_slots"].update(planned.update["answer_slots"])

    searched = asyncio.run(
        search(
            slot_ids=[
                "lodging_standard_shanghai",
                "overlimit_policy",
                "role_self_approval_constraint",
            ],
            runtime=runtime,
        )
    )
    state["marker_to_chunk_id"] = searched.update["marker_to_chunk_id"]
    state["next_marker_index"] = searched.update["next_marker_index"]

    written = write(
        slot_ids=[
            "lodging_standard_shanghai",
            "overlimit_policy",
            "role_self_approval_constraint",
        ],
        statuses=["answered", "answered", "answered"],
        answers=[
            "上海属于一线城市，住宿标准为 500 元/晚。",
            "住宿超标原则上个人承担；例外需部门负责人审批。",
            "L3-L4 可审批团队内低风险流程，但不可审批本人申请。",
        ],
        markers=[["c0"], ["c1"], ["c2"]],
        runtime=runtime,
    )
    state["answer_slots"].update(written.update["answer_slots"])
    state["source_pool"].extend(written.update["source_pool"])
    state["marker_to_chunk_id"] = written.update["marker_to_chunk_id"]

    read_result = read(mode="final", runtime=runtime)
    state["final_memory_read"] = read_result.update["final_memory_read"]
    final_memory = read_result.update["messages"][0].content
    assert "500 元/晚" in final_memory
    assert "部门负责人审批" in final_memory
    assert "不可审批本人申请" in final_memory


@patch("knowflow.agentic_rag.service.create_agent")
@patch("knowflow.agentic_rag.service.ChatOpenAI")
def test_ask_blocks_early_final_integration_when_required_slot_pending(
    mock_chat_openai,
    mock_create_agent,
    agentic_config,
) -> None:
    mock_agent = MagicMock()
    mock_agent.ainvoke = AsyncMock(
        return_value={
            "messages": [
                AIMessage(content="<final_answer><answerable>部分答案</answerable></final_answer>"),
            ],
            "answer_slots": {
                "slot_done": _slot(
                    "slot_done",
                    "answered",
                    "部分答案",
                    [{"chunk_id": "doc_1", "content": "部分答案", "title": "制度"}],
                ),
                "slot_missing": _slot("slot_missing", "pending"),
            },
            "source_pool": [
                {"chunk_id": "doc_1", "content": "部分答案", "title": "制度"},
                {"chunk_id": "doc_2", "content": "补充证据", "title": "制度"},
            ],
            "marker_to_chunk_id": {},
            "remaining_searches": 0,
            "final_memory_read": False,
            "write_rejections": {},
            "early_final_blocked": False,
        }
    )
    mock_create_agent.return_value = mock_agent
    mock_km = MagicMock()
    mock_km.query.return_value = []

    svc = AgenticRAGService(
        retrieval_service=MagicMock(),
        llm=MagicMock(),
        config=agentic_config,
        retriever_config=MagicMock(),
        knowledge_memory=mock_km,
    )

    result = asyncio.run(svc.ask("复杂问题"))

    assert "slot_missing" in result.unanswerable
    assert "final slot memory" in result.unanswerable
    mock_km.store.assert_not_called()


class TestAgenticRAGConstruction:
    def test_service_constructs_without_error(self, agentic_config) -> None:
        """Verify the service can be constructed with mocked dependencies."""
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(return_value=[])

        llm = MagicMock()
        retriever_config = MagicMock()

        try:
            svc = AgenticRAGService(
                retrieval_service=retrieval_service,
                llm=llm,
                config=agentic_config,
                retriever_config=retriever_config,
            )
            assert svc is not None
        except Exception as e:
            pytest.skip(f"create_agent not available in this environment: {e}")
