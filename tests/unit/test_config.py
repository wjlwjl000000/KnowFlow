from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from knowflow.config import load_runtime_config


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "configs" / "config.yaml"

BASE_CONFIG = {
    "knowledge_base": {
        "root": "knowledge_base",
        "registry": "documents.json",
        "documents_dir": "documents",
        "dataset": "ragas_dataset.csv",
    },
    "parser": {"type": "sentence_splitter", "chunk_size": 512, "overlap": 80},
    "embedding": {"provider": "openai", "model": "text-embedding-3-small"},
    "retriever": {
        "strategy": "hybrid_rrf",
        "top_k": 16,
        "hybrid": {"dense_weight": 0.7, "sparse_weight": 0.3},
    },
    "context": {"top_n": 8},
    "response": {"partial_evidence_top_n": 3},
    "llm": {
        "provider": "openai",
        "model": "gpt-4.1-mini",
        "prompt_id": "answer_v1",
        "context_window": 128000,
    },
    "phoenix": {"endpoint": "http://localhost:6006", "project_name": "knowflow-v1"},
    "ragas": {
        "metrics": [
            "faithfulness",
            "answer_relevancy",
            "context_precision",
            "context_recall",
        ]
    },
    "evaluation": {
        "evaluator_sets": {
            "runtime_rag": [
                "faithfulness",
                "context_precision",
                "non_llm_context_recall",
                "reference_claim_recall",
                "reference_fact_f2",
            ],
            "agentic_rag": [
                "faithfulness",
                "non_llm_context_recall",
                "reference_claim_recall",
                "reference_fact_f2",
                "cache_hit_rate",
            ],
        }
    },
}


def write_config(tmp_path: Path, config: dict) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return path


def test_loads_runtime_config_from_yaml():
    config = load_runtime_config(CONFIG_PATH)

    assert config.knowledge_base.root == "knowledge_base"
    assert config.retriever.strategy == "hybrid_rrf"
    assert config.retriever.hybrid.dense_weight == 0.5
    assert config.retriever.hybrid.sparse_weight == 0.5
    assert config.context.top_n == 3
    assert config.llm.prompt_id == "answer_v1"


def test_partial_evidence_top_n_cannot_exceed_context_top_n(tmp_path):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["context"]["top_n"] = 2
    raw_config["response"]["partial_evidence_top_n"] = 3

    with pytest.raises(ValidationError, match="partial_evidence_top_n"):
        load_runtime_config(write_config(tmp_path, raw_config))


def test_hybrid_weighted_requires_weights(tmp_path):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["retriever"]["strategy"] = "hybrid_weighted"
    raw_config["retriever"]["hybrid"] = None

    with pytest.raises(ValidationError, match="hybrid_weighted requires hybrid weights"):
        load_runtime_config(write_config(tmp_path, raw_config))


@pytest.mark.parametrize(
    ("dense_weight", "sparse_weight"),
    [(-0.1, 1.0), (1.0, 1.1)],
)
def test_hybrid_weighted_rejects_weights_outside_unit_interval(
    tmp_path, dense_weight, sparse_weight
):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["retriever"]["strategy"] = "hybrid_weighted"
    raw_config["retriever"]["hybrid"] = {
        "dense_weight": dense_weight,
        "sparse_weight": sparse_weight,
    }

    with pytest.raises(ValidationError, match="hybrid weights must be between 0 and 1"):
        load_runtime_config(write_config(tmp_path, raw_config))


def test_hybrid_weighted_rejects_weights_that_do_not_sum_to_one(tmp_path):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["retriever"]["strategy"] = "hybrid_weighted"
    raw_config["retriever"]["hybrid"] = {"dense_weight": 0.6, "sparse_weight": 0.3}

    with pytest.raises(ValidationError, match="hybrid weights must sum to 1.0"):
        load_runtime_config(write_config(tmp_path, raw_config))


@pytest.mark.parametrize("secret_name", ["api_key", "token", "secret"])
def test_config_cannot_declare_secret_fields(tmp_path, secret_name):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["llm"][secret_name] = "must-not-be-configured-here"

    with pytest.raises(ValidationError):
        load_runtime_config(write_config(tmp_path, raw_config))


def test_parser_type_markdown_is_valid(tmp_path):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["parser"]["type"] = "markdown"
    raw_config["parser"]["chunk_size"] = 1024
    raw_config["parser"]["min_chunk_size"] = 150
    cfg = load_runtime_config(write_config(tmp_path, raw_config))
    assert cfg.parser.type == "markdown"


def test_parser_type_markdown_accepts_default_min_chunk_size(tmp_path):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["parser"]["type"] = "markdown"
    raw_config["parser"]["chunk_size"] = 1024
    # min_chunk_size has default=150, omit it (not in BASE_CONFIG)
    cfg = load_runtime_config(write_config(tmp_path, raw_config))
    assert cfg.parser.min_chunk_size == 150


def test_parser_min_chunk_size_must_be_positive(tmp_path):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["parser"]["min_chunk_size"] = 0
    with pytest.raises(ValidationError):
        load_runtime_config(write_config(tmp_path, raw_config))


def test_parser_type_sentence_splitter_still_valid(tmp_path):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["parser"]["type"] = "sentence_splitter"
    raw_config["parser"]["chunk_size"] = 512
    raw_config["parser"]["overlap"] = 80
    cfg = load_runtime_config(write_config(tmp_path, raw_config))
    assert cfg.parser.type == "sentence_splitter"


def test_parser_rejects_unknown_type(tmp_path):
    raw_config = deepcopy(BASE_CONFIG)
    raw_config["parser"]["type"] = "hierarchical"
    with pytest.raises(ValidationError):
        load_runtime_config(write_config(tmp_path, raw_config))
