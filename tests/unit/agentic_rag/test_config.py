import pytest
from pydantic import ValidationError

from knowflow.config import AgenticRAGConfig, KnowledgeMemoryConfig, RuntimeConfig


class TestKnowledgeMemoryConfig:
    def test_defaults(self) -> None:
        cfg = KnowledgeMemoryConfig()
        assert cfg.enabled is True
        assert cfg.similarity_threshold == 0.85
        assert cfg.memory_top_k == 3
        assert cfg.min_chunk_count == 2

    def test_similarity_threshold_must_be_between_0_and_1(self) -> None:
        with pytest.raises(ValidationError):
            KnowledgeMemoryConfig(similarity_threshold=1.5)

    def test_memory_top_k_must_be_positive(self) -> None:
        with pytest.raises(ValidationError):
            KnowledgeMemoryConfig(memory_top_k=0)


class TestAgenticRAGConfig:
    def test_requires_model(self) -> None:
        with pytest.raises(ValidationError):
            AgenticRAGConfig()

    def test_with_minimal_model(self) -> None:
        cfg = AgenticRAGConfig(
            model={"provider": "openai", "model": "gpt-5-mini"}
        )
        assert cfg.max_rounds == 3
        assert cfg.knowledge_memory.enabled is True

    def test_max_rounds_must_be_at_least_1(self) -> None:
        with pytest.raises(ValidationError):
            AgenticRAGConfig(
                max_rounds=0,
                model={"provider": "openai", "model": "gpt-5-mini"},
            )
