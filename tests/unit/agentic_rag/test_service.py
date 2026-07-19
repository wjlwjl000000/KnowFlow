import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from knowflow.agentic_rag.models import (
    AgenticRAGContext,
    FinalAnswer,
    KnowFlowAgentState,
)
from knowflow.agentic_rag.service import AgenticRAGService
from knowflow.config import AgenticRAGConfig, KnowledgeMemoryConfig


@pytest.fixture
def mock_retrieval_service() -> MagicMock:
    svc = MagicMock()
    svc.retrieve_async = AsyncMock(return_value=[])
    return svc


@pytest.fixture
def mock_llm() -> MagicMock:
    llm = MagicMock()
    llm.ainvoke = AsyncMock(
        return_value=FinalAnswer(
            answerable="test answer",
            unanswerable=None,
            sources=["[test doc] test content"],
        )
    )
    return llm


@pytest.fixture
def agentic_config() -> AgenticRAGConfig:
    return AgenticRAGConfig(
        enabled=True,
        max_rounds=3,
        model={"provider": "openai", "model": "gpt-5-mini"},
        knowledge_memory=KnowledgeMemoryConfig(
            enabled=True,
            similarity_threshold=0.85,
            memory_top_k=3,
            min_chunk_count=2,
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


class TestAgenticRAGService:
    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_regenerates_healthy_final_from_clean_slot_memory(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(
                        content="<final_answer><answerable>agent final</answerable></final_answer>"
                    )
                ],
                "answer_slots": {
                    "lodging_standard": _slot(
                        "lodging_standard", "answered", "lodging is 500"
                    ),
                },
                "source_pool": [
                    {
                        "chunk_id": "id_abc",
                        "content": "raw source must stay outside the final prompt",
                        "title": "Travel Policy",
                    }
                ],
                "marker_to_chunk_id": {},
                "remaining_searches": 1,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent
        mock_llm.ainvoke = AsyncMock(
            return_value=AIMessage(
                content="<final_answer><answerable>clean final</answerable></final_answer>"
            )
        )

        service = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        result = asyncio.run(service.ask("What is the lodging limit?"))

        assert result.answerable == "clean final"
        final_messages = mock_llm.ainvoke.call_args.args[0]
        assert len(final_messages) == 2
        assert isinstance(final_messages[0], SystemMessage)
        assert isinstance(final_messages[1], HumanMessage)
        assert "What is the lodging limit?" in final_messages[1].content
        assert "lodging is 500" in final_messages[1].content
        assert "raw source must stay outside the final prompt" not in final_messages[1].content

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_skips_clean_final_when_required_slot_is_pending(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(
                        content="<final_answer><answerable>partial answer</answerable></final_answer>"
                    )
                ],
                "answer_slots": {
                    "pending_slot": _slot("pending_slot", "pending"),
                },
                "source_pool": [],
                "marker_to_chunk_id": {},
                "remaining_searches": 0,
                "final_memory_read": False,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent

        service = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        asyncio.run(service.ask("complex question"))

        mock_llm.ainvoke.assert_not_called()

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_creates_agent_with_tools_and_middleware(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(content="<final_answer>\n<answerable>answer</answerable>\n</final_answer>"),
                ],
                "answer_slots": {},
                "source_pool": [],
                "marker_to_chunk_id": {},
                "remaining_searches": 3,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent

        AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        mock_chat_openai.assert_called_once()
        assert mock_chat_openai.call_args.kwargs["temperature"] == 0

        mock_create_agent.assert_called_once()
        call_kwargs = mock_create_agent.call_args.kwargs
        assert "tools" in call_kwargs
        assert len(call_kwargs["tools"]) == 4
        tool_names = {tool.__name__ for tool in call_kwargs["tools"]}
        assert tool_names == {
            "upsert_answer_slots",
            "search_knowledge_base",
            "write_slot_answers",
            "read_slot_memory",
        }
        assert call_kwargs["state_schema"] == KnowFlowAgentState
        assert call_kwargs["context_schema"] == AgenticRAGContext
        assert len(call_kwargs["middleware"]) == 3
        middleware_names = {middleware.name for middleware in call_kwargs["middleware"]}
        assert middleware_names == {
            "inject_draft_memory",
            "guard_invalid_tool_calls",
            "guard_final_xml",
        }

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_initializes_slot_state(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(content="<final_answer>\n<answerable>answer</answerable>\n</final_answer>"),
                ],
                "answer_slots": {},
                "source_pool": [],
                "marker_to_chunk_id": {},
                "remaining_searches": 3,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        asyncio.run(svc.ask("test question"))

        input_dict = mock_agent.ainvoke.call_args.args[0]
        assert input_dict["remaining_searches"] == agentic_config.max_rounds
        assert input_dict["answer_slots"] == {}
        assert input_dict["source_pool"] == []
        assert input_dict["marker_to_chunk_id"] == {}
        assert input_dict["next_marker_index"] == 0
        assert input_dict["final_memory_read"] is False
        assert input_dict["write_rejections"] == {
            "invalid_args": 0,
            "unknown_slot": 0,
            "unknown_marker": 0,
            "shallow_answer": 0,
        }
        assert input_dict["early_final_blocked"] is False
        assert "sub_queries" not in input_dict
        assert "mastered_info" not in input_dict

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_only_prints_aggregate_cache_log(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
        capsys,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(
                        content="<final_answer><answerable>answer</answerable></final_answer>",
                        usage_metadata={
                            "input_tokens": 100,
                            "output_tokens": 20,
                            "total_tokens": 120,
                            "input_token_details": {"cache_read": 40},
                        },
                    ),
                    AIMessage(
                        content="",
                        usage_metadata={
                            "input_tokens": 300,
                            "output_tokens": 30,
                            "total_tokens": 330,
                            "input_token_details": {"cache_read": 210},
                        },
                    ),
                ],
                "answer_slots": {},
                "source_pool": [],
                "marker_to_chunk_id": {},
                "remaining_searches": 3,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        result = asyncio.run(svc.ask("test question"))
        captured = capsys.readouterr()

        assert result.answerable == "answer"
        assert captured.out.strip() == (
            "[cache] summary: calls=2 total_input=400 total_cached=250 "
            "total_output=50 cache_hit_rate=62.5%"
        )
        assert "[cache] call#" not in captured.out
        assert "[ask]" not in captured.out
        assert "[parse]" not in captured.out
        assert "HEALTH" not in captured.out
        assert svc.last_cache_stats == {
            "calls": 2,
            "input_tokens": 400,
            "cached_tokens": 250,
            "output_tokens": 50,
            "cache_hit_rate": 62.5,
        }

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_returns_final_answer_with_sources_and_citations(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(content="<final_answer>\n<answerable>lodging is 500</answerable>\n</final_answer>"),
                ],
                "answer_slots": {
                    "lodging_standard": _slot("lodging_standard", "answered", "lodging is 500"),
                },
                "source_pool": [
                    {"chunk_id": "id_abc", "content": "lodging is 500", "title": "Travel Policy"},
                ],
                "marker_to_chunk_id": {},
                "remaining_searches": 2,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        result = asyncio.run(svc.ask("travel reimbursement limit?"))

        assert isinstance(result, FinalAnswer)
        assert result.answerable == "lodging is 500"
        assert result.sources == ["lodging is 500"]
        assert result.citations == [
            {
                "doc_id": "id_abc",
                "title": "Travel Policy",
                "source_path": "",
                "quote": "lodging is 500",
            }
        ]

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_phase1_no_knowledge_memory_no_crash(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(content="<final_answer>\n<answerable>answer</answerable>\n</final_answer>"),
                ],
                "answer_slots": {},
                "source_pool": [],
                "marker_to_chunk_id": {},
                "remaining_searches": 3,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        result = asyncio.run(svc.ask("question"))
        assert isinstance(result, FinalAnswer)

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_precipitates_knowledge_memory_when_final_is_healthy(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(content="<final_answer>\n<answerable>lodging is 500 and transit reimburses actuals</answerable>\n</final_answer>"),
                ],
                "answer_slots": {
                    "lodging_standard": _slot("lodging_standard", "answered", "lodging is 500"),
                    "transit_policy": _slot("transit_policy", "answered", "transit reimburses actuals"),
                },
                "source_pool": [
                    {"chunk_id": "id_a", "content": "lodging is 500", "title": "Policy"},
                    {"chunk_id": "id_b", "content": "transit reimburses actuals", "title": "Policy"},
                ],
                "marker_to_chunk_id": {},
                "remaining_searches": 1,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent

        mock_km = MagicMock()
        mock_km.query.return_value = []

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
            knowledge_memory=mock_km,
        )

        asyncio.run(svc.ask("travel reimbursement limit?"))
        mock_km.store.assert_called_once()

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_skips_precipitation_when_too_few_sources(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(content="<final_answer>\n<answerable>short answer</answerable>\n</final_answer>"),
                ],
                "answer_slots": {
                    "short_slot": _slot("short_slot", "answered", "short answer"),
                },
                "source_pool": [{"chunk_id": "id_a", "content": "short answer", "title": "Doc"}],
                "marker_to_chunk_id": {},
                "remaining_searches": 2,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent

        mock_km = MagicMock()
        mock_km.query.return_value = []

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
            knowledge_memory=mock_km,
        )

        asyncio.run(svc.ask("simple question"))
        mock_km.store.assert_not_called()

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_blocks_early_final_when_required_slot_pending(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(content="<final_answer><answerable>partial answer</answerable></final_answer>"),
                ],
                "answer_slots": {
                    "slot_done": _slot(
                        "slot_done",
                        "answered",
                        "partial answer",
                        [{"chunk_id": "doc_1", "content": "partial answer", "title": "Policy"}],
                    ),
                    "slot_missing": _slot("slot_missing", "pending"),
                },
                "source_pool": [
                    {"chunk_id": "doc_1", "content": "partial answer", "title": "Policy"},
                    {"chunk_id": "doc_2", "content": "more evidence", "title": "Policy"},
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
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
            knowledge_memory=mock_km,
        )

        result = asyncio.run(svc.ask("complex question"))

        assert "slot_missing" in result.unanswerable
        assert "final slot memory" in result.unanswerable
        mock_km.store.assert_not_called()

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_blocks_knowledge_memory_when_final_missing_xml_tags(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "messages": [
                    AIMessage(content="plain final answer without XML tags"),
                ],
                "answer_slots": {
                    "slot_done": _slot(
                        "slot_done",
                        "answered",
                        "plain final answer without XML tags",
                        [
                            {
                                "chunk_id": "doc_1",
                                "content": "evidence one",
                                "title": "Policy",
                            }
                        ],
                    ),
                },
                "source_pool": [
                    {"chunk_id": "doc_1", "content": "evidence one", "title": "Policy"},
                    {"chunk_id": "doc_2", "content": "evidence two", "title": "Policy"},
                ],
                "marker_to_chunk_id": {},
                "remaining_searches": 1,
                "final_memory_read": True,
                "write_rejections": {},
                "early_final_blocked": False,
            }
        )
        mock_create_agent.return_value = mock_agent
        mock_km = MagicMock()
        mock_km.query.return_value = []

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
            knowledge_memory=mock_km,
        )

        result = asyncio.run(svc.ask("complex question"))

        assert result.answerable == "plain final answer without XML tags"
        assert "final answer XML" in result.unanswerable
        mock_km.store.assert_not_called()
