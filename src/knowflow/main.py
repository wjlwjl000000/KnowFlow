"""KnowFlow FastAPI application entry point."""

import os
import warnings
warnings.filterwarnings("ignore", message=".*pkg_resources is deprecated.*")
warnings.filterwarnings("ignore", category=FutureWarning, module="google.api_core")
# LangGraph ToolRuntime 创建时泛型参数 ContextT default=None，
# 导致 Pydantic serializer 期望 None 但收到实际 context 值。
# OpenInference tracing 序列化时触发此 warning，不影响功能。
warnings.filterwarnings("ignore", message=r"Pydantic serializer warnings:")

from pathlib import Path

from fastapi import FastAPI

from knowflow.config import (
    load_dotenv_once,
    load_runtime_config,
)

load_dotenv_once()

from knowflow.ask.api import router as ask_router
from knowflow.ask.repository import AskRepository
from knowflow.ask.service import AskService




def _init_phoenix(cfg):
    """Set up Phoenix OpenTelemetry tracing. Returns PhoenixIntegration or None."""
    try:
        from phoenix.otel import register

        tracer_provider = register(
            endpoint=cfg.phoenix.endpoint.rstrip("/") + "/v1/traces",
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

    # Health check endpoint（Docker healthcheck 依赖）
    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    app.include_router(ask_router)

    # ------------------------------------------------------------------
    # Dependency assembly
    # ------------------------------------------------------------------
    config_path = os.environ.get("CONFIG_PATH", "configs/config.yaml")
    cfg = load_runtime_config(config_path)
    kb_root = Path(cfg.knowledge_base.root)
    persist_dir = kb_root / ".index"

    # Phoenix tracing (optional — degrades gracefully if unreachable)
    phoenix = _init_phoenix(cfg)

    # Runtime RAG service (shared factory)
    from knowflow.runtime.service import build_runtime_rag
    runtime_rag = build_runtime_rag(cfg)

    # Agentic RAG service (optional — built when config has agentic_rag.enabled)
    agentic_rag = None
    if cfg.agentic_rag is not None and cfg.agentic_rag.enabled:
        from knowflow.agentic_rag.service import AgenticRAGService
        from langchain_openai import ChatOpenAI

        provider = cfg.agentic_rag.model.provider
        api_key = os.environ.get(f"{provider.upper()}_API_KEY", "")
        base_url = os.environ.get(f"{provider.upper()}_BASE_URL", "")

        agent_llm = ChatOpenAI(
            model=cfg.agentic_rag.model.model,
            api_key=api_key,
            base_url=base_url,
            temperature=0,
        )

        # Query rewriter for BM25/keyword channel in dual-path retrieval
        from knowflow.retrieval.service import QueryRewriter
        query_rewriter = QueryRewriter(cfg.query_rewriter) if cfg.query_rewriter.enabled else None

        agentic_rag = AgenticRAGService(
            retrieval_service=runtime_rag._retrieval,
            llm=agent_llm,
            config=cfg.agentic_rag,
            retriever_config=cfg.retriever,
            query_rewriter=query_rewriter,
        )

    # Ask repository (SQLite)
    repo = AskRepository(db_path=str(persist_dir / "ask.db"))

    # Ask service
    ask_service = AskService(
        repo=repo,
        runtime_rag=runtime_rag,
        agentic_rag=agentic_rag,
        phoenix=phoenix,
    )
    app.state.ask_service = ask_service

    return app


app = create_app()
