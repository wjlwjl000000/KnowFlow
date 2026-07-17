from operator import add
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field
from langchain.agents import AgentState


SlotStatus = Literal["pending", "answered", "unanswerable"]


class SlotMemoryCard(BaseModel):
    """Compressed evidence for one answer slot."""

    slot_id: str
    status: SlotStatus = "pending"
    answer: str = ""
    markers: list[str] = Field(default_factory=list)
    sources: list[dict] = Field(default_factory=list)


class AnswerSlot(BaseModel):
    """One answer obligation planned before retrieval."""

    slot_id: str
    slot_question: str
    required: bool = True
    status: SlotStatus = "pending"
    answer: str = ""
    markers: list[str] = Field(default_factory=list)
    sources: list[dict] = Field(default_factory=list)


class WriteRejections(BaseModel):
    """Minimal run monitoring for rejected write attempts."""

    invalid_args: int = 0
    unknown_slot: int = 0
    unknown_marker: int = 0
    shallow_answer: int = 0


def _merge_mastered_info(left: list[str], right: list[str]) -> list[str]:
    """Merge two mastered_info updates: right-side values overlay left at same index."""
    result = list(left)
    for i, val in enumerate(right):
        if i < len(result):
            result[i] = val
        else:
            result.append(val)
    return result


def _merge_answer_slots(left: dict[str, dict], right: dict[str, dict]) -> dict[str, dict]:
    result = dict(left or {})
    result.update(right or {})
    return result


def _replace_marker_dicts(left: dict[str, dict], right: dict[str, dict]) -> dict[str, dict]:
    return dict(right or {})


def _merge_source_pool(left: list[dict], right: list[dict]) -> list[dict]:
    result: list[dict] = []
    seen: set[str] = set()
    for item in [*(left or []), *(right or [])]:
        key = item.get("content") or item.get("chunk_id")
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        result.append(item)
    return result


def _merge_write_rejections(left: dict[str, int], right: dict[str, int]) -> dict[str, int]:
    base = WriteRejections().model_dump()
    base.update(left or {})
    for key, value in (right or {}).items():
        base[key] = int(base.get(key, 0)) + int(value)
    return base


class KnowFlowAgentState(AgentState):
    """Agent state for the agentic RAG loop.

    Uses Annotated reducers so concurrent tool calls (e.g. search + write_answer
    in the same step) can both update the same keys without conflicts.
    """

    sub_queries: Annotated[list[str], add]
    mastered_info: Annotated[list[str], _merge_mastered_info]
    source_pool: Annotated[list[dict], _merge_source_pool]
    marker_to_chunk_id: Annotated[dict[str, dict], _replace_marker_dicts]
    remaining_searches: int
    answer_slots: Annotated[dict[str, dict], _merge_answer_slots]
    final_memory_read: bool
    final_xml_retry_count: int
    next_marker_index: int
    write_rejections: Annotated[dict[str, int], _merge_write_rejections]
    early_final_blocked: bool


class AgenticRAGContext(BaseModel):
    """Runtime context passed to Agentic RAG middleware.

    Uses BaseModel (not TypedDict) so LangGraph can properly serialize
    the context through Pydantic during graph execution, avoiding
    ``PydanticSerializationUnexpectedValue`` warnings.
    """

    question: str
    knowledge_memories: list[dict] | None = None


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
