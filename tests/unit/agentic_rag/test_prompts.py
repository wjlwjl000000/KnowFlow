from pathlib import Path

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

    def test_contains_slot_workflow_sections_and_rules(self) -> None:
        prompt = load_static_prompt()
        for heading in [
            "# Role",
            "# Hard Boundaries",
            "# Workflow State Machine",
            "# Question Understanding Rules",
            "# Slot Planning Rules",
            "# Search Rules",
            "# Write Slot Memory Rules",
            "# Read Memory And Final Rules",
            "# XML Tags",
            "# Few-shot Examples",
            "# Final Answer Format",
        ]:
            assert heading in prompt

        assert "检索入口只有 slot" in prompt
        assert "search_knowledge_base 只接收已存在的 slot_ids" in prompt
        assert "不存在独立原问题检索路径" in prompt
        assert "final 前必须调用 read_slot_memory(mode=\"final\")" in prompt
        assert "final answer 只能从 final slot memory 合成" in prompt
        assert "简单事实 slot 写 180-300 字" in prompt
        assert 'question="上海出差住宿标准是多少？"' in prompt
        assert "<final_answer>" in prompt
        assert "Tool Contract" not in prompt
        assert "Do not answer final from raw `<search_results>`" in prompt
        assert "upsert_answer_slots" in prompt
        assert "write_slot_answers" in prompt
        assert "read_slot_memory(status)" in prompt
        assert "read_slot_memory(final)" in prompt
        assert "收到 `<exit_prompt>` 后" in prompt
        assert "不得再 search" in prompt
        assert "未完成 required slots 进入 `<unanswerable>`" in prompt
        assert "不要求填写 marker" in prompt
        assert "`unanswerable` 要说明证据缺口" in prompt
        assert "流程、例外或约束 slot 写 180-450 字" in prompt
        assert "保留数字、时间、地点、角色等级、适用范围、审批人、例外条件、金额上限、限制条款" in prompt
        assert "制度动作、责任主体、权限边界、适用条件和强制程度必须按证据原文保真" in prompt
        assert "不得为了语义通顺把一种制度动作改写成另一种制度动作" in prompt
        assert "不得语义升级、降级、扩展、泛化或补入证据中没有出现的责任主体、审批链、限制条件和执行动作" in prompt
        assert "保持 Slot Planning Rules 通用" in prompt
        assert "slot_question 直接作为检索输入" in prompt
        assert "必须像知识库标题或FAQ问题" in prompt
        assert "高价值检索锚点" in prompt
        assert "删除不改变答案的叙事背景" in prompt
        assert "不复述 user_question 的整段场景" in prompt
        assert "不要扩展到突然离职、交接、权限回收、IT 账号处理" in prompt
        assert "answer 只能使用中文逗号，和中文句号。作为标点" in prompt
        assert "禁止引号，反斜杠，冒号，分号，括号，方括号，尖括号，项目符号，Markdown，XML，JSON 片段" in prompt
        assert "数字和英文字母可以保留，但符号用中文表达" in prompt
        assert "source_pool 由 search 自动全量沉淀" in prompt
        assert "agent 不需要挑选或穷尽引用 marker" in prompt
        assert "answer 合并成一句或两句事实，不逐 chunk 罗列" in prompt
        assert "必须创建一个 required coordination slot" in prompt
        assert "coordination_` 前缀" in prompt
        assert "coordination slot 不是原问题检索" in prompt
        assert "简单单跳事实问题不要创建 coordination slot" in prompt
        assert "coordination slot 写 180-450 字" in prompt
        assert "governance slot 写 180-450 字" in prompt
        assert "只保留上位集合体的使用规范、操作边界、确认审批、安全复核和审计记录" in prompt
        assert "上层集合体作为回答主体或执行主体" in prompt
        assert "必须创建一个 required governance slot" in prompt
        assert "governance_` 前缀" in prompt
        assert "上层集合体 + 动作类别 + 边界维度" in prompt
        assert "不得塞入过细的人物、时间、地点、表单字段或单次场景" in prompt
        assert "最多保留 3-5 个边界维度" in prompt
        assert "不要仅因为问题涉及普通流程、标准、报销、请假或权限领域就创建 governance slot" in prompt
        assert "AI助手使用规范对申请类事项的直接提交、草稿生成、用户确认和审批绕过有什么限制" in prompt
        assert "请假申请需要填写哪些必要信息" in prompt
        assert "每个 fact slot 只能询问一个事实义务" in prompt
        assert "不要把流程步骤、必填信息、审批关系、AI助手边界或例外条件合并到同一个 fact slot" in prompt
        assert "coordination slot 只询问统筹规则" in prompt
        assert "不得承载具体制度事实" in prompt
        assert "candidate_slots 只是召回来源提示" in prompt
        assert "marker 只是可选调试线索" in prompt
        assert "answer 必须被已召回 chunk 的原文直接支持" in prompt
        assert "upsert_answer_slots 前必须先完成问题理解补全" in prompt
        assert "展开指代：这些任务、它、不同任务、分别、当前事项" in prompt
        assert "列出显式任务实体" in prompt
        assert "先识别回答焦点主体" in prompt
        assert "判断用户问的是任务本身的制度要求，还是某个主体处理这些任务时的要求" in prompt
        assert "每个显式任务必须被回答焦点锚定后的 required slot 覆盖" in prompt
        assert "不要把主体处理要求改写成任务执行者自行执行该任务的制度问题" in prompt
        assert "完整理解只用于规划 slot，不作为原问题检索" in prompt
        assert "slot_question 必须保留动作、对象、身份和场景" in prompt

    def test_final_rules_require_synthesizing_original_question(self) -> None:
        prompt = load_static_prompt()

        assert "final answer 必须回到 `<user_question>`" in prompt
        assert "slot memory 是内部证据账本，不是最终回答大纲" in prompt
        assert "不得暴露 slot_id、slot_question" in prompt
        assert "不得按子问题逐条机械复述" in prompt
        assert "多个 slot 的事实如果共同回答同一个用户问题，应合并成连续解释" in prompt
        assert "如果 final slot memory 中存在 coordination slot" in prompt
        assert "coordination slot 不应作为单独小标题机械输出" in prompt
        assert "你去上海拜访客户时，住宿标准是 500 元/晚" in prompt

    def test_few_shot_covers_focused_failure_modes(self) -> None:
        prompt = load_static_prompt()

        assert "示例三：AI助手处理多任务请求" in prompt
        assert "回答焦点是 AI助手处理这些不同任务时应分别遵循什么要求" in prompt
        assert "不要规划：" in prompt
        assert "用户问的是 AI助手处理这些任务的要求，不是员工自行执行现场故障处理的完整制度流程" in prompt

        assert "示例四：" not in prompt
        assert "示例五：" not in prompt
        assert "示例六：" not in prompt
        assert "marker 引用 micro-example" not in prompt
        assert "candidate_slots 不限制 marker 只能写入哪个 slot" not in prompt
        assert "只要 `c1` 原文直接支持请假草稿字段" not in prompt
        assert "`ai_onsite_device_fault_handling`" in prompt
        assert "`ai_temporary_customer_data_access_handling`" in prompt
        assert "`ai_leave_and_expense_draft_handling`" in prompt
        assert "`ai_audit_recording`" in prompt
        assert "`coordination_field_engineer_multitask`" in prompt
        assert "不要把 AI助手处理要求拆成现场工程师自行处理设备故障的制度问题" in prompt

    def test_final_rules_require_evaluation_friendly_answer_style(self) -> None:
        prompt = load_static_prompt()

        assert "最终回答以短、准、少发挥为默认风格" in prompt
        assert "只允许做回答原问题所必需的确定性一步推理" in prompt
        assert "不要主动计算、扩展或给建议" in prompt
        assert "用户未明确询问总额或费用预算时，不要主动计算合计金额" in prompt
        assert "不要写证据中未明确出现的泛化建议、材料清单、风险提醒或相邻流程" in prompt


class TestExitPrompt:
    def test_contains_key_instructions(self) -> None:
        exit_prompt = get_exit_prompt()
        assert "<exit_prompt>" in exit_prompt
        assert "</exit_prompt>" in exit_prompt
        assert "检索轮数已达上限" in exit_prompt
        assert "不得再调用 search_knowledge_base" in exit_prompt
        assert "read_slot_memory" in exit_prompt
        assert "final slot memory" in exit_prompt
        assert "不得新增 answer slots" in exit_prompt
        assert "不得调用 write_slot_answers 扩展新证据" in exit_prompt
        assert "不得从 raw search results 生成 final answer" in exit_prompt
        assert "只允许调用 read_slot_memory(mode=\"final\")" in exit_prompt
        assert "未完成的 required slots 必须写入 <unanswerable>" in exit_prompt
        assert "必须回答用户原始问题，而不是按 slot 清单复述" in exit_prompt
        assert "保持短、准、少发挥" in exit_prompt


class TestBM25RewritePrompt:
    def test_contains_few_shot_examples(self) -> None:
        prompt_path = (
            Path(__file__).parents[3] / "configs" / "prompts" / "rewrite_bm25.md"
        )
        prompt = prompt_path.read_text(encoding="utf-8")

        assert "输入：我是 L3 级客户成功经理" in prompt
        assert "输出：L3 客户成功经理 上海 出差 住宿标准" in prompt
        assert "输入：住宿超标时如果是客户指定地点怎么办？" in prompt
        assert "输出：住宿超标 客户指定地点 报销 审批" in prompt
        assert "输入：未请假且连续 4 小时无法联系" in prompt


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
        assert "<markers>" not in result
        assert "<marker>c0</marker>" not in result
        assert "<marker>c1</marker>" not in result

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
