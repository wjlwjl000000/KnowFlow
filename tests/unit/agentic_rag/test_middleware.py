from knowflow.agentic_rag.middleware import build_system_prompt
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
