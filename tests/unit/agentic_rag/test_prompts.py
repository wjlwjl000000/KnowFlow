import pytest

from knowflow.agentic_rag.prompts import (
    format_draft_memory,
    format_memories_xml,
    format_slot_memory_xml,
    get_exit_prompt,
    load_static_prompt,
)


class TestLoadStaticPrompt:
    def test_loads_and_returns_non_empty_string(self) -> None:
        prompt = load_static_prompt()
        assert isinstance(prompt, str)
        assert len(prompt) > 100
        assert "# Role" in prompt
        assert "Evidence Boundary" in prompt

    def test_contains_workflow_steps(self) -> None:
        prompt = load_static_prompt()
        assert "search_knowledge_base" in prompt
        assert "write_answer" in prompt
        assert "FinalAnswer" in prompt


class TestExitPrompt:
    def test_contains_key_instructions(self) -> None:
        exit_prompt = get_exit_prompt()
        assert "<exit_prompt>" in exit_prompt
        assert "</exit_prompt>" in exit_prompt
        assert "检索轮数已达上限" in exit_prompt
        assert "FinalAnswer" in exit_prompt
        assert "不得再调用任何 tool" in exit_prompt


class TestFormatDraftMemory:
    def test_empty_returns_empty_string(self) -> None:
        result = format_draft_memory([], [])
        assert result == ""

    def test_formats_table_with_rows(self) -> None:
        result = format_draft_memory(
            sub_queries=["差旅报销上限？", "审批人是谁？"],
            mastered_info=["住宿500元/晚", "[待查证]"],
        )
        assert "<draft_memory>" in result
        assert "</draft_memory>" in result
        assert "| # | 子问题 | 掌握情况 |" in result
        assert "| 0 | 差旅报销上限？ | 住宿500元/晚 |" in result
        assert "| 1 | 审批人是谁？ | [待查证] |" in result

    def test_shows_unanswerable_entry(self) -> None:
        result = format_draft_memory(
            sub_queries=["审批人"],
            mastered_info=["无法回答此问题：知识库中未找到相关信息"],
        )
        assert "无法回答此问题" in result
        assert "<draft_memory>" in result


class TestFormatMemoriesXML:
    def test_empty_returns_empty_string(self) -> None:
        result = format_memories_xml([])
        assert result == ""

    def test_formats_single_memory(self) -> None:
        memories = [
            {
                "similarity": 0.94,
                "question": "差旅报销上限是多少？",
                "answerable": "住宿标准500元/晚",
                "unanswerable": "None",
                "sources": ["[差旅制度 v1] 第3.2条"],
            }
        ]
        result = format_memories_xml(memories)
        assert "<knowledge_memories>" in result
        assert 'similarity="0.94"' in result
        assert "<question>差旅报销上限是多少？</question>" in result
        assert "<answerable>住宿标准500元/晚</answerable>" in result
        assert "<sources>[差旅制度 v1] 第3.2条</sources>" in result

    def test_formats_multiple_memories(self) -> None:
        memories = [
            {
                "similarity": 0.92,
                "question": "q1",
                "answerable": "a1",
                "unanswerable": None,
                "sources": ["src1"],
            },
            {
                "similarity": 0.88,
                "question": "q2",
                "answerable": "a2",
                "unanswerable": None,
                "sources": ["src2"],
            },
        ]
        result = format_memories_xml(memories)
        assert result.count("<memory ") == 2
        assert 'similarity="0.92"' in result
        assert 'similarity="0.88"' in result


class TestFormatSlotMemoryXML:
    def test_status_mode_formats_compact_slots(self) -> None:
        result = format_slot_memory_xml(
            {
                "slot_one": {
                    "slot_id": "slot_one",
                    "slot_question": "Question?",
                    "required": True,
                    "status": "answered",
                    "answer": "Answer",
                    "markers": ["c0"],
                    "sources": [{"chunk_id": "doc_1"}],
                }
            },
            mode="status",
        )

        assert result == (
            '<slot_memory mode="status">\n'
            '  <slot id="slot_one" required="true" status="answered" sources="1" />\n'
            "</slot_memory>"
        )

    def test_full_mode_escapes_xml_values(self) -> None:
        result = format_slot_memory_xml(
            {
                "policy_slot": {
                    "slot_id": "policy_slot",
                    "slot_question": "Use <policy> & approval?",
                    "required": True,
                    "status": "answered",
                    "answer": "Need manager <approval> & receipt.",
                    "markers": ["c0", "c1"],
                    "sources": [],
                }
            },
            mode="full",
        )

        assert 'mode="full"' in result
        assert "<question>Use &lt;policy&gt; &amp; approval?</question>" in result
        assert "<answer>Need manager &lt;approval&gt; &amp; receipt.</answer>" in result
        assert "<marker>c0</marker>" in result
        assert "<marker>c1</marker>" in result

    def test_final_mode_excludes_non_required_slots(self) -> None:
        result = format_slot_memory_xml(
            {
                "required_slot": {
                    "slot_id": "required_slot",
                    "slot_question": "Required?",
                    "required": True,
                    "status": "answered",
                    "answer": "Required answer",
                    "markers": ["c0"],
                    "sources": [],
                },
                "optional_slot": {
                    "slot_id": "optional_slot",
                    "slot_question": "Optional?",
                    "required": False,
                    "status": "answered",
                    "answer": "Optional answer",
                    "markers": ["c1"],
                    "sources": [],
                },
            },
            mode="final",
        )

        assert 'id="required_slot"' in result
        assert "Required answer" in result
        assert 'id="optional_slot"' not in result
        assert "Optional answer" not in result
