from pathlib import Path
from xml.sax.saxutils import escape, quoteattr


PROMPTS_DIR = Path(__file__).parent.parent.parent.parent / "configs" / "prompts"

_EXIT_PROMPT = """
<exit_prompt>

## ⚠️ 检索轮数已达上限

检索轮数已达上限，retrieval rounds are exhausted。

从现在起：
- 不得再调用 search_knowledge_base。
- 不得新增 answer slots。
- 不得调用 write_slot_answers 扩展新证据；只能使用已经写入的 slot memory。
- 不得从 raw search results 生成 final answer。
- 如果还没有读取 final slot memory，只允许调用 read_slot_memory(mode="final")。
- 如果已经读取 final slot memory，必须直接从 final slot memory 生成最终回答。
- 必须回答用户原始问题，而不是按 slot 清单复述。
- 保持短、准、少发挥；只允许做回答原问题所必需的确定性一步推理。
- 未完成的 required slots 必须写入 <unanswerable>，原因说明为证据不足。

</exit_prompt>"""

_FINAL_SYNTHESIS_PROMPT = """You generate the final answer without tools or retrieval.

The input contains only the original user question and completed final slot memory. Use only facts in the slot memory, cover every explicit user request, and never expose slots, retrieval, evidence, drafts, or internal workflow.

Output only valid XML. The root tag must be final_answer and it may contain one answerable tag and one unanswerable tag. Put unsupported parts in unanswerable. Do not add text outside XML, Markdown, or any other explanation."""


def load_static_prompt() -> str:
    """Load the static system prompt from the markdown template file."""
    prompt_path = PROMPTS_DIR / "agentic_system.md"
    if not prompt_path.exists():
        raise FileNotFoundError(f"System prompt not found: {prompt_path}")
    return prompt_path.read_text(encoding="utf-8")


def get_exit_prompt() -> str:
    """Return the prompt appended when max_rounds is reached."""
    return _EXIT_PROMPT


def get_final_synthesis_prompt() -> str:
    """Return the static system prompt for the clean final synthesis call."""
    return _FINAL_SYNTHESIS_PROMPT


def format_final_synthesis_input(question: str, answer_slots: dict[str, dict]) -> str:
    """Build the only dynamic input passed to the clean final synthesis call."""
    return "\n".join(
        [
            "<user_question>",
            escape(question),
            "</user_question>",
            format_slot_memory_xml(answer_slots, mode="final"),
        ]
    )


def format_draft_memory(
    sub_queries: list[str], mastered_info: list[str]
) -> str:
    """Format draft memory as <draft_memory> wrapping a markdown table."""
    if not sub_queries:
        return ""

    lines = ["<draft_memory>", ""]
    lines.append("| # | 子问题 | 掌握情况 |")
    lines.append("|---|--------|---------|")
    for i, (sq, mi) in enumerate(zip(sub_queries, mastered_info)):
        lines.append(f"| {i} | {sq} | {mi} |")
    lines.append("")
    lines.append("</draft_memory>")
    return "\n".join(lines)


def format_slot_memory_xml(answer_slots: dict[str, dict], mode: str) -> str:
    """Format answer slot memory for agent review."""
    if mode not in {"status", "full", "final"}:
        raise ValueError(f"Unsupported slot memory mode: {mode}")

    parts = [f"<slot_memory mode={quoteattr(mode)}>"]
    slots = sorted((answer_slots or {}).items())
    if mode == "final":
        slots = [
            (slot_id, slot)
            for slot_id, slot in slots
            if bool(slot.get("required", True))
        ]

    for slot_id, slot in slots:
        required = "true" if bool(slot.get("required", True)) else "false"
        status = str(slot.get("status", "pending"))
        sources_count = len(slot.get("sources", []) or [])
        if mode == "status":
            parts.append(
                f"  <slot id={quoteattr(slot_id)} required={quoteattr(required)} "
                f"status={quoteattr(status)} sources={quoteattr(str(sources_count))} />"
            )
            continue

        parts.append(
            f"  <slot id={quoteattr(slot_id)} required={quoteattr(required)} "
            f"status={quoteattr(status)} sources={quoteattr(str(sources_count))}>"
        )
        parts.append(f"    <question>{escape(str(slot.get('slot_question', '')))}</question>")
        parts.append(f"    <answer>{escape(str(slot.get('answer', '')))}</answer>")
        parts.append("  </slot>")

    parts.append("</slot_memory>")
    return "\n".join(parts)


def format_memories_xml(memories: list[dict]) -> str:
    """Format knowledge memories as XML for injection into the system prompt."""
    if not memories:
        return ""

    parts = ["<knowledge_memories>"]
    for m in memories:
        parts.append(f'  <memory similarity="{m["similarity"]:.2f}">')
        parts.append(f'    <question>{m["question"]}</question>')
        parts.append(f'    <answerable>{m["answerable"]}</answerable>')
        parts.append(f'    <unanswerable>{m["unanswerable"]}</unanswerable>')
        sources_text = " | ".join(m.get("sources", []))
        parts.append(f'    <sources>{sources_text}</sources>')
        parts.append("  </memory>")
    parts.append("</knowledge_memories>")
    return "\n".join(parts)
