from langchain.agents.middleware import dynamic_prompt

from knowflow.agentic_rag.models import AgenticRAGContext
from knowflow.agentic_rag.prompts import format_memories_xml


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
