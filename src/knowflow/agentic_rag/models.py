from operator import add
from typing import Annotated, Any

from pydantic import BaseModel, Field
from langchain.agents import AgentState


def _merge_mastered_info(left: list[str], right: list[str]) -> list[str]:
    """Merge two mastered_info updates: right-side values overlay left at same index."""
    result = list(left)
    for i, val in enumerate(right):
        if i < len(result):
            result[i] = val
        else:
            result.append(val)
    return result


def _merge_marker_dicts(left: dict[str, dict], right: dict[str, dict]) -> dict[str, dict]:
    """Merge marker dicts.  If right is empty, write_answer cleared it — keep
    left (accumulated markers from concurrent searches).  Otherwise merge."""
    if not right:
        return left
    if not left:
        return right
    return {**left, **right}


class KnowFlowAgentState(AgentState):
    """Agent state for the agentic RAG loop.

    Uses Annotated reducers so concurrent tool calls (e.g. search + write_answer
    in the same step) can both update the same keys without conflicts.
    """

    sub_queries: Annotated[list[str], add]
    mastered_info: Annotated[list[str], _merge_mastered_info]
    source_pool: Annotated[list[dict], add]
    marker_to_chunk_id: Annotated[dict[str, dict], _merge_marker_dicts]
    remaining_searches: int


class FinalAnswer(BaseModel):
    """Structured output the agent must produce at the end of the loop."""

    answerable: str = Field(
        default="",
        description=(
            "基于已掌握证据可以直接回答的部分。"
            "仅当存在可回答内容时输出此标签"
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
