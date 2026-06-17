"""KnowFlow FastAPI application entry point."""

from pathlib import Path

from fastapi import FastAPI

from knowflow.config import (
    load_dotenv_once,
    load_runtime_config,
    resolve_embedding_env,
)

load_dotenv_once()

from knowflow.ask.api import router as ask_router
from knowflow.ask.repository import AskRepository
from knowflow.ask.service import AskService
from knowflow.retrieval.bm25_loader import BM25Loader
from knowflow.retrieval.reranker import OnnxReranker
from knowflow.retrieval.service import QueryRewriter, RetrievalService
from knowflow.runtime.service import RuntimeRAGService


def _init_phoenix(cfg):
    """Set up Phoenix OpenTelemetry tracing. Returns PhoenixIntegration or None."""
    try:
        from phoenix.otel import register

        tracer_provider = register(
            endpoint="http://localhost:6006/v1/traces",
            project_name=cfg.phoenix.project_name,
            auto_instrument=False,
            protocol="http/protobuf",
        )
        from knowflow.observability.phoenix import PhoenixIntegration

        def _trace_url_builder(endpoint: str, _project_name: str, trace_id: str) -> str:
            return f"{endpoint}/redirects/traces/{trace_id}"

        phoenix = PhoenixIntegration(
            endpoint=cfg.phoenix.endpoint,
            project_name=cfg.phoenix.project_name,
            tracer_provider=tracer_provider,
            verified_trace_url_builder=_trace_url_builder,
        )
        phoenix.instrument()
        return phoenix
    except Exception:
        import logging
        logging.getLogger(__name__).warning(
            "Phoenix tracing unavailable — continuing without instrumentation"
        )
        return None


def create_app() -> FastAPI:
    """Build the FastAPI application with all routers and services wired."""
    app = FastAPI(title="KnowFlow")
    app.include_router(ask_router)

    # ------------------------------------------------------------------
    # Dependency assembly
    # ------------------------------------------------------------------
    cfg = load_runtime_config("configs/config.yaml")
    kb_root = Path(cfg.knowledge_base.root)
    persist_dir = kb_root / ".index"

    # Embedding model
    if cfg.embedding.provider == "local":
        from knowflow.indexing.local_embedding import LocalONNXEmbedding

        embed_model = LocalONNXEmbedding(
            cfg.embedding.model,
            embed_batch_size=cfg.embedding.batch_size or 32,
        )
    else:
        from llama_index.embeddings.openai import OpenAIEmbedding

        api_key, base_url = resolve_embedding_env(cfg.embedding)
        embed_kwargs: dict[str, str] = {}
        if api_key:
            embed_kwargs["api_key"] = api_key
        if base_url:
            embed_kwargs["api_base"] = base_url
        if cfg.embedding.provider != "openai":
            embed_kwargs["model_name"] = cfg.embedding.model
            model = "text-embedding-3-small"
        else:
            model = cfg.embedding.model
        embed_model = OpenAIEmbedding(model=model, embed_batch_size=64, **embed_kwargs)

    # Vector store
    from llama_index.vector_stores.chroma import ChromaVectorStore
    import chromadb

    # Disable llama-index global LLM — we use LangChain ChatOpenAI directly.
    from llama_index.core import Settings
    Settings.llm = None

    # Phoenix tracing (optional — degrades gracefully if unreachable)
    phoenix = _init_phoenix(cfg)

    chroma_client = chromadb.PersistentClient(
        path=str(persist_dir / "chroma"),
    )
    chroma_collection = chroma_client.get_collection(name="knowflow_v1")
    vector_store = ChromaVectorStore(
        chroma_collection=chroma_collection,
    )

    # BM25 loader
    bm25_loader = BM25Loader(
        persist_dir=persist_dir / "bm25" / "bm25_index",
        top_k=cfg.retriever.top_k,
    )

    # Reranker (optional — disabled when reranker.enabled: false)
    reranker = None
    if cfg.reranker.enabled:
        reranker = OnnxReranker(cfg.reranker.model_path)

    # Retrieval service
    retrieval_service = RetrievalService(
        vector_store=vector_store,
        bm25_loader=bm25_loader,
        embed_model=embed_model,
        reranker=reranker,
    )

    # Query rewriter (optional — disabled when query_rewriter.enabled: false)
    rewriter = QueryRewriter(cfg.query_rewriter)

    # Runtime RAG service
    runtime_rag = RuntimeRAGService(
        retrieval_service=retrieval_service,
        config=cfg,
        rewriter=rewriter,
    )

    # Ask repository (SQLite)
    repo = AskRepository(db_path=str(persist_dir / "ask.db"))

    # Ask service
    ask_service = AskService(
        repo=repo,
        runtime_rag=runtime_rag,
        phoenix=phoenix,
    )
    app.state.ask_service = ask_service

    return app


app = create_app()
