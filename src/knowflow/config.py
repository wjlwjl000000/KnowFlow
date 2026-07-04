import os
from math import isclose
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnowledgeBaseConfig(ConfigModel):
    root: str
    registry: str
    documents_dir: str
    dataset: str


class ParserConfig(ConfigModel):
    type: Literal["sentence_splitter", "markdown"]
    chunk_size: int = Field(gt=0)
    overlap: int = Field(ge=0)
    min_chunk_size: int = Field(gt=0, default=150)
    header_path_separator: str = Field(default=" > ")


class EmbeddingConfig(ConfigModel):
    provider: str
    model: str
    batch_size: int | None = None


class HybridConfig(ConfigModel):
    dense_weight: float
    sparse_weight: float


class RetrieverConfig(ConfigModel):
    strategy: Literal["vector", "bm25", "hybrid_rrf", "hybrid_weighted"]
    top_k: int = Field(gt=0)
    hybrid: HybridConfig | None = None


class ContextConfig(ConfigModel):
    top_n: int = Field(gt=0)


class ResponseConfig(ConfigModel):
    partial_evidence_top_n: int = Field(gt=0)


class LLMConfig(ConfigModel):
    provider: str
    model: str
    prompt_id: str
    context_window: int = Field(gt=0)


class QueryRewriterConfig(ConfigModel):
    enabled: bool = False
    provider: str = "openai"
    model: str = "gemini-2.5-flash"


class RerankerConfig(ConfigModel):
    enabled: bool = True
    model_path: str = "E:/E/projects/models/model"



class KnowledgeMemoryConfig(ConfigModel):
    """Configuration for the long-term knowledge memory store."""

    enabled: bool = True
    similarity_threshold: float = Field(default=0.85, gt=0.0, le=1.0)
    memory_top_k: int = Field(default=3, ge=1, le=10)
    min_chunk_count: int = Field(default=2, ge=1)


class AgenticModelConfig(ConfigModel):
    """Lightweight model config for the agentic RAG agent (no prompt_id needed)."""

    provider: str
    model: str


class AgenticRAGConfig(ConfigModel):
    """Configuration for the agentic RAG pipeline."""

    enabled: bool = True
    max_rounds: int = Field(default=3, ge=1, le=10)
    top_n: int = Field(default=3, ge=1, le=20)
    model: AgenticModelConfig
    knowledge_memory: KnowledgeMemoryConfig = Field(
        default_factory=KnowledgeMemoryConfig
    )


class PhoenixConfig(ConfigModel):
    endpoint: str
    project_name: str


class RagasConfig(ConfigModel):
    metrics: list[str]


class EvaluationConfig(ConfigModel):
    """Per-mode evaluator set configuration for Phoenix experiments."""

    evaluator_sets: dict[str, list[str]]


class ServerConfig(ConfigModel):
    """API server URL — local dev 直连 FastAPI，Docker 经 Gateway."""

    api_url: str = "http://localhost:8000"


class RuntimeConfig(ConfigModel):
    server: ServerConfig = Field(default_factory=ServerConfig)
    knowledge_base: KnowledgeBaseConfig
    parser: ParserConfig
    embedding: EmbeddingConfig
    retriever: RetrieverConfig
    context: ContextConfig
    response: ResponseConfig
    llm: LLMConfig
    query_rewriter: QueryRewriterConfig = Field(default_factory=QueryRewriterConfig)
    reranker: RerankerConfig = Field(default_factory=RerankerConfig)
    agentic_rag: AgenticRAGConfig | None = None
    phoenix: PhoenixConfig
    ragas: RagasConfig
    evaluation: EvaluationConfig

    @model_validator(mode="after")
    def validate_relationships(self) -> "RuntimeConfig":
        if self.response.partial_evidence_top_n > self.context.top_n:
            raise ValueError("partial_evidence_top_n must not exceed context.top_n")
        if self.retriever.strategy == "hybrid_weighted":
            if not self.retriever.hybrid:
                raise ValueError("hybrid_weighted requires hybrid weights")
            if not (
                0 <= self.retriever.hybrid.dense_weight <= 1
                and 0 <= self.retriever.hybrid.sparse_weight <= 1
            ):
                raise ValueError("hybrid weights must be between 0 and 1")
            if not isclose(
                self.retriever.hybrid.dense_weight
                + self.retriever.hybrid.sparse_weight,
                1.0,
                rel_tol=0.0,
                abs_tol=1e-9,
            ):
                raise ValueError("hybrid weights must sum to 1.0")
        return self


def load_runtime_config(path: str | Path) -> RuntimeConfig:
    with Path(path).open(encoding="utf-8") as config_file:
        raw_config = yaml.safe_load(config_file)
    return RuntimeConfig.model_validate(raw_config)


#: Mapping from config provider name to (api_key_env, base_url_env) env var names.
_PROVIDER_ENV_MAP: dict[str, tuple[str, str]] = {
    "google": ("GOOGLE_API_KEY", "GOOGLE_BASE_URL"),
    "zhipuai": ("ZHIPUAI_EMBEDDINGS_API_KEY", "ZHIPUAI_EMBEDDINGS_BASE_URL"),
    "openai": ("CHATGPT_API_KEY", "CHATGPT_BASE_URL"),
}


def resolve_llm_env(llm_config: LLMConfig) -> tuple[str, str]:
    """Return ``(api_key, base_url)`` for *llm_config.provider* from env vars."""
    prefix = llm_config.provider
    api_key_env: str
    base_url_env: str
    if prefix == "google":
        api_key_env, base_url_env = "GOOGLE_API_KEY", "GOOGLE_BASE_URL"
    elif prefix == "openai":
        api_key_env, base_url_env = "CHATGPT_API_KEY", "CHATGPT_BASE_URL"
    else:
        api_key_env = f"{prefix.upper()}_API_KEY"
        base_url_env = f"{prefix.upper()}_BASE_URL"
    api_key = os.environ.get(api_key_env, "")
    base_url = os.environ.get(base_url_env, "")
    return api_key, base_url


def resolve_embedding_env(embedding_config: EmbeddingConfig) -> tuple[str, str]:
    """Return ``(api_key, base_url)`` for *embedding_config.provider* from env vars."""
    prefix = embedding_config.provider
    if prefix == "zhipuai":
        api_key_env = "ZHIPUAI_EMBEDDINGS_API_KEY"
        base_url_env = "ZHIPUAI_EMBEDDINGS_BASE_URL"
    elif prefix == "openai":
        api_key_env, base_url_env = "OPENAI_API_KEY", "OPENAI_BASE_URL"
    else:
        api_key_env = f"{prefix.upper()}_API_KEY"
        base_url_env = f"{prefix.upper()}_BASE_URL"
    api_key = os.environ.get(api_key_env, "")
    base_url = os.environ.get(base_url_env, "")
    return api_key, base_url


def load_dotenv_once() -> None:
    """Load .env file from the current working directory (idempotent)."""
    load_dotenv()
