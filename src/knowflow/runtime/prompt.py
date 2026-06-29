"""Prompt construction for RuntimeRAGService.

Uses string-based XML construction (no template engine) to build the
human-prompt from a question and retrieved contexts.  Error feedback is
appended to the system prompt only, never to the human prompt.
"""

from __future__ import annotations

from knowflow.contracts.retrieval import CandidateNode


def build_question_xml(question: str) -> str:
    """Wrap *question* in ``<question>...</question>`` XML tags."""
    return f"<question>\n{question}\n</question>"


def build_contexts_xml(contexts: list[CandidateNode]) -> str:
    """Build ``<contexts>`` XML block from a list of CandidateNode objects.

    Each context is wrapped in a ``<context>`` tag with index, doc_id, and
    title attributes.  The content is embedded as the tag body.
    """
    parts: list[str] = ["<contexts>"]
    for i, ctx in enumerate(contexts):
        doc_id = ctx.metadata.doc_id
        title = ctx.metadata.title
        section = ctx.metadata.header_path
        parts.append(
            f'<context index="{i}" doc_id="{doc_id}" title="{title}" section="{section}">'
        )
        parts.append(ctx.content)
        parts.append("</context>")
    parts.append("</contexts>")
    return "\n".join(parts)


def build_messages(
    base_system_prompt: str,
    question: str,
    contexts: list[CandidateNode],
    error_feedback: str | None,
) -> tuple[str, str]:
    """Build a (system_prompt, human_prompt) tuple for the LLM call.

    If *error_feedback* is provided, it is appended to *base_system_prompt*
    inside ``<error_feedback>...</error_feedback>`` XML tags, prefixed by a
    ``# Retry Feedback`` section header.

    The human prompt consists of the question XML followed by the contexts
    XML.  Error feedback is never appended to the human prompt.
    """
    system_prompt = base_system_prompt
    if error_feedback:
        system_prompt += (
            "\n\n# Retry Feedback\n\n"
            "<error_feedback>\n"
            + error_feedback
            + "\n</error_feedback>"
        )
    human_prompt = (
        build_question_xml(question)
        + "\n\n"
        + build_contexts_xml(contexts)
    )
    return system_prompt, human_prompt
