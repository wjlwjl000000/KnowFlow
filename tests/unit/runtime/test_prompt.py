"""Unit tests for runtime prompt construction."""

from __future__ import annotations

from datetime import date

from knowflow.contracts.retrieval import CandidateNode, NodeMetadata
from knowflow.runtime.prompt import (
    build_contexts_xml,
    build_messages,
    build_question_xml,
)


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
# build_question_xml
# ---------------------------------------------------------------------------


class TestBuildQuestionXml:
    def test_wraps_question_in_xml_tags(self) -> None:
        xml = build_question_xml("如何请假?")
        assert "<question>" in xml
        assert "如何请假?" in xml
        assert "</question>" in xml

    def test_output_structure(self) -> None:
        xml = build_question_xml("测试问题")
        expected = "<question>\n测试问题\n</question>"
        assert xml == expected


# ---------------------------------------------------------------------------
# build_contexts_xml
# ---------------------------------------------------------------------------


class TestBuildContextsXml:
    def test_wraps_contexts_in_tags(self) -> None:
        ctx = _make_context(content="请假需要OA系统提交")
        xml = build_contexts_xml([ctx])
        assert "<contexts>" in xml
        assert "</contexts>" in xml
        assert "<context " in xml
        assert "</context>" in xml

    def test_includes_context_index(self) -> None:
        ctx = _make_context(content="内容A")
        xml = build_contexts_xml([ctx])
        assert 'index="0"' in xml

    def test_includes_doc_id_and_title(self) -> None:
        ctx = _make_context(content="内容A", doc_id="0f4a9b21", title="员工手册")
        xml = build_contexts_xml([ctx])
        assert 'doc_id="0f4a9b21"' in xml
        assert 'title="员工手册"' in xml

    def test_embeds_content_inside_tag(self) -> None:
        ctx = _make_context(content="核心证据内容")
        xml = build_contexts_xml([ctx])
        assert "核心证据内容" in xml

    def test_multiple_contexts_increment_index(self) -> None:
        ctx0 = _make_context(content="A", doc_id="aaaaaaaa")
        ctx1 = _make_context(content="B", doc_id="bbbbbbbb")
        xml = build_contexts_xml([ctx0, ctx1])
        assert 'index="0"' in xml
        assert 'index="1"' in xml

    def test_empty_contexts_produces_empty_tags(self) -> None:
        xml = build_contexts_xml([])
        assert xml == "<contexts>\n</contexts>"

    def test_includes_section_attribute_from_header_path(self) -> None:
        meta = _make_metadata(doc_id="0f4a9b21", title="员工手册")
        # Simulate breadcrumb that was stored in metadata by post-processing
        ctx = CandidateNode(
            content="入职流程内容...",
            metadata=NodeMetadata(
                doc_id="0f4a9b21",
                title="员工手册",
                source_path="documents/handbook.md",
                status="active",
                doc_type="policy",
                version="v1.0",
                updated_at=date.today(),
                header_path="员工手册 > 1. 入职与试用 > 试用期规定",
            ),
            score=0.9,
        )
        xml = build_contexts_xml([ctx])
        assert 'section="员工手册 > 1. 入职与试用 > 试用期规定"' in xml

    def test_section_attribute_empty_when_no_header_path(self) -> None:
        ctx = _make_context(content="内容", doc_id="aaaaaaaa", title="文档")
        xml = build_contexts_xml([ctx])
        assert 'section=""' in xml


# ---------------------------------------------------------------------------
# build_messages
# ---------------------------------------------------------------------------


class TestBuildMessages:
    BASE_PROMPT = "你是知识库问答系统。"

    def test_returns_system_and_human_prompts(self) -> None:
        ctx = _make_context(content="证据")
        system, human = build_messages(self.BASE_PROMPT, "问题", [ctx], None)
        assert isinstance(system, str)
        assert isinstance(human, str)
        assert system == self.BASE_PROMPT
        assert "<question>" in human
        assert "<contexts>" in human

    def test_no_error_feedback_keeps_system_unchanged(self) -> None:
        ctx = _make_context()
        system, _ = build_messages(self.BASE_PROMPT, "问题", [ctx], None)
        assert system == self.BASE_PROMPT
        assert "error_feedback" not in system

    def test_error_feedback_appended_to_system_prompt(self) -> None:
        ctx = _make_context()
        system, _ = build_messages(
            self.BASE_PROMPT, "问题", [ctx], error_feedback="验证失败：索引无效"
        )
        assert system.startswith(self.BASE_PROMPT)
        assert "<error_feedback>" in system
        assert "验证失败：索引无效" in system
        assert "</error_feedback>" in system

    def test_error_feedback_not_in_human_prompt(self) -> None:
        ctx = _make_context()
        _, human = build_messages(
            self.BASE_PROMPT, "问题", [ctx], error_feedback="验证失败"
        )
        assert "error_feedback" not in human
        assert "验证失败" not in human

    def test_error_feedback_section_header(self) -> None:
        ctx = _make_context()
        system, _ = build_messages(
            self.BASE_PROMPT, "问题", [ctx], error_feedback="格式错误"
        )
        assert "# Retry Feedback" in system
