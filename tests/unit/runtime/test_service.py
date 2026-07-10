"""Unit tests for RuntimeRAGService."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from knowflow.config import ContextConfig, ResponseConfig, LLMConfig, RuntimeConfig
from knowflow.config import (
    EvaluationConfig,
    KnowledgeBaseConfig,
    ParserConfig,
    EmbeddingConfig,
    HybridConfig,
    RetrieverConfig,
    PhoenixConfig,
    RagasConfig,
)
from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.contracts.runtime import PARTIAL_PREFIX
from knowflow.runtime.models import LLMAnswerDecision
from knowflow.runtime.service import RuntimeRAGService, _build_llm


# ---------------------------------------------------------------------------
# Helpers & fixtures
# ---------------------------------------------------------------------------


def _make_metadata(doc_id: str = "0f4a9b21", title: str = "测试文档") -> NodeMetadata:
    return NodeMetadata(
        doc_id=doc_id,
        title=title,
        source_path="documents/test.md",
        status="active",
        doc_type="policy",
        version="v1.0",
        updated_at=date.today(),
    )


def _make_context(
    content: str = "测试内容",
    doc_id: str = "0f4a9b21",
    title: str = "测试文档",
) -> CandidateNode:
    return CandidateNode(content=content, metadata=_make_metadata(doc_id, title), score=0.9)


class FakeLLMCall:
    """Records the prompt arguments passed to the LLM on a single invoke()."""

    def __init__(self, system_prompt: str, human_prompt: str) -> None:
        self.system_prompt = system_prompt
        self.human_prompt = human_prompt


class FakeLLM:
    """Drop-in replacement for ChatOpenAI.with_structured_output() with call tracking."""

    def __init__(self) -> None:
        self.calls: list[FakeLLMCall] = []
        self.return_value = None
        self.side_effect: list | None = None
        self._invoke_count = 0

    def invoke(self, messages: list) -> LLMAnswerDecision:
        self._invoke_count += 1
        system_prompt = messages[0].content
        human_prompt = messages[1].content
        self.calls.append(FakeLLMCall(system_prompt, human_prompt))

        if self.side_effect is not None:
            idx = self._invoke_count - 1
            if idx < len(self.side_effect):
                result = self.side_effect[idx]
            else:
                result = self.side_effect[-1]
        else:
            result = self.return_value

        if isinstance(result, Exception):
            raise result
        return result

    def assert_not_called(self) -> None:
        assert self._invoke_count == 0, f"Expected 0 LLM calls but got {self._invoke_count}"


def _make_test_config(context_window: int = 128000, top_n: int = 8, partial_evidence_top_n: int = 3) -> RuntimeConfig:
    """Build a minimal valid RuntimeConfig for testing."""
    return RuntimeConfig(
        knowledge_base=KnowledgeBaseConfig(
            root="knowledge_base",
            registry="documents.json",
            documents_dir="documents",
            dataset="ragas_dataset.csv",
        ),
        parser=ParserConfig(type="sentence_splitter", chunk_size=512, overlap=80),
        embedding=EmbeddingConfig(provider="openai", model="text-embedding-3-small"),
        retriever=RetrieverConfig(
            strategy="hybrid_rrf",
            top_k=16,
            hybrid=HybridConfig(dense_weight=0.5, sparse_weight=0.5),
        ),
        context=ContextConfig(top_n=top_n),
        response=ResponseConfig(partial_evidence_top_n=partial_evidence_top_n),
        llm=LLMConfig(
            provider="openai",
            model="gpt-4.1-mini",
            prompt_id="answer_v1",
            context_window=context_window,
        ),
        phoenix=PhoenixConfig(endpoint="http://localhost:6006", project_name="test"),
        ragas=RagasConfig(metrics=["faithfulness"]),
        evaluation=EvaluationConfig(evaluator_sets={}),
    )


@pytest.fixture
def base_system_prompt() -> str:
    return "你是知识库回答判定模型。"


def test_build_llm_uses_deterministic_temperature(monkeypatch):
    calls = []

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def with_structured_output(self, schema):
            self.schema = schema
            return self

    monkeypatch.setattr("knowflow.runtime.service.ChatOpenAI", FakeChatOpenAI)

    _build_llm(_make_test_config())

    assert calls[0]["temperature"] == 0


@pytest.fixture
def mock_retrieval() -> MagicMock:
    return MagicMock()


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def test_config() -> RuntimeConfig:
    return _make_test_config()


@pytest.fixture
def runtime(
    mock_retrieval: MagicMock,
    fake_llm: FakeLLM,
    test_config: RuntimeConfig,
    base_system_prompt: str,
) -> RuntimeRAGService:
    """Create RuntimeRAGService with mock retrieval and fake LLM."""
    return RuntimeRAGService(
        retrieval_service=mock_retrieval,
        config=test_config,
        system_prompt=base_system_prompt,
        llm=fake_llm,
    )


def _no_evidence_decision() -> LLMAnswerDecision:
    return LLMAnswerDecision(response_type="partial_evidence", answer="", used_context_indices=[])


def _grounded_decision(answer: str, indices: list[int]) -> LLMAnswerDecision:
    return LLMAnswerDecision(response_type="grounded_answer", answer=answer, used_context_indices=indices)


def _invalid_partial_output() -> LLMAnswerDecision:
    """partial_evidence with non-empty answer -> invalid."""
    return LLMAnswerDecision(response_type="partial_evidence", answer="不该有回答", used_context_indices=[])


def _valid_partial_output() -> LLMAnswerDecision:
    return LLMAnswerDecision(response_type="partial_evidence", answer="", used_context_indices=[])


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestNoEvidence:
    def test_empty_context_returns_no_evidence_without_llm(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        mock_retrieval.retrieve.return_value = []
        result = runtime.ask("不存在的问题")
        assert result.response_type == "no_evidence"
        assert result.citations == []
        assert result.selected_context == []
        runtime.llm.assert_not_called()  # type: ignore[union-attr]


class TestPartialEvidence:
    def test_partial_evidence_uses_only_display_context(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        """partial_evidence_top_n=3, so only first 3 contexts appear in citations."""
        contexts = [
            _make_context(content=f"证据内容{i}", doc_id=f"{i:08d}")
            for i in range(5)
        ]
        mock_retrieval.retrieve.return_value = contexts
        runtime.llm.return_value = _valid_partial_output()  # type: ignore[union-attr]

        result = runtime.ask("无法完整回答的问题")

        assert result.response_type == "partial_evidence"
        assert len(result.citations) == 3  # partial_evidence_top_n = 3
        assert PARTIAL_PREFIX in result.answer
        for citation in result.citations:
            assert citation.quote in result.answer
        assert result.selected_context == contexts


class TestRetry:
    def test_retry_appends_xml_feedback_to_system_prompt_only(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        """First call returns invalid -> retry with error_feedback in system_prompt only."""
        contexts = [_make_context(content="证据内容", doc_id="aaaaaaaa")]
        mock_retrieval.retrieve.return_value = contexts
        runtime.llm.side_effect = [_invalid_partial_output(), _valid_partial_output()]  # type: ignore[union-attr]

        runtime.ask("问题")

        # Two LLM calls made
        assert len(runtime.llm.calls) == 2  # type: ignore[union-attr]

        # Second call has error_feedback in system_prompt
        call1 = runtime.llm.calls[1]  # type: ignore[union-attr]
        assert "<error_feedback>" in call1.system_prompt
        assert "<error_feedback>" not in call1.human_prompt

    def test_max_retries_exceeded_raises_error(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        """After max retries with invalid output, raise RuntimeError."""
        contexts = [_make_context(content="证据内容", doc_id="aaaaaaaa")]
        mock_retrieval.retrieve.return_value = contexts
        # All 3 attempts return invalid
        runtime.llm.side_effect = [  # type: ignore[union-attr]
            _invalid_partial_output(),
            _invalid_partial_output(),
            _invalid_partial_output(),
        ]

        with pytest.raises(RuntimeError, match="exceeded"):
            runtime.ask("问题")


class TestGroundedAnswer:
    def test_grounded_answer_flow(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        """LLM returns grounded_answer with valid indices."""
        ctx0 = _make_context(content="请假需要OA审批", doc_id="aaaaaaaa")
        ctx1 = _make_context(content="审批需要主管签字", doc_id="bbbbbbbb")
        contexts = [ctx0, ctx1]
        mock_retrieval.retrieve.return_value = contexts
        runtime.llm.return_value = _grounded_decision(  # type: ignore[union-attr]
            answer="请假需要OA审批，并且审批需要主管签字。",
            indices=[0, 1],
        )

        result = runtime.ask("如何请假？")

        assert result.response_type == "grounded_answer"
        assert result.answer == "请假需要OA审批，并且审批需要主管签字。"
        assert len(result.citations) == 2
        assert result.citations[0].doc_id == "aaaaaaaa"
        assert result.citations[1].doc_id == "bbbbbbbb"
        assert result.selected_context == contexts

    def test_grounded_answer_with_single_context(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        ctx = _make_context(content="核心证据内容", doc_id="aaaaaaaa")
        mock_retrieval.retrieve.return_value = [ctx]
        runtime.llm.return_value = _grounded_decision(  # type: ignore[union-attr]
            answer="核心证据内容表明结论成立。",
            indices=[0],
        )

        result = runtime.ask("问题")

        assert result.response_type == "grounded_answer"
        assert len(result.citations) == 1
        assert result.citations[0].quote == "核心证据内容"


class TestContextTooLong:
    def test_context_too_long_raises_error(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        """When total tokens exceed context_window, raise ValueError before any LLM call."""
        # Create a tiny context window
        tiny_config = _make_test_config(context_window=100)
        runtime._config = tiny_config

        long_content = "非常长的内容" * 50  # ~300 chars
        ctx = _make_context(content=long_content)
        mock_retrieval.retrieve.return_value = [ctx]

        with pytest.raises(ValueError, match=r"(?i)context too long"):
            runtime.ask("问题")

        # LLM should not be called
        runtime.llm.assert_not_called()  # type: ignore[union-attr]


class TestInvalidDecisionRetry:
    def test_retry_on_invalid_grounded_answer_empty_answer(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        """grounded_answer with empty answer should trigger retry."""
        contexts = [_make_context(content="证据", doc_id="aaaaaaaa")]
        mock_retrieval.retrieve.return_value = contexts
        runtime.llm.side_effect = [  # type: ignore[union-attr]
            _grounded_decision(answer="", indices=[0]),  # invalid: empty answer
            _valid_partial_output(),
        ]

        result = runtime.ask("问题")
        assert result.response_type == "partial_evidence"
        assert len(runtime.llm.calls) == 2  # type: ignore[union-attr]

    def test_retry_on_invalid_indices(
        self, runtime: RuntimeRAGService, mock_retrieval: MagicMock
    ) -> None:
        """grounded_answer with out-of-range index should trigger retry."""
        contexts = [_make_context(content="证据", doc_id="aaaaaaaa")]
        mock_retrieval.retrieve.return_value = contexts
        runtime.llm.side_effect = [  # type: ignore[union-attr]
            _grounded_decision(answer="回答", indices=[99]),  # invalid index
            _valid_partial_output(),
        ]

        result = runtime.ask("问题")
        assert result.response_type == "partial_evidence"
