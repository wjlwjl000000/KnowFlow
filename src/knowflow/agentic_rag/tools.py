import asyncio
import json
import os
import re
from typing import Any

from langchain_core.messages import ToolMessage, RemoveMessage
from langchain_openai import ChatOpenAI
from langgraph.types import Command

from knowflow.agentic_rag.models import AnswerSlot
from knowflow.agentic_rag.prompts import format_draft_memory, get_exit_prompt
from knowflow.contracts.retrieval import CandidateNode


# ---------------------------------------------------------------------------
# Marker helpers
# ---------------------------------------------------------------------------

def _build_search_results_xml(
    sub_queries: list[str],
    results: list[list[CandidateNode]],
    marker_map: dict[str, dict],
    start_offset: int,
    duplicates: list[str] | None = None,
) -> str:
    """Build a flat, deduplicated <search_results> XML response.

    Chunks are deduplicated by *doc_id* across all sub_queries within this
    call.  Each unique chunk is emitted once with a ``querys`` attribute
    listing every sub_query that retrieved it.
    """
    parts = ["<search_results>"]

    # --- dedup by content (same doc can have many chunks) ---
    unique: dict[str, tuple[CandidateNode, set[str]]] = {}
    for query, nodes in zip(sub_queries, results):
        for node in nodes:
            key = node.content
            if key in unique:
                unique[key][1].add(query)
            else:
                unique[key] = (node, {query})

    parts.append(f"  <chunks_retrieved>{len(unique)}</chunks_retrieved>")

    # --- assign markers & emit chunks ---
    for i, (_, (node, querys)) in enumerate(unique.items()):
        marker = f"c{start_offset + i}"
        doc_id = node.metadata.doc_id
        marker_map[marker] = {
            "chunk_id": doc_id,
            "content": node.content,
            "title": node.metadata.title,
            "source_path": node.metadata.source_path,
        }
        parts.append(
            f'  <chunk marker="{marker}" '
            f'doc_id="{doc_id}" '
            f'title="{node.metadata.title}" '
            f'score="{node.score:.2f}">'
        )
        parts.append("    <querys>")
        for q in sorted(querys):
            parts.append(f"      <q>{q}</q>")
        parts.append("    </querys>")
        parts.append(f"    {node.content}")
        parts.append("  </chunk>")

    if duplicates:
        parts.append("  <duplicates_skipped>")
        for d in duplicates:
            parts.append(f"    <query>{d}</query>")
            parts.append(
                "    <hint>该问题已检索过，请检查草稿记忆或拆分为更细的子问题</hint>"
            )
        parts.append("  </duplicates_skipped>")

    parts.append("</search_results>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Semantic dedup — batch LLM call with few-shot prompt
# ---------------------------------------------------------------------------

_BATCH_DEDUP_PROMPT = """判断以下"新问题"是否与"已有问题"列表中的任何一个在语义上等价（问的是同一件事）。

已有问题:
{existing_list}

新问题:
{new_list}

对每个新问题，判断是否与任一已有问题语义重复。返回 JSON 数组，包含重复的新问题索引（0-based）。
仅返回 JSON，不要其他内容。

示例1:
已有问题: ["公司差旅报销上限", "超出上限谁来审批"]
新问题: ["出差住宿报销标准", "审批流程"]
输出: [0]

示例2:
已有问题: ["年假天数计算规则"]
新问题: ["加班费怎么算", "病假需要什么证明"]
输出: []

示例3:
已有问题: ["公司差旅报销上限"]
新问题: ["差旅报销的最高金额是多少"]
输出: [0]"""


async def _batch_semantic_dedup(
    new_queries: list[str],
    existing_queries: list[str],
    dedup_llm: ChatOpenAI,
) -> tuple[list[str], list[str]]:
    """Batch semantic dedup: one LLM call for all new queries."""
    if not existing_queries or not new_queries:
        return (new_queries, [])

    existing_list = "\n".join(f"- {q}" for q in existing_queries)
    new_list = "\n".join(f"[{i}] {q}" for i, q in enumerate(new_queries))

    prompt = _BATCH_DEDUP_PROMPT.format(
        existing_list=existing_list,
        new_list=new_list,
    )

    try:
        response = await dedup_llm.ainvoke(prompt)
        text = response.content.strip() if hasattr(response, "content") else str(response).strip()
        if "```" in text:
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        duplicate_indices: list[int] = json.loads(text)

        unique = [q for i, q in enumerate(new_queries) if i not in duplicate_indices]
        duplicates = [q for i, q in enumerate(new_queries) if i in duplicate_indices]
        return (unique, duplicates)
    except Exception:
        print("[dedup] batch dedup LLM call failed, treating all as unique")
        return (new_queries, [])


# ---------------------------------------------------------------------------
# Tool factories
# ---------------------------------------------------------------------------

_SLOT_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _tool_message(content: str, runtime: Any) -> list[ToolMessage]:
    return [ToolMessage(content=content, tool_call_id=runtime.tool_call_id)]


def make_upsert_answer_slots():
    """Factory: create the upsert_answer_slots tool function."""

    def upsert_answer_slots(
        slot_ids: list[str],
        slot_questions: list[str],
        required: list[bool],
        runtime: Any,
    ) -> Command:
        """Plan answer slots before searching.

        Args:
            slot_ids: Stable lowercase ids using letters, digits, and underscores.
            slot_questions: Natural-language questions used for retrieval.
            required: Whether each slot blocks final answer completion.
            runtime: Injected by LangGraph/ToolRuntime. Do not supply this from the agent/tool caller.
        """
        if not (len(slot_ids) == len(slot_questions) == len(required)):
            return Command(update={
                "messages": _tool_message(
                    "错误: slot_ids、slot_questions、required 长度不一致。", runtime
                ),
            })

        if len(set(slot_ids)) != len(slot_ids):
            return Command(update={
                "messages": _tool_message("错误: slot_id 不能重复。", runtime),
            })

        existing = dict(runtime.state.get("answer_slots", {}) or {})
        slots: dict[str, dict] = {}
        for slot_id, question, is_required in zip(slot_ids, slot_questions, required):
            if not _SLOT_ID_RE.match(slot_id):
                return Command(update={
                    "messages": _tool_message(f"错误: 非法 slot_id={slot_id}。", runtime),
                })
            if not question.strip():
                return Command(update={
                    "messages": _tool_message(
                        f"错误: slot_id={slot_id} 的 slot_question 不能为空。", runtime
                    ),
                })

            previous = existing.get(slot_id, {})
            slot = AnswerSlot(
                slot_id=slot_id,
                slot_question=question,
                required=bool(is_required),
                status=previous.get("status", "pending"),
                answer=previous.get("answer", ""),
                markers=list(previous.get("markers", [])),
                sources=[dict(source) for source in previous.get("sources", [])],
            )
            slots[slot_id] = slot.model_dump()

        slot_list = ", ".join(slot_ids)
        return Command(update={
            "answer_slots": slots,
            "messages": _tool_message(f"已登记 {len(slots)} 个回答槽位: {slot_list}。", runtime),
        })

    return upsert_answer_slots


def make_search_knowledge_base(
    retrieval_service,
    dedup_llm: ChatOpenAI,
    retriever_config,
    query_rewriter=None,
    top_n: int = 3,
):
    """Factory: create the search_knowledge_base tool function.

    When *query_rewriter* is provided and enabled, each sub_query is
    rewritten for the BM25/keyword channel while the original is used
    for the vector channel (dual-path retrieval).
    """

    async def search_knowledge_base(
        sub_queries: list[str],
        runtime: Any,
    ) -> Command:
        """检索知识库：对每个子问题进行并发检索，返回 XML 格式的 chunk 结果。

        参数
        - sub_queries: 当前待查询的自然语言子问题列表。必须是当前待查询的
          原始子问题，不做修改。禁止加入与当前任务无关的外部知识或常识。
          每个子问题应是一个可以独立检索、含义完整的问句，
          如 ["员工差旅报销上限是多少？", "超出上限由谁审批？"]，而非实体名词列表。

        返回
        <search_results> 内包含去重后的 <chunk> 元素，
        每个 chunk 带有 marker="cN" 和 querys（命中该 chunk 的子问题列表）。

        注意：runtime 参数由系统自动注入，调用时无需也不应传入。
        """
        state = runtime.state

        existing_queries: list[str] = list(state.get("sub_queries", []))
        start_offset = len(existing_queries)

        remaining = state.get("remaining_searches", 0)
        new_remaining = max(0, remaining - 1)

        # Batch semantic dedup
        try:
            new_queries, duplicates = await _batch_semantic_dedup(
                sub_queries, existing_queries, dedup_llm
            )
        except Exception as e:
            print(f"[search_knowledge_base] dedup failed: {e}")
            new_queries = list(sub_queries)
            duplicates = []

        if not new_queries:
            xml = _build_search_results_xml(
                [], [], {}, start_offset, duplicates=duplicates
            )
            return Command(update={
                "remaining_searches": new_remaining,
                "messages": [
                    ToolMessage(content=xml, tool_call_id=runtime.tool_call_id)
                ],
            })

        # Append to state
        updated_sub_queries = existing_queries + new_queries
        updated_mastered = list(state.get("mastered_info", [])) + [
            "[待查证]"
        ] * len(new_queries)

        # Concurrent retrieval
        try:
            results = await asyncio.gather(
                *[
                    retrieval_service.retrieve_async(
                        q, config=retriever_config, rewriter=query_rewriter,
                    )
                    for q in new_queries
                ]
            )
        except Exception as e:
            print(f"[search_knowledge_base] retrieval failed: {e}")
            return Command(update={
                "remaining_searches": new_remaining,
                "messages": [
                    ToolMessage(
                        content=(
                            f"<search_results>\n"
                            f"  <error>检索失败: {e}</error>\n"
                            f"  <hint>请稍后重试，或标注相关子问题为无法回答</hint>\n"
                            f"</search_results>"
                        ),
                        tool_call_id=runtime.tool_call_id,
                    )
                ],
            })

        results = [list(r[:top_n]) for r in results]

        marker_map: dict[str, dict] = {}
        xml = _build_search_results_xml(
            new_queries, results, marker_map, start_offset,
            duplicates=duplicates,
        )

        return Command(update={
            "sub_queries": updated_sub_queries,
            "mastered_info": updated_mastered,
            "remaining_searches": new_remaining,
            "marker_to_chunk_id": marker_map,
            "messages": [
                ToolMessage(content=xml, tool_call_id=runtime.tool_call_id)
            ],
        })

    return search_knowledge_base


def make_write_answer():
    """Factory: create the write_answer tool function."""

    def write_answer(
        indexes: list[int],
        answers: list[str],
        markers: list[list[str]],
        runtime: Any,
    ) -> Command:
        """记录检索结果：对指定索引的子问题写入答案，并关联引用的 chunk marker。

        参数
        - indexes: 要记录的子问题索引列表（0-based，对应草稿记忆中的 # 列）
        - answers: 各子问题的答案文本，基于检索到的 chunk 证据撰写
        - markers: 各子问题引用的 chunk marker 列表，
          如 ["c0", "c1"]
          每个 marker 来自 search_knowledge_base 返回的 <chunk marker="...">
          ⚠️ 必须引用检索结果中所有支撑该答案的 chunk，不得遗漏任何一个相关 marker

        注意：runtime 参数由系统自动注入，调用时无需也不应传入。
        """
        try:
            state = runtime.state

            master_info: list[str] = list(state.get("mastered_info", []))
            marker_map: dict[str, dict] = dict(state.get("marker_to_chunk_id", {}))
            source_pool: list[dict] = list(state.get("source_pool", []))

            # Track existing content for O(1) cross-round dedup (content is the
            # real chunk identity — doc_id is shared by all chunks of a document)
            seen_content: set[str] = {item["content"] for item in source_pool}
            new_entries: list[dict] = []

            if not (len(indexes) == len(answers) == len(markers)):
                return Command(update={
                    "messages": [
                        ToolMessage(
                            content=(
                                f"错误: indexes({len(indexes)})、answers({len(answers)})、"
                                f"markers({len(markers)}) 长度不一致，请重新调用"
                            ),
                            tool_call_id=runtime.tool_call_id,
                        )
                    ],
                })

            for idx, answer, marker_list in zip(indexes, answers, markers):
                if 0 <= idx < len(master_info):
                    master_info[idx] = answer
                else:
                    return Command(update={
                        "messages": [
                            ToolMessage(
                                content=(
                                    f"错误: index={idx} 越界，"
                                    f"有效范围 0-{len(master_info)-1}，请修正后重试"
                                ),
                                tool_call_id=runtime.tool_call_id,
                            )
                        ],
                    })

                for m in marker_list:
                    # Normalize marker: LLM may pass "[c0]" or "0" instead of "c0"
                    m_clean = m.strip("[]")
                    normalized = m_clean if m_clean.startswith("c") else f"c{m_clean}"
                    if normalized in marker_map:
                        entry = marker_map[normalized]
                        c = entry["content"]
                        if c not in seen_content:
                            seen_content.add(c)
                            new_entries.append(entry)

            # Build message updates: replace old search messages with placeholder
            messages = state.get("messages", [])
            message_updates = []
            for msg in messages:
                if (
                    isinstance(msg, ToolMessage)
                    and getattr(msg, "name", None) == "search_knowledge_base"
                ):
                    message_updates.append(RemoveMessage(id=msg.id))
                    message_updates.append(ToolMessage(
                        content="[已记录到草稿记忆]",
                        tool_call_id=msg.tool_call_id,
                        name=msg.name,
                        id=msg.id,
                    ))

            # Build summary content: confirmation + draft memory
            content = f"已记录 {len(indexes)} 个子问题的掌握情况。"

            # Append draft memory
            draft_xml = format_draft_memory(
                state.get("sub_queries", []),
                master_info,
            )
            if draft_xml:
                content += f"\n\n{draft_xml}"

            message_updates.append(ToolMessage(
                content=content,
                tool_call_id=runtime.tool_call_id,
            ))

            # Exit prompt injected as SystemMessage for prominence
            if state.get("remaining_searches", 1) <= 0:
                from langchain_core.messages import SystemMessage
                message_updates.append(SystemMessage(content=get_exit_prompt()))

            return Command(update={
                "mastered_info": master_info,
                "source_pool": new_entries,
                "marker_to_chunk_id": {},
                "messages": message_updates,
            })

        except Exception as e:
            print(f"[write_answer] failed: {e}")
            return Command(update={
                "messages": [
                    ToolMessage(
                        content=f"写入失败: {e}。请重试或标注相关问题为无法回答后生成 FinalAnswer。",
                        tool_call_id=runtime.tool_call_id,
                    )
                ],
            })

    return write_answer
