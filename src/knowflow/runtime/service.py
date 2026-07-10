"""RuntimeRAGService: end-to-end ask() flow with retry logic.

Orchestrates retrieval, context-window guard, LLM call with structured
output, response validation, retry with error feedback, and assembly of
the canonical RuntimeResult.
"""

from __future__ import annotations

import time
from pathlib import Path

import yaml
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from knowflow.config import RuntimeConfig, resolve_llm_env
from knowflow.contracts.retrieval import CandidateNode
from knowflow.contracts.runtime import PARTIAL_PREFIX, Citation, RuntimeResult
from knowflow.retrieval.service import QueryRewriter, RetrievalService
from knowflow.runtime.models import LLMAnswerDecision
from knowflow.runtime.prompt import build_messages

#: Maximum number of LLM retries after the initial failed call.
MAX_RETRIES = 2

#: Location of prompt files relative to the project root.
_PROMPTS_DIR = Path("configs/prompts")
_PROMPTS_YAML = _PROMPTS_DIR / "prompts.yaml"


class RuntimeRAGService:
    """End-to-end RAG ask service.

    Retrieves contexts, validates the context window, calls the LLM with
    structured output, validates the response, retries on invalid output
    (max 2 retries with error feedback), and assembles a RuntimeResult.
    """

    def __init__(
        self,
        retrieval_service: RetrievalService,
        config: RuntimeConfig,
        *,
        system_prompt: str | None = None,
        llm=None,
        rewriter: QueryRewriter | None = None,
    ) -> None:
        self._retrieval = retrieval_service
        self._config = config
        self._rewriter = rewriter
        self._system_prompt: str = (
            system_prompt
            if system_prompt is not None
            else _load_system_prompt(config.llm.prompt_id)
        )
        self.llm = llm if llm is not None else _build_llm(config)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def ask(self, question: str) -> RuntimeResult:
        """Ask a question and return a validated RuntimeResult (sync).

        Uses synchronous retrieval without query rewriting.  For async
        retrieval with rewriting, use ``ask_async()``.
        """
        t_start = time.perf_counter()

        # 1. Retrieve (sync — no query rewriting)
        candidates = self._retrieval.retrieve(
            query=question, config=self._config.retriever
        )
        selected_context = candidates[: self._config.context.top_n]

        # 2. No contexts -> no_evidence immediately
        if not selected_context:
            return self._no_evidence_result()

        # 3. Context window guard
        estimated_tokens = self._estimate_tokens(question, selected_context)
        if estimated_tokens > self._config.llm.context_window:
            raise ValueError(
                f"Context too long: estimated {estimated_tokens} tokens "
                f"exceeds llm.context_window {self._config.llm.context_window}"
            )

        # 4. LLM call with retry
        decision: LLMAnswerDecision | None = None
        error_feedback: str | None = None

        for attempt in range(MAX_RETRIES + 1):  # 1 initial + 2 retries
            system_prompt, human_prompt = build_messages(
                self._system_prompt,
                question,
                selected_context,
                error_feedback,
            )
            raw_decision = self.llm.invoke([
                SystemMessage(content=system_prompt),
                HumanMessage(content=human_prompt),
            ])

            # Validate the structured output
            validation_error = _validate_decision(raw_decision, selected_context)
            if validation_error is None:
                decision = raw_decision
                break

            error_feedback = validation_error
        else:
            raise RuntimeError(
                f"Max LLM retries ({MAX_RETRIES}) exceeded without valid output"
            )

        # 5. Assemble result
        result = _assemble_result(
            decision=decision,
            selected_context=selected_context,
            config=self._config,
        )

        latency_ms = int((time.perf_counter() - t_start) * 1000)
        # Replace mutable result with latency baked in
        return RuntimeResult(
            response_type=result.response_type,
            answer=result.answer,
            citations=result.citations,
            selected_context=result.selected_context,
            total_tokens=estimated_tokens,
            latency_ms=latency_ms,
        )

    async def ask_async(self, question: str) -> RuntimeResult:
        """Ask a question and return a validated RuntimeResult (async).

        Uses async dual-path retrieval with optional query rewriting.
        The LLM generation remains synchronous (``invoke()``) since
        ``ChatOpenAI.with_structured_output()`` does not expose ``ainvoke``.
        """
        t_start = time.perf_counter()

        # 1. Retrieve (async — optional query rewriting + dual-path)
        candidates = await self._retrieval.retrieve_async(
            query=question,
            config=self._config.retriever,
            rewriter=self._rewriter,
        )
        selected_context = candidates[: self._config.context.top_n]

        # 2-5: Same logic as ask() — LLM call with retry
        if not selected_context:
            return self._no_evidence_result()

        estimated_tokens = self._estimate_tokens(question, selected_context)
        if estimated_tokens > self._config.llm.context_window:
            raise ValueError(
                f"Context too long: estimated {estimated_tokens} tokens "
                f"exceeds llm.context_window {self._config.llm.context_window}"
            )

        decision: LLMAnswerDecision | None = None
        error_feedback: str | None = None

        for attempt in range(MAX_RETRIES + 1):
            system_prompt, human_prompt = build_messages(
                self._system_prompt,
                question,
                selected_context,
                error_feedback,
            )
            raw_decision = self.llm.invoke([
                SystemMessage(content=system_prompt),
                HumanMessage(content=human_prompt),
            ])

            validation_error = _validate_decision(raw_decision, selected_context)
            if validation_error is None:
                decision = raw_decision
                break

            error_feedback = validation_error
        else:
            raise RuntimeError(
                f"Max LLM retries ({MAX_RETRIES}) exceeded without valid output"
            )

        result = _assemble_result(
            decision=decision,
            selected_context=selected_context,
            config=self._config,
        )

        latency_ms = int((time.perf_counter() - t_start) * 1000)
        return RuntimeResult(
            response_type=result.response_type,
            answer=result.answer,
            citations=result.citations,
            selected_context=result.selected_context,
            total_tokens=estimated_tokens,
            latency_ms=latency_ms,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _estimate_tokens(
        self, question: str, contexts: list[CandidateNode]
    ) -> int:
        """Rough token-count estimate for the context-window guard.

        Uses a character-to-token ratio suitable for mixed Chinese/English text
        plus a small fixed overhead per context (XML tags).
        """
        total_chars = len(self._system_prompt) + len(question)
        for ctx in contexts:
            total_chars += len(ctx.content)
        # ~80 chars of XML tag overhead per context
        total_chars += len(contexts) * 80
        # Rough ratio: 1 token per 3 chars for mixed text
        return total_chars // 3

    def _no_evidence_result(self) -> RuntimeResult:
        return RuntimeResult(
            response_type="no_evidence",
            answer="",
            citations=[],
            selected_context=[],
            total_tokens=0,
            latency_ms=0,
        )


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------


def _load_system_prompt(prompt_id: str) -> str:
    """Read the system prompt for *prompt_id* from configs/prompts/."""
    with open(_PROMPTS_YAML, encoding="utf-8") as f:
        mapping = yaml.safe_load(f)
    filename: str = mapping[prompt_id]
    prompt_path = _PROMPTS_DIR / filename
    return prompt_path.read_text(encoding="utf-8")


def _build_llm(config: RuntimeConfig):
    """Create a LangChain ChatOpenAI instance with structured output.

    Resolves api_key and base_url from environment variables based on
    ``config.llm.provider``.
    """
    api_key, base_url = resolve_llm_env(config.llm)
    extra: dict[str, str] = {}
    if api_key:
        extra["openai_api_key"] = api_key
    if base_url:
        extra["openai_api_base"] = base_url
    llm = ChatOpenAI(model=config.llm.model, temperature=0, **extra)
    return llm.with_structured_output(LLMAnswerDecision)


def _validate_decision(
    decision: LLMAnswerDecision,
    selected_context: list[CandidateNode],
) -> str | None:
    """Validate LLMAnswerDecision against the spec rules.

    Returns None if valid, or an error description string if invalid.
    """
    if decision.response_type == "grounded_answer":
        if not decision.answer:
            return "grounded_answer requires a non-empty answer"
        if not decision.used_context_indices:
            return "grounded_answer requires non-empty used_context_indices"
        for idx in decision.used_context_indices:
            if not (0 <= idx < len(selected_context)):
                return (
                    f"used_context_indices contains invalid index "
                    f"{idx} (valid range: 0-{len(selected_context) - 1})"
                )
        return None

    if decision.response_type == "partial_evidence":
        if decision.answer != "":
            return (
                f"partial_evidence requires empty answer, "
                f"got {decision.answer!r}"
            )
        if decision.used_context_indices:
            return (
                f"partial_evidence requires empty used_context_indices, "
                f"got {decision.used_context_indices}"
            )
        return None

    return f"unknown response_type: {decision.response_type!r}"


# ------------------------------------------------------------------
# Shared factory
# ------------------------------------------------------------------


def build_runtime_rag(config: RuntimeConfig) -> RuntimeRAGService:
    """Build a fully wired RuntimeRAGService from config.

    Single factory shared by the online server (main.py) and offline
    evaluation (run_experiment.py) so pipeline improvements propagate
    to both automatically.
    """
    from pathlib import Path

    kb_root = Path(config.knowledge_base.root)
    persist_dir = kb_root / ".index"

    # Embedding model
    if config.embedding.provider == "local":
        from knowflow.indexing.local_embedding import LocalONNXEmbedding

        embed_model = LocalONNXEmbedding(
            config.embedding.model,
            embed_batch_size=config.embedding.batch_size or 32,
        )
    else:
        from llama_index.embeddings.openai import OpenAIEmbedding

        api_key, base_url = resolve_embedding_env(config.embedding)
        embed_kwargs: dict[str, str] = {}
        if api_key:
            embed_kwargs["api_key"] = api_key
        if base_url:
            embed_kwargs["api_base"] = base_url
        if config.embedding.provider != "openai":
            embed_kwargs["model_name"] = config.embedding.model
            model = "text-embedding-3-small"
        else:
            model = config.embedding.model
        embed_model = OpenAIEmbedding(model=model, embed_batch_size=64, **embed_kwargs)

    # Disable llama-index global LLM
    from llama_index.core import Settings
    Settings.llm = None

    # Vector store
    from llama_index.vector_stores.chroma import ChromaVectorStore
    import chromadb

    chroma_client = chromadb.PersistentClient(path=str(persist_dir / "chroma"))
    chroma_collection = chroma_client.get_collection(name="knowflow_v1")
    vector_store = ChromaVectorStore(chroma_collection=chroma_collection)

    # BM25 loader
    from knowflow.retrieval.bm25_loader import BM25Loader

    bm25_loader = BM25Loader(
        persist_dir=persist_dir / "bm25" / "bm25_index",
        top_k=config.retriever.top_k,
    )

    # Reranker (optional)
    reranker = None
    if config.reranker.enabled:
        from knowflow.retrieval.reranker import OnnxReranker
        reranker = OnnxReranker(config.reranker.model_path)

    # Retrieval service
    retrieval = RetrievalService(
        vector_store=vector_store,
        bm25_loader=bm25_loader,
        embed_model=embed_model,
        reranker=reranker,
    )

    # Query rewriter
    rewriter = QueryRewriter(config.query_rewriter)

    return RuntimeRAGService(
        retrieval_service=retrieval,
        config=config,
        rewriter=rewriter,
    )


def _assemble_result(
    *,
    decision: LLMAnswerDecision,
    selected_context: list[CandidateNode],
    config: RuntimeConfig,
) -> RuntimeResult:
    """Assemble a RuntimeResult from the validated LLM decision and contexts."""
    if decision.response_type == "grounded_answer":
        cited_contexts = [
            selected_context[i] for i in decision.used_context_indices
        ]
        citations = [
            Citation(
                doc_id=ctx.metadata.doc_id,
                title=ctx.metadata.title,
                source_path=ctx.metadata.source_path,
                quote=ctx.content,
            )
            for ctx in cited_contexts
        ]
        return RuntimeResult(
            response_type="grounded_answer",
            answer=decision.answer,
            citations=citations,
            selected_context=selected_context,
            total_tokens=0,
            latency_ms=0,
        )

    # partial_evidence: display first N contexts
    display_n = config.response.partial_evidence_top_n
    display_contexts = selected_context[:display_n]
    citations = [
        Citation(
            doc_id=ctx.metadata.doc_id,
            title=ctx.metadata.title,
            source_path=ctx.metadata.source_path,
            quote=ctx.content,
        )
        for ctx in display_contexts
    ]
    answer = PARTIAL_PREFIX + "\n\n".join(c.quote for c in citations)

    return RuntimeResult(
        response_type="partial_evidence",
        answer=answer,
        citations=citations,
        selected_context=selected_context,
        total_tokens=0,
        latency_ms=0,
    )
