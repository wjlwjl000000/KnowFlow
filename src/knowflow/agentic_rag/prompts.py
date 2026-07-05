from pathlib import Path


PROMPTS_DIR = Path(__file__).parent.parent.parent.parent / "configs" / "prompts"

_EXIT_PROMPT = """
<exit_prompt>

## ⚠️ 检索轮数已达上限

你已用完配置允许的最大检索轮数。请**立即**基于当前草稿记忆中的掌握信息，
生成 FinalAnswer 并结束。**不得再调用任何 tool**。未解决的待查证项在 unanswerable 中如实告知用户。

</exit_prompt>"""


def load_static_prompt() -> str:
    """Load the static system prompt from the markdown template file."""
    prompt_path = PROMPTS_DIR / "agentic_system.md"
    if not prompt_path.exists():
        raise FileNotFoundError(f"System prompt not found: {prompt_path}")
    return prompt_path.read_text(encoding="utf-8")


def get_exit_prompt() -> str:
    """Return the prompt appended when max_rounds is reached."""
    return _EXIT_PROMPT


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
