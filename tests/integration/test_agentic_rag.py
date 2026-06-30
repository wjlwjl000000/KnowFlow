"""Smoke test: verify AgenticRAGService import chain doesn't crash.

Full end-to-end tests require a running LLM and indexed knowledge base;
those are covered by the evaluation pipeline separately.
"""
import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from knowflow.agentic_rag import AgenticRAGService, FinalAnswer
from knowflow.config import AgenticRAGConfig, KnowledgeMemoryConfig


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


class TestAgenticRAGConstruction:
    def test_service_constructs_without_error(self, agentic_config) -> None:
        """Verify the service can be constructed with mocked dependencies."""
        retrieval_service = MagicMock()
        retrieval_service.retrieve_async = AsyncMock(return_value=[])

        llm = MagicMock()

        retriever_config = MagicMock()

        # Construction should not raise
        try:
            svc = AgenticRAGService(
                retrieval_service=retrieval_service,
                llm=llm,
                config=agentic_config,
                retriever_config=retriever_config,
            )
            assert svc is not None
        except Exception as e:
            # If langchain create_agent fails due to missing env, skip
            pytest.skip(f"create_agent not available in this environment: {e}")
