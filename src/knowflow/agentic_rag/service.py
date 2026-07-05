import os
import re

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage

from knowflow.agentic_rag.knowledge_memory import KnowledgeMemoryService
from knowflow.agentic_rag.middleware import inject_draft_memory
from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState
from knowflow.agentic_rag.prompts import load_static_prompt
from knowflow.agentic_rag.tools import make_search_knowledge_base, make_write_answer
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
    - search_knowledge_base: concurrent chunk retrieval with marker system
    - write_answer: record findings, resolve marker→chunk_id, update source_pool
    - @dynamic_prompt middleware: inject draft memory + knowledge memory + exit prompt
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
        )

        # Build tools
        search_tool = make_search_knowledge_base(
            retrieval_service=retrieval_service,
            dedup_llm=self._dedup_llm,
            retriever_config=retriever_config,
            query_rewriter=query_rewriter,
            top_n=config.top_n,
        )
        write_tool = make_write_answer()

        # Build agent — no response_format to avoid tool_choice conflict
        # with providers that don't support it (e.g. DeepSeek thinking mode).
        # Structured output (answerable / unanswerable) is extracted from the
        # agent's final text message via XML tags; sources are injected from
        # source_pool in post-processing.
        self._agent = create_agent(
            model=llm,
            tools=[search_tool, write_tool],
            system_prompt=load_static_prompt(),
            state_schema=KnowFlowAgentState,
            middleware=[inject_draft_memory],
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
            },
            context={
                "question": question,
                "knowledge_memories": knowledge_memories,
            },
        )

        # ainvoke returns the final graph state dict directly
        state: dict = result if isinstance(result, dict) else {}

        # --- 缓存命中汇总 ---
        self._log_cache_summary(result.get("messages", []))

        # Extract answerable / unanswerable from the agent's final text output.
        # The system prompt instructs the LLM to wrap them in XML tags.
        final_answer = self._parse_final_message(result.get("messages", []))

        # Inject sources from source_pool into FinalAnswer.
        # sources: list[str] for evaluation (backward-compatible)
        # citations: list[dict] with structured metadata for frontend display
        source_pool: list[dict] = list(state.get("source_pool", []))
        if source_pool:
            final_answer.sources = [item["content"] for item in source_pool]
            final_answer.citations = [
                {
                    "doc_id": item["chunk_id"],
                    "title": item["title"],
                    "source_path": item.get("source_path", ""),
                    "quote": item["content"],
                }
                for item in source_pool
            ]

        # Phase 2: precipitation check
        if (
            self._knowledge_memory
            and state
            and len(state.get("source_pool", []))
            >= self._config.knowledge_memory.min_chunk_count
        ):
            self._knowledge_memory.store(
                question=question,
                answerable=final_answer.answerable,
                unanswerable=final_answer.unanswerable,
                sources=final_answer.sources,
                chunk_ids=[item["chunk_id"] for item in source_pool],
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

    def _log_cache_summary(self, messages: list) -> None:
        """Aggregate usage_metadata across all AIMessages, print per-call + summary cache stats."""
        total_calls = 0
        total_input = 0
        total_cached = 0
        total_output = 0
        call_num = 0

        for msg in messages:
            usage = getattr(msg, "usage_metadata", None)
            if not usage:
                continue
            total_calls += 1
            call_num += 1
            inp = usage.get("input_tokens", 0)
            out = usage.get("output_tokens", 0)
            details = usage.get("input_token_details", {}) or {}
            cached = details.get("cache_read", 0)

            total_input += inp
            total_cached += cached
            total_output += out

            # Per-call log
            call_pct = cached / inp * 100 if inp > 0 else 0
            print(
                f"[cache] call#{call_num}: "
                f"in={inp} cached={cached} out={out} "
                f"({call_pct:.0f}% hit)"
            )

        if total_calls == 0:
            self._last_cache_stats = None
            return

        cache_hit_rate = (
            total_cached / total_input * 100 if total_input > 0 else 0
        )
        print(
            f"[cache] summary: {total_calls} calls | "
            f"tokens in={total_input} cached={total_cached} out={total_output} "
            f"({cache_hit_rate:.0f}%)"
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
            if not isinstance(content, str) or not content.strip():
                continue
            if getattr(msg, "type", None) not in (None, "ai"):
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
