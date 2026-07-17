import asyncio
import re
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from langchain_core.messages import ToolMessage, RemoveMessage
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command

from knowflow.agentic_rag.models import AnswerSlot, SlotMemoryCard
from knowflow.agentic_rag.prompts import (
    format_draft_memory,
    format_slot_memory_xml,
    get_exit_prompt,
)
from knowflow.contracts.retrieval import CandidateNode


# ---------------------------------------------------------------------------
# Marker helpers
# ---------------------------------------------------------------------------

def _build_search_results_xml(
    slot_ids: list[str],
    slot_questions: list[str],
    results: list[list[CandidateNode]],
    marker_map: dict[str, dict],
    start_offset: int,
    duplicates: list[str] | None = None,
) -> str:
    """Build a flat, content-deduplicated <search_results> XML response."""
    parts = ["<search_results>"]
    unique: dict[str, tuple[CandidateNode, dict[str, str]]] = {}

    for slot_id, question, nodes in zip(slot_ids, slot_questions, results):
        for node in nodes:
            if node.content not in unique:
                unique[node.content] = (node, {})
            unique[node.content][1][slot_id] = question

    parts.append(f"  <chunks_retrieved>{len(unique)}</chunks_retrieved>")

    for i, (_, (node, candidate_slots)) in enumerate(unique.items()):
        marker = f"c{start_offset + i}"
        doc_id = node.metadata.doc_id
        slot_id_list = sorted(candidate_slots)
        marker_map[marker] = {
            "chunk_id": doc_id,
            "content": node.content,
            "title": node.metadata.title,
            "source_path": node.metadata.source_path,
            "candidate_slots": slot_id_list,
        }
        parts.append(
            f"  <chunk marker={quoteattr(marker)} "
            f"doc_id={quoteattr(doc_id)} "
            f"title={quoteattr(node.metadata.title)} "
            f"score={quoteattr(f'{node.score:.2f}')}>"
        )
        parts.append("    <candidate_slots>")
        for slot_id in slot_id_list:
            parts.append(
                f"      <slot id={quoteattr(slot_id)} "
                f"question={quoteattr(candidate_slots[slot_id])} />"
            )
        parts.append("    </candidate_slots>")
        parts.append(f"    {escape(node.content)}")
        parts.append("  </chunk>")

    if duplicates:
        parts.append("  <duplicates_skipped>")
        for duplicate in duplicates:
            parts.append(f"    <query>{escape(duplicate)}</query>")
        parts.append("  </duplicates_skipped>")

    parts.append("</search_results>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Tool factories
# ---------------------------------------------------------------------------

_SLOT_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _tool_message(content: str, runtime: Any) -> list[ToolMessage]:
    return [ToolMessage(content=content, tool_call_id=runtime.tool_call_id)]


def _append_exit_prompt_if_exhausted(content: str, remaining_searches: int) -> str:
    if remaining_searches <= 0:
        return f"{content}\n\n{get_exit_prompt()}"
    return content


def _rejection_delta(key: str) -> dict[str, int]:
    return {key: 1}


def _normalize_marker(marker: Any) -> str:
    value = str(marker).strip().strip("[]").strip()
    if value.startswith("c"):
        return value
    return f"c{value}"


def _source_from_marker_entry(entry: dict) -> dict:
    return {
        "chunk_id": entry.get("chunk_id", ""),
        "content": entry.get("content", ""),
        "title": entry.get("title", ""),
        "source_path": entry.get("source_path", ""),
    }


def _new_source_pool_entries(marker_map: dict[str, dict], existing_source_pool: list[dict]) -> list[dict]:
    seen_sources = {
        item.get("content") or item.get("chunk_id")
        for item in existing_source_pool
        if item.get("content") or item.get("chunk_id")
    }
    new_source_pool: list[dict] = []
    for entry in marker_map.values():
        source = _source_from_marker_entry(entry)
        key = source.get("content") or source.get("chunk_id")
        if key and key not in seen_sources:
            seen_sources.add(key)
            new_source_pool.append(source)
    return new_source_pool


def make_write_slot_answers():
    """Factory: create the write_slot_answers tool function."""

    def write_slot_answers(
        slot_ids: list[str],
        statuses: list[str],
        answers: list[str],
        runtime: ToolRuntime,
        markers: list[list[str]] | None = None,
    ) -> Command:
        """Write one or more answer slot memory cards.

        Args:
            slot_ids: Existing answer slot ids to write.
            statuses: Per-slot status, either "answered" or "unanswerable".
                Write "answered" ONLY when every explicit constraint in the
                slot_question is addressed. If any dimension (role, action,
                object, condition, boundary) is missing from the evidence,
                write "unanswerable" instead and specify the exact gap.
            answers: Per-slot answer text. Each answer must be one plain line.
                Use only Chinese comma "，" and Chinese period "。" as
                punctuation. Do not use quotes, backslashes, colons, semicolons,
                brackets, angle brackets, bullets, Markdown, XML, or JSON-like
                fragments. Keep digits and English letters when needed, but
                express symbols in Chinese words, for example "500元每晚",
                "24小时内", "L3至L4". When multiple chunks support the same
                conclusion, merge the answer into one or two factual sentences
                instead of listing chunks.
            runtime: Injected by LangGraph/ToolRuntime. The agent/tool caller
                must not supply this argument.
            markers: Optional per-slot evidence markers for debugging only.
                markers are optional because source_pool is populated by
                search_knowledge_base using every recalled chunk. The agent
                does not need to cite every supporting chunk. If markers are
                provided, they must exist in the active search results.
        """
        markers = markers if markers is not None else [[] for _ in slot_ids]
        if not (len(slot_ids) == len(statuses) == len(answers) == len(markers)):
            return Command(update={
                "write_rejections": _rejection_delta("invalid_args"),
                "messages": _tool_message(
                    "Error: slot_ids, statuses, answers, and markers must have equal lengths.",
                    runtime,
                ),
            })

        slots = dict(runtime.state.get("answer_slots", {}) or {})
        marker_map = dict(runtime.state.get("marker_to_chunk_id", {}) or {})
        allowed_statuses = {"answered", "unanswerable"}

        normalized_batches: list[list[str]] = []
        for slot_id, status, answer, marker_list in zip(slot_ids, statuses, answers, markers):
            if slot_id not in slots:
                return Command(update={
                    "write_rejections": _rejection_delta("unknown_slot"),
                    "messages": _tool_message(f"Error: unknown slot_id: {slot_id}", runtime),
                })
            if status not in allowed_statuses:
                return Command(update={
                    "write_rejections": _rejection_delta("invalid_args"),
                    "messages": _tool_message(f"Error: invalid status for slot_id={slot_id}.", runtime),
                })

            normalized_markers = [_normalize_marker(marker) for marker in marker_list]
            for marker in normalized_markers:
                if marker not in marker_map:
                    return Command(update={
                        "write_rejections": _rejection_delta("unknown_marker"),
                        "messages": _tool_message(f"Error: unknown marker: {marker}", runtime),
                    })
            normalized_batches.append(normalized_markers)

        # Shallow-answer self-check: when writing "answered", verify the answer
        # text contains enough of the slot_question's key content words.
        # This catches partial answers that miss one or more explicit constraints.
        import re as _re
        _STOP_WORDS = {
            "什么", "哪些", "如何", "是否", "怎么", "为什么", "多少",
            "可以", "需要", "应该", "必须", "不能", "能够", "可能",
            "这个", "那个", "每个", "一个", "这种", "那种",
            "的是", "中的", "用于", "对于", "根据", "按照",
            "进行", "处理", "使用", "包括", "以及", "或者",
            "要求", "规定", "标准", "制度", "政策",
        }
        shallow_count = 0

        for slot_id, status, answer in zip(slot_ids, statuses, answers):
            if status != "answered":
                continue
            answer_text = str(answer).strip()
            slot_question = str(slots[slot_id].get("slot_question", ""))

            # Extract 2+ char Chinese words from slot_question, filter stop words
            q_words = [
                w for w in _re.findall(r"[一-鿿]{2,}", slot_question)
                if w not in _STOP_WORDS
            ]
            if not q_words:
                continue

            # Count key words present in answer
            hit = sum(1 for w in q_words if w in answer_text)
            hit_rate = hit / len(q_words)

            # Flag as shallow: answer too short OR < 30% key word coverage
            if len(answer_text) < 50 or hit_rate < 0.3:
                shallow_count += 1

        updated_slots: dict[str, dict] = {}

        for slot_id, status, answer, normalized_markers in zip(
            slot_ids,
            statuses,
            answers,
            normalized_batches,
        ):
            slot = dict(slots[slot_id])
            slot_sources = [_source_from_marker_entry(marker_map[marker]) for marker in normalized_markers]
            card = SlotMemoryCard(
                slot_id=slot_id,
                status=status,
                answer=str(answer).strip(),
                markers=normalized_markers,
                sources=slot_sources,
            )
            slot.update(card.model_dump(exclude={"slot_id"}))
            updated_slots[slot_id] = slot

        content = _append_exit_prompt_if_exhausted(
            f"Wrote {len(updated_slots)} answer slot(s). Search marker map cleared.",
            int(runtime.state.get("remaining_searches", 1)),
        )
        message_updates: list[Any] = []
        for msg in runtime.state.get("messages", []) or []:
            msg_content = getattr(msg, "content", "")
            is_search_message = (
                isinstance(msg, ToolMessage)
                and (
                    getattr(msg, "name", None) == "search_knowledge_base"
                    or (
                        isinstance(msg_content, str)
                        and "<search_results>" in msg_content
                    )
                )
            )
            if not is_search_message:
                continue

            message_id = getattr(msg, "id", None)
            if message_id:
                message_updates.append(RemoveMessage(id=message_id))
            message_updates.append(ToolMessage(
                content="[search results replaced by slot memory]",
                tool_call_id=msg.tool_call_id,
                name=getattr(msg, "name", None),
                id=message_id,
            ))

        message_updates.append(ToolMessage(content=content, tool_call_id=runtime.tool_call_id))

        return Command(update={
            "answer_slots": updated_slots,
            "source_pool": [],
            "marker_to_chunk_id": {},
            "messages": message_updates,
            "write_rejections": {"shallow_answer": shallow_count},
        })

    return write_slot_answers


def make_read_slot_memory():
    """Factory: create the read_slot_memory tool function."""

    def read_slot_memory(mode: str, runtime: ToolRuntime) -> Command:
        """Read answer slot memory as XML.

        Args:
            mode: One of "status", "full", or "final".
            runtime: Injected by LangGraph/ToolRuntime. The agent/tool caller
                must not supply this argument.
        """
        if mode not in {"status", "full", "final"}:
            return Command(update={
                "messages": _tool_message(
                    "Error: mode must be one of status, full, or final.",
                    runtime,
                ),
            })

        update: dict[str, Any] = {
            "messages": _tool_message(
                format_slot_memory_xml(
                    dict(runtime.state.get("answer_slots", {}) or {}),
                    mode=mode,
                ),
                runtime,
            )
        }
        if mode == "final":
            update["final_memory_read"] = True
        return Command(update=update)

    return read_slot_memory


def make_upsert_answer_slots():
    """Factory: create the upsert_answer_slots tool function."""

    def upsert_answer_slots(
        slot_ids: list[str],
        slot_questions: list[str],
        required: list[bool],
        runtime: ToolRuntime,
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
    """Factory: create the slot-only search_knowledge_base tool function."""

    async def search_knowledge_base(
        slot_ids: list[str],
        runtime: ToolRuntime,
    ) -> Command:
        """Search the knowledge base for existing answer slots.

        Args:
            slot_ids: Existing answer slot ids to search. Each slot's
                slot_question is used as the retrieval query.
            runtime: Injected by LangGraph/ToolRuntime. The agent/tool caller
                must not supply this argument.
        """
        state = runtime.state
        slots = dict(state.get("answer_slots", {}) or {})
        remaining = int(state.get("remaining_searches", 0))
        new_remaining = max(0, remaining - 1)
        start_offset = int(state.get("next_marker_index", 0))
        active_marker_map = dict(state.get("marker_to_chunk_id", {}) or {})

        if remaining <= 0:
            content = _append_exit_prompt_if_exhausted(
                (
                    "<search_results>\n"
                    "  <error>检索轮数已达上限，禁止继续调用 search_knowledge_base。</error>\n"
                    "</search_results>"
                ),
                0,
            )
            return Command(update={
                "remaining_searches": 0,
                "marker_to_chunk_id": active_marker_map,
                "next_marker_index": start_offset,
                "messages": _tool_message(content, runtime),
            })

        unknown_slot_ids = [slot_id for slot_id in slot_ids if slot_id not in slots]
        if unknown_slot_ids:
            return Command(update={
                "messages": _tool_message(
                    f"错误: 未知 slot_id: {', '.join(unknown_slot_ids)}",
                    runtime,
                ),
            })

        slot_questions = [str(slots[slot_id].get("slot_question", "")) for slot_id in slot_ids]
        if not slot_ids:
            marker_map: dict[str, dict] = {}
            xml = _build_search_results_xml(
                slot_ids=[],
                slot_questions=[],
                results=[],
                marker_map=marker_map,
                start_offset=start_offset,
            )
            return Command(update={
                "remaining_searches": new_remaining,
                "marker_to_chunk_id": active_marker_map,
                "next_marker_index": start_offset,
                "messages": _tool_message(
                    _append_exit_prompt_if_exhausted(xml, new_remaining),
                    runtime,
                ),
            })

        try:
            results = await asyncio.gather(
                *[
                    retrieval_service.retrieve_async(
                        question,
                        config=retriever_config,
                        rewriter=query_rewriter,
                    )
                    for question in slot_questions
                ]
            )
        except Exception as e:
            return Command(update={
                "remaining_searches": new_remaining,
                "marker_to_chunk_id": active_marker_map,
                "next_marker_index": start_offset,
                "messages": _tool_message(
                    _append_exit_prompt_if_exhausted(
                        "<search_results>\n"
                        f"  <error>检索失败: {escape(str(e))}</error>\n"
                        "  <hint>请稍后重试，或将相关 slot 标注为无法回答。</hint>\n"
                        "</search_results>",
                        new_remaining,
                    ),
                    runtime,
                ),
            })

        limited_results = [list(result[:top_n]) for result in results]
        marker_map: dict[str, dict] = {}
        xml = _build_search_results_xml(
            slot_ids=slot_ids,
            slot_questions=slot_questions,
            results=limited_results,
            marker_map=marker_map,
            start_offset=start_offset,
        )
        active_marker_map.update(marker_map)
        new_source_pool = _new_source_pool_entries(
            marker_map,
            list(state.get("source_pool", []) or []),
        )

        return Command(update={
            "remaining_searches": new_remaining,
            "source_pool": new_source_pool,
            "marker_to_chunk_id": active_marker_map,
            "next_marker_index": start_offset + len(marker_map),
            "messages": _tool_message(
                _append_exit_prompt_if_exhausted(xml, new_remaining),
                runtime,
            ),
        })

    return search_knowledge_base


def make_write_answer():
    """Factory: create the write_answer tool function."""

    def write_answer(
        indexes: list[int],
        answers: list[str],
        markers: list[list[str]],
        runtime: ToolRuntime,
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
            return Command(update={
                "messages": [
                    ToolMessage(
                        content=f"写入失败: {e}。请重试或标注相关问题为无法回答后生成 FinalAnswer。",
                        tool_call_id=runtime.tool_call_id,
                    )
                ],
            })

    return write_answer
