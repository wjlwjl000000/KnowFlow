"""KnowFlow FastAPI application entry point."""

from fastapi import FastAPI
from knowflow.config import load_dotenv_once

load_dotenv_once()

from knowflow.ask.api import router as ask_router


def create_app() -> FastAPI:
    """Build the FastAPI application with all routers registered."""
    app = FastAPI(title="KnowFlow")
    app.include_router(ask_router)
    return app


app = create_app()
