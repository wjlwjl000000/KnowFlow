import asyncio
import json
import os
from typing import Any

from langchain_core.messages import ToolMessage, RemoveMessage
from langchain_openai import ChatOpenAI
from langgraph.types import Command

from knowflow.contracts.retrieval import CandidateNode


# ---------------------------------------------------------------------------
# Marker helpers
# ---------------------------------------------------------------------------

def _assign_markers(
    nodes: list[CandidateNode],
    marker_map: dict[str, dict],
    start: int,
) -> str:
    """Build XML chunk elements with sequential markers, populate marker_map."""
    parts: list[str] = []
    for i, node in enumerate(nodes):
        marker = f"[c{start + i}]"
        marker_map[marker] = {
            "chunk_id": node.metadata.doc_id,
            "content": node.content,
            "title": node.metadata.title,
            "source_path": node.metadata.source_path,
        }
        parts.append(
            f'    <chunk marker="{marker}" '
            f'doc_id="{node.metadata.doc_id}" '
            f'title="{node.metadata.title}" '
            f'score="{node.score:.2f}">'
        )
        parts.append(f"      {node.content}")
        parts.append("    </chunk>")
    return "\n".join(parts)


def _build_search_results_xml(
    sub_queries: list[str],
    results: list[list[CandidateNode]],
    marker_map: dict[str, dict],
    start_offset: int,
    duplicates: list[str] | None = None,
) -> str:
    """Build the full <search_results> XML response."""
    parts = ["<search_results>"]

    marker_idx = 0
    for i, (query, nodes) in enumerate(zip(sub_queries, results)):
        actual_idx = start_offset + i
        parts.append(f'  <sub_query index="{actual_idx}" query="{query}">')
        parts.append(f"    <chunks_retrieved>{len(nodes)}</chunks_retrieved>")
        chunks_xml = _assign_markers(nodes, marker_map, start=marker_idx)
        parts.append(chunks_xml)
        parts.append("  </sub_query>")
        marker_idx += len(nodes)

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

        sub_queries 必须是当前待查询的子问题，不做修改。
        禁止在子问题中加入与当前任务无关的外部知识或常识。
        每个子问题应是一个可以独立检索、含义完整的自然语言问句，
        如 ["员工差旅报销上限是多少？", "超出上限由谁审批？"]，而非实体名词列表。

        返回格式：<search_results> 内包含 <sub_query> 元素，每个元素下
        有 <chunks_retrieved> 数量及 <chunk marker="[cN]"> 的 XML 包裹的 chunk 内容。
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
        print(f"\n[search_knowledge_base] markers: {list(marker_map.keys())}")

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

        indexes: 要记录的子问题索引列表（0-based，对应草稿记忆中的 # 列）
        answers: 各子问题的答案文本，基于检索到的 chunk 证据撰写
        markers: 各子问题引用的 chunk marker 列表，如 [["[c0]", "[c1]"], ["[c3]"]]
                 每个 marker 来自 search_knowledge_base 返回的 <chunk marker="...">
        """
        try:
            state = runtime.state

            master_info: list[str] = list(state.get("mastered_info", []))
            marker_map: dict[str, dict] = dict(state.get("marker_to_chunk_id", {}))
            source_pool: list[dict] = list(state.get("source_pool", []))

            # --- 节点日志：marker → source_pool 追踪 ---
            all_markers = [m for ml in markers for m in ml]
            existing_ids = {item["chunk_id"] for item in source_pool}
            print(f"\n[write_answer] indexes={indexes}")
            print(f"  requested markers: {all_markers}")
            print(f"  marker_map keys: {list(marker_map.keys())}")
            print(f"  source_pool before (chunk_ids): {existing_ids}")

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
                    # Normalize marker: LLM may pass "c0" instead of "[c0]"
                    normalized = m if "[" in m else f"[{m}]"
                    if normalized in marker_map:
                        entry = marker_map[normalized]
                        cid = entry["chunk_id"]
                        # Dedup by chunk_id
                        if not any(item.get("chunk_id") == cid for item in source_pool):
                            source_pool.append(entry)
                            print(f"  {normalized} → {cid} [NEW, title={entry['title']}]")
                        else:
                            print(f"  {normalized} → {cid} [SKIP, already in source_pool]")
                    else:
                        print(f"  {normalized} → NOT FOUND in marker_map")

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

            # Add the current tool's response
            message_updates.append(ToolMessage(
                content=f"已记录 {len(indexes)} 个子问题的掌握情况。",
                tool_call_id=runtime.tool_call_id,
            ))

            final_ids = {item["chunk_id"] for item in source_pool}
            print(f"  source_pool after: {len(source_pool)} unique chunks, ids={final_ids}\n")

            return Command(update={
                "mastered_info": master_info,
                "source_pool": source_pool,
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
