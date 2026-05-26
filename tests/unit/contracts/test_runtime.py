"""Unit tests for Citation and RuntimeResult contracts."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.contracts.runtime import PARTIAL_PREFIX, Citation, RuntimeResult


# ---------------------------------------------------------------------------
# Helpers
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


# ---------------------------------------------------------------------------
# Citation tests
# ---------------------------------------------------------------------------


class TestCitation:
    def test_valid_citation(self) -> None:
        c = Citation(
            doc_id="0f4a9b21",
            title="测试文档",
            source_path="documents/test.md",
            quote="根据员工手册第3条",
        )
        assert c.doc_id == "0f4a9b21"
        assert c.title == "测试文档"
        assert c.source_path == "documents/test.md"
        assert c.quote == "根据员工手册第3条"

    def test_rejects_empty_doc_id(self) -> None:
        with pytest.raises(ValidationError):
            Citation(
                doc_id="",
                title="测试",
                source_path="documents/test.md",
                quote="引用",
            )

    def test_rejects_empty_title(self) -> None:
        with pytest.raises(ValidationError):
            Citation(
                doc_id="0f4a9b21",
                title="",
                source_path="documents/test.md",
                quote="引用",
            )

    def test_rejects_empty_source_path(self) -> None:
        with pytest.raises(ValidationError):
            Citation(
                doc_id="0f4a9b21",
                title="测试",
                source_path="",
                quote="引用",
            )

    def test_rejects_empty_quote(self) -> None:
        with pytest.raises(ValidationError):
            Citation(
                doc_id="0f4a9b21",
                title="测试",
                source_path="documents/test.md",
                quote="",
            )


# ---------------------------------------------------------------------------
# RuntimeResult tests
# ---------------------------------------------------------------------------


class TestRuntimeResultGroundedAnswer:
    """Valid and invalid grounded_answer results."""

    def test_valid_grounded_answer(self) -> None:
        ctx = _make_context(content="全文内容很长", doc_id="0f4a9b21")
        result = RuntimeResult(
            response_type="grounded_answer",
            answer="根据文档，全文内容很长。",
            citations=[
                Citation(
                    doc_id="0f4a9b21",
                    title="测试文档",
                    source_path="documents/test.md",
                    quote="全文内容很长",
                )
            ],
            selected_context=[ctx],
            total_tokens=100,
            latency_ms=500,
        )
        assert result.response_type == "grounded_answer"
        assert len(result.citations) == 1

    def test_rejects_empty_answer_for_grounded(self) -> None:
        ctx = _make_context()
        with pytest.raises(ValidationError, match="answer must not be empty"):
            RuntimeResult(
                response_type="grounded_answer",
                answer="",
                citations=[
                    Citation(
                        doc_id="0f4a9b21",
                        title="测试",
                        source_path="documents/test.md",
                        quote="测试内容",
                    )
                ],
                selected_context=[ctx],
                total_tokens=0,
                latency_ms=0,
            )

    def test_rejects_empty_citations_for_grounded(self) -> None:
        ctx = _make_context()
        with pytest.raises(ValidationError, match="citations must not be empty"):
            RuntimeResult(
                response_type="grounded_answer",
                answer="一个回答",
                citations=[],
                selected_context=[ctx],
                total_tokens=0,
                latency_ms=0,
            )

    def test_rejects_empty_selected_context_for_grounded(self) -> None:
        with pytest.raises(ValidationError, match="selected_context must not be empty"):
            RuntimeResult(
                response_type="grounded_answer",
                answer="回答",
                citations=[
                    Citation(
                        doc_id="0f4a9b21",
                        title="测试",
                        source_path="documents/test.md",
                        quote="回答",
                    )
                ],
                selected_context=[],
                total_tokens=0,
                latency_ms=0,
            )

    def test_accepts_citation_quote_not_verbatim_in_answer(self) -> None:
        """grounded_answer: citations reflect used contexts; answer is LLM-generated so
        quotes need not appear verbatim in the answer text."""
        ctx = _make_context(content="证据A内容")
        result = RuntimeResult(
            response_type="grounded_answer",
            answer="完全不相关的内容",
            citations=[
                Citation(
                    doc_id="0f4a9b21",
                    title="测试",
                    source_path="documents/test.md",
                    quote="证据A内容",
                )
            ],
            selected_context=[ctx],
            total_tokens=0,
            latency_ms=0,
        )
        assert result.response_type == "grounded_answer"

    def test_accepts_quote_substring_in_answer(self) -> None:
        ctx = _make_context(content="核心证据")
        result = RuntimeResult(
            response_type="grounded_answer",
            answer="根据核心证据，我们可以得出结论。",
            citations=[
                Citation(
                    doc_id="0f4a9b21",
                    title="测试",
                    source_path="documents/test.md",
                    quote="核心证据",
                )
            ],
            selected_context=[ctx],
            total_tokens=0,
            latency_ms=0,
        )
        assert result.response_type == "grounded_answer"


class TestRuntimeResultPartialEvidence:
    """Valid and invalid partial_evidence results."""

    def test_valid_partial_evidence(self) -> None:
        ctx0 = _make_context(content="部分证据1", doc_id="aaaaaaaa")
        ctx1 = _make_context(content="部分证据2", doc_id="bbbbbbbb")
        answer = PARTIAL_PREFIX + "部分证据1\n\n部分证据2"
        result = RuntimeResult(
            response_type="partial_evidence",
            answer=answer,
            citations=[
                Citation(
                    doc_id="aaaaaaaa",
                    title="测试文档",
                    source_path="documents/test.md",
                    quote="部分证据1",
                ),
                Citation(
                    doc_id="bbbbbbbb",
                    title="测试文档",
                    source_path="documents/test.md",
                    quote="部分证据2",
                ),
            ],
            selected_context=[ctx0, ctx1],
            total_tokens=0,
            latency_ms=0,
        )
        assert result.response_type == "partial_evidence"

    def test_rejects_citation_quote_not_in_answer_for_partial(self) -> None:
        """Citation referencing a context beyond the display prefix is rejected."""
        ctx0 = _make_context(content="显示内容0", doc_id="aaaaaaaa")
        ctx1 = _make_context(content="超出范围1", doc_id="bbbbbbbb")
        # partial_answer only contains ctx0 content
        partial_answer = PARTIAL_PREFIX + "显示内容0"
        with pytest.raises(ValidationError, match="citation quote must appear"):
            RuntimeResult(
                response_type="partial_evidence",
                answer=partial_answer,
                citations=[
                    Citation(
                        doc_id="bbbbbbbb",
                        title="测试文档",
                        source_path="documents/test.md",
                        quote="超出范围1",
                    )
                ],
                selected_context=[ctx0, ctx1],
                total_tokens=0,
                latency_ms=0,
            )

    def test_rejects_empty_answer_for_partial(self) -> None:
        ctx = _make_context()
        with pytest.raises(ValidationError, match="answer must not be empty"):
            RuntimeResult(
                response_type="partial_evidence",
                answer="",
                citations=[
                    Citation(
                        doc_id="0f4a9b21",
                        title="测试",
                        source_path="documents/test.md",
                        quote="测试内容",
                    )
                ],
                selected_context=[ctx],
                total_tokens=0,
                latency_ms=0,
            )


class TestRuntimeResultNoEvidence:
    """Valid and invalid no_evidence results."""

    def test_valid_no_evidence(self) -> None:
        result = RuntimeResult(
            response_type="no_evidence",
            answer="",
            citations=[],
            selected_context=[],
            total_tokens=0,
            latency_ms=0,
        )
        assert result.response_type == "no_evidence"

    def test_rejects_non_empty_answer_for_no_evidence(self) -> None:
        with pytest.raises(ValidationError, match="answer must be empty"):
            RuntimeResult(
                response_type="no_evidence",
                answer="不应该有答案",
                citations=[],
                selected_context=[],
                total_tokens=0,
                latency_ms=0,
            )

    def test_rejects_non_empty_citations_for_no_evidence(self) -> None:
        with pytest.raises(ValidationError, match="citations must be empty"):
            RuntimeResult(
                response_type="no_evidence",
                answer="",
                citations=[
                    Citation(
                        doc_id="0f4a9b21",
                        title="测试",
                        source_path="documents/test.md",
                        quote="内容",
                    )
                ],
                selected_context=[],
                total_tokens=0,
                latency_ms=0,
            )

    def test_rejects_non_empty_selected_context_for_no_evidence(self) -> None:
        ctx = _make_context()
        with pytest.raises(ValidationError, match="selected_context must be empty"):
            RuntimeResult(
                response_type="no_evidence",
                answer="",
                citations=[],
                selected_context=[ctx],
                total_tokens=0,
                latency_ms=0,
            )
