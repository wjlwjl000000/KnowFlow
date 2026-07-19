import os
import re

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage

from knowflow.agentic_rag.knowledge_memory import KnowledgeMemoryService
from knowflow.agentic_rag.middleware import (
    guard_final_xml,
    guard_invalid_tool_calls,
    inject_draft_memory,
)
from knowflow.agentic_rag.models import (
    AgenticRAGContext,
    FinalAnswer,
    KnowFlowAgentState,
    WriteRejections,
)
from knowflow.agentic_rag.prompts import (
    format_final_synthesis_input,
    get_final_synthesis_prompt,
    load_static_prompt,
)
from knowflow.agentic_rag.tools import (
    make_read_slot_memory,
    make_search_knowledge_base,
    make_upsert_answer_slots,
    make_write_slot_answers,
)
from knowflow.config import AgenticRAGConfig

#: Regex patterns for extracting structured output from the agent's final text.
_ANSWERABLE_RE = re.compile(
    r"<answerable>\s*(.*?)\s*</answerable>", re.DOTALL
)
_UNANSWERABLE_RE = re.compile(
    r"<unanswerable>\s*(.*?)\s*</unanswerable>", re.DOTALL
)


class AgenticRAGService:
    """Agentic RAG pipeline — iterative LLM-driven research loop.

    Wraps a LangChain create_agent with:
    - upsert_answer_slots: plan required answer obligations before retrieval
    - search_knowledge_base: retrieve evidence for existing answer slots
    - write_slot_answers: compress marked evidence into slot memory
    - read_slot_memory: expose compact status/full/final slot memory XML
    - @dynamic_prompt middleware: inject knowledge memory context
    - KnowledgeMemoryService (Phase 2): optional long-term cross-chunk reasoning cache

    Phase 1: construct without knowledge_memory (core loop works independently).
    Phase 2: inject KnowledgeMemoryService instance for caching + cascade-delete.
    """

    def __init__(
        self,
        retrieval_service,
        llm,
        config: AgenticRAGConfig,
        retriever_config,
        *,
        query_rewriter=None,
        knowledge_memory: "KnowledgeMemoryService | None" = None,
    ) -> None:
        self._config = config
        self._llm = llm
        self._retrieval_service = retrieval_service
        self._retriever_config = retriever_config
        self._knowledge_memory = knowledge_memory

        # Per-request cache stats (reset each ask())
        self._last_cache_stats: dict | None = None

        # Dedup LLM — lightweight model from env (few-shot batch prompt)
        dedup_model = os.environ.get("SUNFEI_MODEL", "lite")
        self._dedup_llm = ChatOpenAI(
            model=dedup_model,
            api_key=os.environ.get("SUNFEI_API_KEY", "not-set"),
            base_url=os.environ.get("SUNFEI_BASE_URL", ""),
            temperature=0,
        )

        # Build tools
        upsert_tool = make_upsert_answer_slots()
        search_tool = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=self._dedup_llm,
            retriever_config=retriever_config,
            query_rewriter=query_rewriter,
            top_n=config.top_n,
        )
        write_tool = make_write_slot_answers()
        read_tool = make_read_slot_memory()

        # Build agent — no response_format to avoid tool_choice conflict
        # with providers that don't support it (e.g. DeepSeek thinking mode).
        # Structured output (answerable / unanswerable) is extracted from the
        # agent's final text message via XML tags; sources are injected from
        # source_pool in post-processing.
        self._agent = create_agent(
            model=llm,
            tools=[upsert_tool, search_tool, write_tool, read_tool],
            system_prompt=load_static_prompt(),
            state_schema=KnowFlowAgentState,
            context_schema=AgenticRAGContext,
            middleware=[
                inject_draft_memory,
                guard_invalid_tool_calls,
                guard_final_xml,
            ],
        )

    async def ask(self, question: str) -> FinalAnswer:
        """Run the agentic RAG loop for a single question.

        Returns a FinalAnswer with answerable, unanswerable, and sources.
        Phase 2 side effect: stores knowledge memory if KM is configured
        and source_pool >= min_chunk_count.
        """
        # Phase 2: query knowledge memory before the run
        knowledge_memories = None
        if self._knowledge_memory:
            knowledge_memories = self._knowledge_memory.query(
                question,
                top_k=self._config.knowledge_memory.memory_top_k,
            )

        # Run agent — remaining_searches initialised from config.max_rounds
        result = await self._agent.ainvoke(
            {
                "messages": [HumanMessage(content=f"<user_question>{question}</user_question>")],
                "remaining_searches": self._config.max_rounds,
                "answer_slots": {},
                "source_pool": [],
                "marker_to_chunk_id": {},
                "next_marker_index": 0,
                "final_memory_read": False,
                "final_xml_retry_count": 0,
                "write_rejections": WriteRejections().model_dump(),
                "early_final_blocked": False,
            },
            context={
                "question": question,
                "knowledge_memories": knowledge_memories,
            },
        )

        # ainvoke returns the final graph state dict directly
        state: dict = result if isinstance(result, dict) else {}

        messages: list = list(result.get("messages", []))
        # Extract answerable / unanswerable from the agent's final text output.
        # The system prompt instructs the LLM to wrap them in XML tags.
        structured_final = self._has_structured_final_message(messages)
        final_answer = self._parse_final_message(messages)
        synthesized_final = await self._synthesize_final_answer(question, state)
        if synthesized_final is not None:
            final_message, final_answer = synthesized_final
            messages.append(final_message)
            structured_final = self._has_structured_final_message([final_message])

        # Include the clean synthesis call in the request-level cache summary.
        self._log_cache_summary(messages)
        early_final_blocked = self._apply_final_health_check(
            final_answer,
            state,
            structured_final=structured_final,
        )
        if early_final_blocked:
            state["early_final_blocked"] = True

        # Inject sources from source_pool into FinalAnswer.
        # sources: list[str] for evaluation (backward-compatible)
        # citations: list[dict] with structured metadata for frontend display
        source_pool: list[dict] = list(state.get("source_pool", []))
        if source_pool:
            final_answer.sources = [item.get("content", "") for item in source_pool]
            final_answer.citations = [
                {
                    "doc_id": item.get("chunk_id", ""),
                    "title": item.get("title", ""),
                    "source_path": item.get("source_path", ""),
                    "quote": item.get("content", ""),
                }
                for item in source_pool
            ]

        # Phase 2: precipitation check
        if (
            self._knowledge_memory
            and state
            and not early_final_blocked
            and len(state.get("source_pool", []))
            >= self._config.knowledge_memory.min_chunk_count
        ):
            self._knowledge_memory.store(
                question=question,
                answerable=final_answer.answerable,
                unanswerable=final_answer.unanswerable,
                sources=final_answer.sources,
                chunk_ids=[item.get("chunk_id", "") for item in source_pool],
            )

        return final_answer

    # ------------------------------------------------------------------
    # Cache stats
    # ------------------------------------------------------------------

    @property
    def last_cache_stats(self) -> dict | None:
        """Per-request cache hit stats from the last ask() call."""
        return self._last_cache_stats

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _pending_required_slots(state: dict) -> list[str]:
        slots = dict(state.get("answer_slots", {}) or {})
        return [
            slot_id
            for slot_id, slot in slots.items()
            if slot.get("required", True) and slot.get("status") == "pending"
        ]

    def _apply_final_health_check(
        self,
        final_answer: FinalAnswer,
        state: dict,
        *,
        structured_final: bool,
    ) -> bool:
        pending = self._pending_required_slots(state)
        final_memory_read = bool(state.get("final_memory_read", False))
        if not pending and final_memory_read and structured_final:
            return False

        missing_parts: list[str] = []
        if pending:
            missing_parts.append(
                "以下 required slot 尚未找到足够证据: " + ", ".join(pending)
            )
        if not final_memory_read:
            missing_parts.append("final 前未读取 final slot memory")
        if not structured_final:
            missing_parts.append("final answer XML tags missing")

        final_answer.unanswerable = (
            (final_answer.unanswerable + "\n") if final_answer.unanswerable else ""
        ) + "\n".join(missing_parts)
        return True

    async def _synthesize_final_answer(
        self, question: str, state: dict
    ) -> tuple[object, FinalAnswer] | None:
        """Regenerate a healthy final from only the question and final slot memory."""
        if self._pending_required_slots(state) or not state.get("final_memory_read"):
            return None

        try:
            message = await self._llm.ainvoke(
                [
                    SystemMessage(content=get_final_synthesis_prompt()),
                    HumanMessage(
                        content=format_final_synthesis_input(
                            question, state.get("answer_slots", {})
                        )
                    ),
                ]
            )
        except Exception:
            return None

        if not self._has_structured_final_message([message]):
            return None
        return message, self._parse_final_message([message])

    def _log_cache_summary(self, messages: list) -> None:
        """Aggregate usage_metadata across all AIMessages and print one cache summary."""
        total_calls = 0
        total_input = 0
        total_cached = 0
        total_output = 0

        for msg in messages:
            usage = getattr(msg, "usage_metadata", None)
            if not usage:
                continue
            total_calls += 1
            inp = usage.get("input_tokens", 0)
            out = usage.get("output_tokens", 0)
            details = usage.get("input_token_details", {}) or {}
            cached = details.get("cache_read", 0)

            total_input += inp
            total_cached += cached
            total_output += out

        if total_calls == 0:
            self._last_cache_stats = None
            return

        cache_hit_rate = (
            total_cached / total_input * 100 if total_input > 0 else 0
        )
        print(
            f"[cache] summary: calls={total_calls} "
            f"total_input={total_input} total_cached={total_cached} "
            f"total_output={total_output} cache_hit_rate={cache_hit_rate:.1f}%"
        )

        self._last_cache_stats = {
            "calls": total_calls,
            "input_tokens": total_input,
            "cached_tokens": total_cached,
            "output_tokens": total_output,
            "cache_hit_rate": cache_hit_rate,
        }

    @staticmethod
    def _parse_final_message(messages: list) -> FinalAnswer:
        """Extract FinalAnswer from the agent's last AI message text.

        Expects the system-prompt-instructed XML tags ``<answerable>`` and
        ``<unanswerable>`` in the message content.  Falls back to using the
        entire content as ``answerable`` when no tags are found.
        """
        # Walk backwards to find the last meaningful AI message
        for msg in reversed(messages):
            content = getattr(msg, "content", None)
            msg_type = getattr(msg, "type", None)

            if not isinstance(content, str):
                continue
            if not content.strip():
                continue
            if msg_type not in (None, "ai"):
                continue

            m_answerable = _ANSWERABLE_RE.search(content)
            m_unanswerable = _UNANSWERABLE_RE.search(content)

            answerable = m_answerable.group(1).strip() if m_answerable else ""
            unanswerable = m_unanswerable.group(1).strip() if m_unanswerable else None

            if answerable or unanswerable is not None:
                return FinalAnswer(
                    answerable=answerable,
                    unanswerable=unanswerable,
                )

            # No tags found — treat the whole content as answerable
            return FinalAnswer(answerable=content.strip())

        return FinalAnswer(answerable="知识库无法回答此问题")

    @staticmethod
    def _has_structured_final_message(messages: list) -> bool:
        """Return whether the last meaningful AI message has final XML tags."""
        for msg in reversed(messages):
            content = getattr(msg, "content", None)
            msg_type = getattr(msg, "type", None)
            if not isinstance(content, str) or not content.strip():
                continue
            if msg_type not in (None, "ai"):
                continue
            return bool(
                _ANSWERABLE_RE.search(content)
                or _UNANSWERABLE_RE.search(content)
            )
        return False
