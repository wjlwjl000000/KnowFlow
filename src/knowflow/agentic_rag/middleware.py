from typing import Any
from xml.etree import ElementTree

from langchain.agents.middleware import after_agent, after_model, dynamic_prompt
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from knowflow.agentic_rag.models import AgenticRAGContext
from knowflow.agentic_rag.prompts import format_memories_xml

_AGENTIC_RAG_TOOL_NAMES = {
    "upsert_answer_slots",
    "search_knowledge_base",
    "write_slot_answers",
    "read_slot_memory",
}
_MAX_INVALID_TOOL_ERROR_CHARS = 80
_MAX_INVALID_TOOL_ARGS_PREVIEW_CHARS = 80


def build_system_prompt(
    base_prompt: str, state: dict, context: AgenticRAGContext
) -> str:
    """Append knowledge_memories to the static system prompt.

    Draft memory and exit prompt are no longer injected here — they
    are returned by write_answer as part of ToolMessage content.
    """
    result = base_prompt

    memories = context.knowledge_memories
    if memories:
        result += "\n\n" + format_memories_xml(memories)

    return result


@dynamic_prompt
def inject_draft_memory(request):
    """Middleware that appends knowledge_memories before each LLM call."""
    return build_system_prompt(
        base_prompt=request.system_prompt,
        state=request.state,
        context=request.runtime.context,
    )


def _compact_feedback_value(value: Any, limit: int) -> str:
    compacted = " ".join(str(value).split())
    if len(compacted) <= limit:
        return compacted
    return compacted[: limit - 1] + "…"


def _invalid_tool_call_feedback(tool_name: str, error: Any, args: Any) -> str:
    parts = [
        "工具参数 JSON 解析失败。",
        f"tool={tool_name}。",
    ]
    if error:
        parts.append(
            f"error={_compact_feedback_value(error, _MAX_INVALID_TOOL_ERROR_CHARS)}。"
        )
    elif args:
        parts.append(
            "args_preview="
            f"{_compact_feedback_value(args, _MAX_INVALID_TOOL_ARGS_PREVIEW_CHARS)}。"
        )
    parts.append("请重新调用同一个工具并生成合法 JSON arguments。不要输出最终回答。")
    return "".join(parts)


@after_model(can_jump_to=["model"])
def guard_invalid_tool_calls(state: dict, runtime) -> dict[str, Any] | None:
    """Send invalid tool-call JSON parse failures back to the model for repair."""
    messages = state.get("messages", [])
    last_ai_message = next(
        (message for message in reversed(messages) if isinstance(message, AIMessage)),
        None,
    )
    if not last_ai_message or not last_ai_message.invalid_tool_calls:
        return None

    error_messages: list[ToolMessage] = []
    for invalid_call in last_ai_message.invalid_tool_calls:
        tool_name = invalid_call.get("name") or ""
        tool_call_id = invalid_call.get("id")
        if tool_name not in _AGENTIC_RAG_TOOL_NAMES or not tool_call_id:
            continue
        error_messages.append(ToolMessage(
            content=_invalid_tool_call_feedback(
                tool_name,
                invalid_call.get("error"),
                invalid_call.get("args"),
            ),
            tool_call_id=tool_call_id,
            name=tool_name,
            status="error",
        ))

    if not error_messages:
        return None
    return {"messages": error_messages, "jump_to": "model"}


_FINAL_XML_RETRY_LIMIT = 1
_FINAL_XML_ALLOWED_TAGS = {"answerable", "unanswerable"}


def _last_ai_message(state: dict) -> AIMessage | None:
    return next(
        (message for message in reversed(state.get("messages", [])) if isinstance(message, AIMessage)),
        None,
    )


def _final_xml_error(content: str) -> str | None:
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError:
        return "必须是完整且可解析的 XML"

    if root.tag != "final_answer":
        return "根标签必须是 final_answer"
    if root.attrib or (root.text and root.text.strip()):
        return "final_answer 根标签不能包含属性或正文文本"
    if not root:
        return "必须包含 answerable 或 unanswerable"

    seen_tags: set[str] = set()
    has_content = False
    for child in root:
        if child.tag not in _FINAL_XML_ALLOWED_TAGS:
            return "只允许 answerable 和 unanswerable 子标签"
        if child.tag in seen_tags:
            return "answerable 和 unanswerable 各最多出现一次"
        if child.attrib or list(child) or (child.tail and child.tail.strip()):
            return "子标签不能包含属性、嵌套标签或尾随文本"
        seen_tags.add(child.tag)
        has_content = has_content or bool((child.text or "").strip())

    return None if has_content else "至少一个子标签必须包含非空内容"


@after_agent(can_jump_to=["model"])
def guard_final_xml(state: dict, runtime) -> dict[str, Any] | None:
    """Request one model retry when the terminal final-answer XML is invalid."""
    if int(state.get("final_xml_retry_count", 0)) >= _FINAL_XML_RETRY_LIMIT:
        return None

    last_ai_message = _last_ai_message(state)
    if not last_ai_message or not isinstance(last_ai_message.content, str):
        return None

    error = _final_xml_error(last_ai_message.content.strip())
    if error is None:
        return None

    feedback = (
        "final XML 格式无效，原因：" + error + "。"
        "不要调用工具或检索，只输出合法 XML。"
        "格式为 <final_answer><answerable>内容</answerable>"
        "<unanswerable>证据不足部分</unanswerable></final_answer>，"
        "其中至少保留一个非空子标签。"
    )
    return {
        "messages": [HumanMessage(content=feedback)],
        "final_xml_retry_count": int(state.get("final_xml_retry_count", 0)) + 1,
        "jump_to": "model",
    }
