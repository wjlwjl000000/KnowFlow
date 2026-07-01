import os

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage

from knowflow.agentic_rag.knowledge_memory import KnowledgeMemoryService
from knowflow.agentic_rag.middleware import inject_draft_memory
from knowflow.agentic_rag.models import FinalAnswer, KnowFlowAgentState
from knowflow.agentic_rag.prompts import load_static_prompt
from knowflow.agentic_rag.tools import make_search_knowledge_base, make_write_answer
from knowflow.config import AgenticRAGConfig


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
        knowledge_memory: "KnowledgeMemoryService | None" = None,
    ) -> None:
        self._config = config
        self._llm = llm
        self._retrieval_service = retrieval_service
        self._retriever_config = retriever_config
        self._knowledge_memory = knowledge_memory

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
        )
        write_tool = make_write_answer()

        # Build agent
        self._agent = create_agent(
            model=llm,
            tools=[search_tool, write_tool],
            system_prompt=load_static_prompt(),
            state_schema=KnowFlowAgentState,
            middleware=[inject_draft_memory],
            response_format=FinalAnswer,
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
                "messages": [HumanMessage(content=question)],
                "remaining_searches": self._config.max_rounds,
            },
            context={
                "question": question,
                "knowledge_memories": knowledge_memories,
            },
        )

        # Extract structured response
        final_answer: FinalAnswer = result["structured_response"]
        state: KnowFlowAgentState = result.get("state")

        # Inject sources from source_pool into FinalAnswer
        source_pool: list[dict] = list(state.get("source_pool", [])) if state else []
        if source_pool:
            final_answer.sources = [item["content"] for item in source_pool]

        # Phase 2: precipitation check
        if (
            self._knowledge_memory
            and state is not None
            and len(state.get("source_pool", []))
            >= self._config.knowledge_memory.min_chunk_count
        ):
            self._knowledge_memory.store(
                question=question,
                answerable=final_answer.answerable,
                unanswerable=final_answer.unanswerable,
                sources=final_answer.sources,
                chunk_ids=[item["chunk_id"] for item in state.get("source_pool", [])],
            )

        return final_answer
