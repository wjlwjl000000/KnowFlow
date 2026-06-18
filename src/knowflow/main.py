"""KnowFlow FastAPI application entry point."""

import logging
import warnings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
warnings.filterwarnings("ignore", message=".*pkg_resources is deprecated.*")
# Keep third-party loggers quiet unless they error
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("openai").setLevel(logging.WARNING)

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

    # Phoenix tracing (optional — degrades gracefully if unreachable)
    phoenix = _init_phoenix(cfg)

    # Runtime RAG service (shared factory)
    from knowflow.runtime.service import build_runtime_rag
    runtime_rag = build_runtime_rag(cfg)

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
