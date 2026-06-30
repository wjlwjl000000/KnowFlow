from langchain.agents.middleware import dynamic_prompt

from knowflow.agentic_rag.prompts import (
    format_draft_memory,
    format_memories_xml,
    get_exit_prompt,
)


def build_system_prompt(base_prompt: str, state: dict, context: dict) -> str:
    """Core prompt-building logic, testable without the middleware framework.

    Appends (in order):
    1. Draft memory table (sub_queries + mastered_info from state)
    2. Knowledge memory XML (from context, if any hits)
    3. Exit prompt (when state.remaining_searches <= 0)
    """
    result = base_prompt

    # 1. Draft memory
    draft = format_draft_memory(
        state.get("sub_queries", []),
        state.get("mastered_info", []),
    )
    if draft:
        result += "\n\n" + draft

    # 2. Knowledge memory (pre-queried by service, placed in context)
    memories = context.get("knowledge_memories")
    if memories:
        result += "\n\n" + format_memories_xml(memories)

    # 3. Exit prompt — check remaining_searches from state
    if state.get("remaining_searches", 0) <= 0:
        result += get_exit_prompt()

    return result


@dynamic_prompt
def inject_draft_memory(request):
    """Middleware that runs before each LLM call.

    Delegates to build_system_prompt for the actual logic.
    """
    return build_system_prompt(
        base_prompt=request.system_prompt,
        state=request.state,
        context=request.runtime.context,
    )
