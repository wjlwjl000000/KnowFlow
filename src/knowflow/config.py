from math import isclose
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnowledgeBaseConfig(ConfigModel):
    root: str
    registry: str
    documents_dir: str
    dataset: str


class ParserConfig(ConfigModel):
    type: Literal["sentence_splitter"]
    chunk_size: int = Field(gt=0)
    overlap: int = Field(ge=0)


class EmbeddingConfig(ConfigModel):
    provider: str
    model: str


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


class PhoenixConfig(ConfigModel):
    endpoint: str
    project_name: str


class RagasConfig(ConfigModel):
    metrics: list[str]


class RuntimeConfig(ConfigModel):
    knowledge_base: KnowledgeBaseConfig
    parser: ParserConfig
    embedding: EmbeddingConfig
    retriever: RetrieverConfig
    context: ContextConfig
    response: ResponseConfig
    llm: LLMConfig
    phoenix: PhoenixConfig
    ragas: RagasConfig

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
