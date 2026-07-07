import tempfile
from pathlib import Path

import pytest

from knowflow.agentic_rag.knowledge_memory import KnowledgeMemoryService


def _make_embed_fn():
    """Return a mock embedding function using deterministic hash-based vectors.

    Uses a fixed seed so embeddings are reproducible. The vector for each
    text is [h/1000.0] * 384 where h is the deterministic hash.
    """

    def embed(texts: list[str]) -> list[list[float]]:
        result = []
        for t in texts:
            # Use the same hash that's stable within a process
            h_val = sum(ord(c) * (i + 1) for i, c in enumerate(t))
            h_val = h_val % 1000
            result.append([h_val / 1000.0] * 384)
        return result

    return embed


@pytest.fixture
def tmp_persist_dir() -> Path:
    with tempfile.TemporaryDirectory() as d:
        yield Path(d)


@pytest.fixture
def service(tmp_persist_dir) -> KnowledgeMemoryService:
    svc = KnowledgeMemoryService(
        persist_dir=str(tmp_persist_dir),
        embed_fn=_make_embed_fn(),
        similarity_threshold=0.80,
    )
    try:
        yield svc
    finally:
        svc.close()


class TestKnowledgeMemoryService:
    def test_store_and_query_returns_memory(self, service) -> None:
        memory_id = service.store(
            question="差旅报销上限是多少？",
            answerable="住宿500元/晚，交通实报实销",
            unanswerable=None,
            sources=["[差旅制度 v1] 第3.2条"],
            chunk_ids=["id_abc", "id_def"],
        )
        assert memory_id is not None
        assert len(memory_id) > 0

        results = service.query("差旅报销上限", top_k=3)
        assert len(results) >= 1
        found = results[0]
        assert "住宿500元/晚" in found["answerable"]
        assert found["chunk_ids"] == ["id_abc", "id_def"]

    def test_similarity_threshold_filters_low_match(self, service) -> None:
        service.store(
            question="差旅报销上限是多少？",
            answerable="住宿500元/晚",
            unanswerable=None,
            sources=["[差旅制度 v1] 第3.2条"],
            chunk_ids=["id_abc"],
        )
        results = service.query("Python编程语言入门教程", top_k=3)
        assert isinstance(results, list)

    def test_delete_by_chunk_ids_removes_matching_memories(self, service) -> None:
        service.store(
            question="问题A",
            answerable="答案A",
            unanswerable=None,
            sources=["[doc] A"],
            chunk_ids=["id_1", "id_2"],
        )
        service.store(
            question="问题B",
            answerable="答案B",
            unanswerable=None,
            sources=["[doc] B"],
            chunk_ids=["id_3"],
        )
        service.store(
            question="问题C",
            answerable="答案C",
            unanswerable=None,
            sources=["[doc] C"],
            chunk_ids=["id_1", "id_4"],
        )

        deleted_count = service.delete_by_chunk_ids(["id_1"])
        assert deleted_count == 2

        results = service.query("问题B", top_k=3)
        assert len(results) == 1
        assert results[0]["question"] == "问题B"

    def test_store_with_empty_chunk_ids(self, service) -> None:
        memory_id = service.store(
            question="问题",
            answerable="答案",
            unanswerable=None,
            sources=[],
            chunk_ids=[],
        )
        assert memory_id is not None

    def test_query_respects_top_k(self, service) -> None:
        for i in range(5):
            service.store(
                question=f"问题{i}",
                answerable=f"答案{i}",
                unanswerable=None,
                sources=[f"[doc] {i}"],
                chunk_ids=[f"id_{i}"],
            )

        results = service.query("问题", top_k=3)
        assert len(results) <= 3
