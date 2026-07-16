from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.messages.tool import invalid_tool_call

from knowflow.agentic_rag.middleware import (
    build_system_prompt,
    guard_final_xml,
    guard_invalid_tool_calls,
)
from knowflow.agentic_rag.models import AgenticRAGContext


def _make_state(
    sub_queries: list | None = None,
    mastered_info: list | None = None,
    remaining_searches: int = 3,
) -> dict:
    return {
        "sub_queries": sub_queries or [],
        "mastered_info": mastered_info or [],
        "remaining_searches": remaining_searches,
    }


def _make_context(
    question: str = "测试问题",
    knowledge_memories: list | None = None,
) -> AgenticRAGContext:
    return AgenticRAGContext(
        question=question,
        knowledge_memories=knowledge_memories,
    )


class TestBuildSystemPrompt:
    def test_injects_knowledge_memory_when_query_hits(self) -> None:
        state = _make_state()
        ctx = _make_context(knowledge_memories=[
            {
                "similarity": 0.94,
                "question": "历史问题",
                "answerable": "历史答案",
                "unanswerable": None,
                "sources": ["[doc] source"],
            }
        ])
        result = build_system_prompt("BASE_PROMPT", state, ctx)
        assert "<knowledge_memories>" in result
        assert "历史问题" in result
        assert "历史答案" in result

    def test_no_knowledge_memory_xml_when_none_provided(self) -> None:
        state = _make_state()
        result = build_system_prompt("BASE_PROMPT", state, _make_context())
        assert "<knowledge_memories>" not in result

    def test_bare_case_no_state_no_exit_no_km(self) -> None:
        state = _make_state(
            sub_queries=[], mastered_info=[],
            remaining_searches=1,
        )
        result = build_system_prompt("BASE_PROMPT", state, _make_context())
        assert "BASE_PROMPT" in result
        assert "<knowledge_memories>" not in result


class TestGuardInvalidToolCalls:
    def test_retries_known_tool_invalid_json_with_short_feedback(self) -> None:
        long_bad_args = '{"answers":["' + ("无效内容" * 80) + '"]'
        state = {
            "messages": [
                AIMessage(
                    content="",
                    invalid_tool_calls=[
                        invalid_tool_call(
                            name="write_slot_answers",
                            id="call_bad_json",
                            args=long_bad_args,
                            error="Expecting comma delimiter: line 1 column 42 (char 41)",
                        )
                    ],
                )
            ]
        }

        result = guard_invalid_tool_calls.after_model(state, runtime=None)

        assert result is not None
        assert result["jump_to"] == "model"
        [message] = result["messages"]
        assert isinstance(message, ToolMessage)
        assert message.tool_call_id == "call_bad_json"
        assert message.name == "write_slot_answers"
        assert message.status == "error"
        assert "工具参数 JSON 解析失败" in message.content
        assert "tool=write_slot_answers" in message.content
        assert "Expecting comma delimiter" in message.content
        assert "请重新调用同一个工具" in message.content
        assert "不要输出最终回答" in message.content
        assert "无效内容" * 20 not in message.content
        assert len(message.content) < 220

    def test_ignores_unknown_invalid_tool_call(self) -> None:
        state = {
            "messages": [
                AIMessage(
                    content="",
                    invalid_tool_calls=[
                        invalid_tool_call(
                            name="unknown_tool",
                            id="call_unknown",
                            args="{",
                            error="JSON error",
                        )
                    ],
                )
            ]
        }

        assert guard_invalid_tool_calls.after_model(state, runtime=None) is None


class TestGuardFinalXml:
    def test_retries_malformed_final_xml_once_with_human_feedback(self) -> None:
        state = {
            "messages": [AIMessage(content="plain final answer")],
            "final_xml_retry_count": 0,
        }

        result = guard_final_xml.after_agent(state, runtime=None)

        assert result is not None
        assert result["jump_to"] == "model"
        assert result["final_xml_retry_count"] == 1
        [message] = result["messages"]
        assert isinstance(message, HumanMessage)
        assert "final XML" in message.content
        assert "<final_answer>" in message.content

    def test_accepts_strict_final_answer_xml(self) -> None:
        state = {
            "messages": [
                AIMessage(
                    content=(
                        "<final_answer><answerable>answer</answerable>"
                        "</final_answer>"
                    )
                )
            ],
            "final_xml_retry_count": 0,
        }

        assert guard_final_xml.after_agent(state, runtime=None) is None

    def test_does_not_loop_after_xml_retry_is_exhausted(self) -> None:
        state = {
            "messages": [AIMessage(content="invalid xml")],
            "final_xml_retry_count": 1,
        }

        assert guard_final_xml.after_agent(state, runtime=None) is None
