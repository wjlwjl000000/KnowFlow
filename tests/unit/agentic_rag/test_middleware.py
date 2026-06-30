from knowflow.agentic_rag.middleware import build_system_prompt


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
) -> dict:
    ctx: dict = {"question": question}
    if knowledge_memories is not None:
        ctx["knowledge_memories"] = knowledge_memories
    return ctx


class TestBuildSystemPrompt:
    def test_appends_draft_memory_when_state_has_sub_queries(self) -> None:
        state = _make_state(
            sub_queries=["差旅报销上限？"],
            mastered_info=["住宿500元/晚"],
        )
        result = build_system_prompt("BASE_PROMPT", state, _make_context())
        assert "BASE_PROMPT" in result
        assert "## 草稿记忆" in result
        assert "差旅报销上限？" in result
        assert "住宿500元/晚" in result

    def test_no_draft_memory_when_empty_state(self) -> None:
        state = _make_state(sub_queries=[], mastered_info=[])
        result = build_system_prompt("BASE_PROMPT", state, _make_context())
        assert "BASE_PROMPT" in result
        assert "## 草稿记忆" not in result

    def test_exit_prompt_when_remaining_searches_zero(self) -> None:
        state = _make_state(remaining_searches=0)
        result = build_system_prompt("BASE_PROMPT", state, _make_context())
        assert "检索轮数已达上限" in result
        assert "不得再调用任何 tool" in result

    def test_exit_prompt_when_remaining_searches_negative(self) -> None:
        state = _make_state(remaining_searches=-1)
        result = build_system_prompt("BASE_PROMPT", state, _make_context())
        assert "检索轮数已达上限" in result

    def test_no_exit_prompt_when_remaining_searches_positive(self) -> None:
        state = _make_state(remaining_searches=2)
        result = build_system_prompt("BASE_PROMPT", state, _make_context())
        assert "检索轮数已达上限" not in result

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
        assert "## 草稿记忆" not in result
        assert "<knowledge_memories>" not in result
        assert "检索轮数已达上限" not in result
