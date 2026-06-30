from pydantic import BaseModel, Field
from langchain.agents import AgentState


class KnowFlowAgentState(AgentState):
    """Agent state for the agentic RAG loop.

    sub_queries[i] <-> mastered_info[i] are index-aligned.
    source_pool accumulates chunk_ids across rounds.
    marker_to_chunk_id maps markers like [c0] to real chunk_ids — set by
    search_knowledge_base, consumed and cleared by write_answer.
    remaining_searches tracks remaining allowed search calls — initialized
    from config.max_rounds, decremented by search_knowledge_base.
    """

    sub_queries: list[str]
    mastered_info: list[str]
    source_pool: list[str]
    marker_to_chunk_id: dict[str, str]
    remaining_searches: int


class FinalAnswer(BaseModel):
    """Structured output the agent must produce at the end of the loop."""

    answerable: str = Field(
        min_length=1,
        description=(
            "基于已掌握证据可以直接回答的部分。"
            "若完全无法回答，写'当前知识库无法回答此问题'"
        ),
    )
    unanswerable: str | None = Field(
        default=None,
        description=(
            "无法回答的部分及原因。若所有子问题均可回答，填 None"
        ),
    )
    sources: list[str] = Field(
        default_factory=list,
        description="证据来源列表，每项格式：'[文档标题] 原文引用内容'",
    )
