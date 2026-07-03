from pydantic import BaseModel, Field
from langchain.agents import AgentState


class KnowFlowAgentState(AgentState):
    """Agent state for the agentic RAG loop.

    sub_queries[i] <-> mastered_info[i] are index-aligned.
    source_pool accumulates dict entries across rounds, each with chunk_id,
    content, title — used by service layer to inject FinalAnswer.sources.
    marker_to_chunk_id maps markers like [c0] to full chunk info dicts — set
    by search_knowledge_base, consumed and cleared by write_answer.
    remaining_searches tracks remaining allowed search calls — initialized
    from config.max_rounds, decremented by search_knowledge_base.
    """

    sub_queries: list[str]
    mastered_info: list[str]
    source_pool: list[dict]
    marker_to_chunk_id: dict[str, dict]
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
    sources: list[str] | None = Field(
        default=None,
        description="[强制要求] 无需填写此字段",
    )
    citations: list[dict] | None = Field(
        default=None,
        description="系统自动填充 — 结构化引用列表，前端展示用",
    )
