"""E2E integration tests for the full Runtime RAG pipeline.

Uses MockEmbedding (no real API calls), temporary Chroma + BM25 indexes,
and a fake LLM to verify the ask() flow end-to-end.
"""

from __future__ import annotations

import os
import re
import tempfile
from datetime import date
from pathlib import Path

import pytest
from llama_index.core.embeddings.mock_embed_model import MockEmbedding
from llama_index.core.node_parser import SentenceSplitter
from llama_index.vector_stores.chroma import ChromaVectorStore

from knowflow.config import (
    ContextConfig,
    EmbeddingConfig,
    EvaluationConfig,
    KnowledgeBaseConfig,
    LLMConfig,
    ParserConfig,
    PhoenixConfig,
    RagasConfig,
    ResponseConfig,
    RetrieverConfig,
    RuntimeConfig,
)
from knowflow.contracts.retrieval import NodeMetadata
from knowflow.indexing.service import BM25Adapter, ChromaAdapter, IndexingService, MarkdownLoader
from knowflow.knowledge_base.models import RegisteredDocument
from knowflow.knowledge_base.registry import DocumentRegistry
from knowflow.retrieval.bm25_loader import BM25Loader
from knowflow.retrieval.service import RetrievalService
from knowflow.runtime.models import LLMAnswerDecision
from knowflow.runtime.service import RuntimeRAGService

if "IS_TESTING" not in os.environ:
    os.environ["IS_TESTING"] = "1"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_registered_doc(
    *,
    source_path: str,
    doc_id: str,
    title: str,
    status: str,
    doc_type: str = "policy",
    version: str = "v1.0",
) -> RegisteredDocument:
    return RegisteredDocument(
        doc_id=doc_id,
        title=title,
        status=status,
        doc_type=doc_type,
        version=version,
        updated_at=date.today(),
        source_path=source_path,
    )


def _make_runtime_config(kb_root: str) -> RuntimeConfig:
    """Minimal RuntimeConfig for tests using mock LLM + embeddings."""
    return RuntimeConfig(
        knowledge_base=KnowledgeBaseConfig(
            root=kb_root,
            registry="documents.json",
            documents_dir="documents",
            dataset="ragas_dataset.csv",
        ),
        parser=ParserConfig(type="sentence_splitter", chunk_size=512, overlap=80),
        embedding=EmbeddingConfig(provider="openai", model="text-embedding-3-small"),
        retriever=RetrieverConfig(strategy="vector", top_k=10),
        context=ContextConfig(top_n=5),
        response=ResponseConfig(partial_evidence_top_n=3),
        llm=LLMConfig(
            provider="openai",
            model="gpt-4.1-mini",
            prompt_id="answer_v1",
            context_window=128000,
        ),
        phoenix=PhoenixConfig(endpoint="http://localhost:6006", project_name="test"),
        ragas=RagasConfig(metrics=["faithfulness"]),
        evaluation=EvaluationConfig(evaluator_sets={}),
    )


class _FakeLLM:
    """A fake LLM that returns grounded_answer with the first context quoted."""

    def invoke(self, messages: list) -> LLMAnswerDecision:
        human = messages[1].content
        match = re.search(r'<context[^>]*>(.*?)</context>', human, re.DOTALL)
        first_ctx = match.group(1).strip() if match else "测试答案"
        return LLMAnswerDecision(
            response_type="grounded_answer",
            answer=f"根据公司政策：{first_ctx}",
            used_context_indices=[0],
        )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def indexed_runtime():
    """Build a RuntimeRAGService backed by temp Chroma + BM25 indexes.

    Creates two documents:
    - active: travel reimbursement policy v2
    - inactive: travel reimbursement policy v1
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        base = Path(tmpdir)

        # 1. Create markdown documents
        docs_dir = base / "documents"
        docs_dir.mkdir()
        active_md = docs_dir / "04_travel_reimbursement_policy_v2.md"
        active_md.write_text(
            "# 差旅报销制度 v2\n\n"
            "员工出差需提前在OA系统提交出差申请，"
            "经部门负责人审批后方可订票和住宿。"
            "报销需在返程后5个工作日内提交电子发票。",
            encoding="utf-8",
        )
        inactive_md = docs_dir / "03_travel_reimbursement_policy.md"
        inactive_md.write_text(
            "# 差旅报销制度 v1\n\n"
            "旧版报销流程：员工先自行垫付差旅费用，"
            "返程后提交纸质报销单和发票给财务部门。"
            "该版本已于2026年废弃，请使用v2版本。",
            encoding="utf-8",
        )

        # 2. Create registry
        registry = DocumentRegistry(
            base / "documents.json",
            {
                "documents/04_travel_reimbursement_policy_v2.md": _make_registered_doc(
                    source_path="documents/04_travel_reimbursement_policy_v2.md",
                    doc_id="a6c2f914",
                    title="星环科技差旅与报销制度",
                    status="active",
                    version="v2.0",
                ),
                "documents/03_travel_reimbursement_policy.md": _make_registered_doc(
                    source_path="documents/03_travel_reimbursement_policy.md",
                    doc_id="31d8a0ef",
                    title="星环科技差旅与报销制度",
                    status="inactive",
                    version="v1.0",
                ),
            },
        )

        # 3. Build indexes
        embed_model = MockEmbedding(embed_dim=384)
        parser = SentenceSplitter(chunk_size=512, chunk_overlap=80)

        loader = MarkdownLoader(kb_root=base)
        chroma = ChromaAdapter(base / "chroma", embed_model)
        bm25 = BM25Adapter(base / "bm25")

        indexing = IndexingService(
            registry=registry,
            loader=loader,
            parser=parser,
            vector_store=chroma,
            bm25_builder=bm25,
        )
        indexing.init()

        # 4. Build retrieval service
        collection = chroma._client.get_collection("knowflow_v1")
        vector_store = ChromaVectorStore(chroma_collection=collection)
        bm25_loader = BM25Loader(
            persist_dir=base / "bm25" / "bm25_index",
            top_k=10,
        )
        retrieval = RetrievalService(
            vector_store=vector_store,
            bm25_loader=bm25_loader,
            embed_model=embed_model,
        )

        # 5. Build runtime service with fake LLM
        config = _make_runtime_config(str(base))
        runtime = RuntimeRAGService(
            retrieval_service=retrieval,
            config=config,
            system_prompt="你是企业知识库问答助手。只根据上下文回答。",
            llm=_FakeLLM(),
        )

        yield runtime


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_active_policy_can_be_asked_through_runtime(indexed_runtime) -> None:
    """Full pipeline: active document should be retrievable and cited."""
    result = indexed_runtime.ask("员工出差如何提交报销？")

    assert result.response_type == "grounded_answer"
    assert len(result.citations) >= 1
    assert result.citations[0].doc_id == "a6c2f914"
    assert result.citations[0].title == "星环科技差旅与报销制度"


def test_inactive_document_not_in_retrieval_results(indexed_runtime) -> None:
    """Inactive v1 doc must not appear in selected_context."""
    result = indexed_runtime.ask("v1 travel policy details")

    sources = {c.metadata.source_path for c in result.selected_context}
    assert "documents/03_travel_reimbursement_policy.md" not in sources

    # Verify that the active doc *is* present
    assert len(result.selected_context) > 0
    assert all(
        c.metadata.status == "active" for c in result.selected_context
    ), f"Found inactive node: {[(c.metadata.status, c.metadata.source_path) for c in result.selected_context]}"
