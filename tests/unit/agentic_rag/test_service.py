import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState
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
            answerable="测试答案",
            unanswerable=None,
            sources=["[测试文档] 测试内容"],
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


class TestAgenticRAGService:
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
                "structured_response": FinalAnswer(
                    answerable="答案", unanswerable=None, sources=[]
                ),
                "state": KnowFlowAgentState(
                    messages=[],
                    sub_queries=[],
                    mastered_info=[],
                    source_pool=[],
                    marker_to_chunk_id={},
                    remaining_searches=3,
                ),
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        mock_create_agent.assert_called_once()
        call_kwargs = mock_create_agent.call_args.kwargs
        assert "tools" in call_kwargs
        assert len(call_kwargs["tools"]) == 2
        assert call_kwargs["state_schema"] == KnowFlowAgentState
        assert call_kwargs["response_format"] == FinalAnswer
        assert len(call_kwargs["middleware"]) == 1

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_passes_remaining_searches_from_config(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        """ainvoke must initialise remaining_searches = max_rounds."""
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "structured_response": FinalAnswer(
                    answerable="答案", unanswerable=None, sources=[]
                ),
                "state": KnowFlowAgentState(
                    messages=[],
                    sub_queries=[],
                    mastered_info=[],
                    source_pool=[],
                    marker_to_chunk_id={},
                    remaining_searches=3,
                ),
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        asyncio.run(svc.ask("测试问题"))

        call_args = mock_agent.ainvoke.call_args
        input_dict = call_args[0][0]
        assert input_dict["remaining_searches"] == agentic_config.max_rounds

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_returns_final_answer(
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
                "structured_response": FinalAnswer(
                    answerable="住宿500元/晚",
                    unanswerable=None,
                ),
                "state": KnowFlowAgentState(
                    messages=[],
                    sub_queries=["差旅报销上限？"],
                    mastered_info=["住宿500元/晚"],
                    source_pool=[{"chunk_id": "id_abc", "content": "住宿500元/晚", "title": "差旅制度"}],
                    marker_to_chunk_id={},
                    remaining_searches=2,
                ),
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
        )

        result = asyncio.run(svc.ask("差旅报销上限是多少？"))

        assert isinstance(result, FinalAnswer)
        assert result.answerable == "住宿500元/晚"
        assert result.sources == ["住宿500元/晚"]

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
        """Phase 1: without KM, ask() must work without errors."""
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "structured_response": FinalAnswer(
                    answerable="答案", unanswerable=None, sources=[]
                ),
                "state": KnowFlowAgentState(
                    messages=[],
                    sub_queries=[],
                    mastered_info=[],
                    source_pool=[],
                    marker_to_chunk_id={},
                    remaining_searches=3,
                ),
            }
        )
        mock_create_agent.return_value = mock_agent

        svc = AgenticRAGService(
            retrieval_service=mock_retrieval_service,
            llm=mock_llm,
            config=agentic_config,
            retriever_config=MagicMock(),
            # knowledge_memory=None (default)
        )

        result = asyncio.run(svc.ask("问题"))
        assert isinstance(result, FinalAnswer)

    @patch("knowflow.agentic_rag.service.create_agent")
    @patch("knowflow.agentic_rag.service.ChatOpenAI")
    def test_ask_precipitates_knowledge_memory_when_enough_sources(
        self,
        mock_chat_openai,
        mock_create_agent,
        mock_retrieval_service,
        mock_llm,
        agentic_config,
    ) -> None:
        """Phase 2: with KM injected, store when source_pool >= min_chunk_count."""
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "structured_response": FinalAnswer(
                    answerable="住宿500元/晚，交通实报实销",
                    unanswerable=None,
                    sources=["[制度] 第3.2条", "[制度] 第4.1条"],
                ),
                "state": KnowFlowAgentState(
                    messages=[],
                    sub_queries=["q1", "q2"],
                    mastered_info=["答1", "答2"],
                    source_pool=[{"chunk_id": "id_a", "content": "住宿500元/晚", "title": "制度"}, {"chunk_id": "id_b", "content": "交通实报实销", "title": "制度"}],
                    marker_to_chunk_id={},
                    remaining_searches=1,
                ),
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

        asyncio.run(svc.ask("差旅报销上限是多少？"))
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
        """Phase 2: skip store when source_pool < min_chunk_count."""
        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(
            return_value={
                "structured_response": FinalAnswer(
                    answerable="简单答案", unanswerable=None, sources=["[文档] 引用"]
                ),
                "state": KnowFlowAgentState(
                    messages=[],
                    sub_queries=["q1"],
                    mastered_info=["答1"],
                    source_pool=[{"chunk_id": "id_a", "content": "简单答案", "title": "文档"}],
                    marker_to_chunk_id={},
                    remaining_searches=2,
                ),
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

        asyncio.run(svc.ask("简单问题"))
        mock_km.store.assert_not_called()
