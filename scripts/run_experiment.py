"""Run a Phoenix experiment: upload CSV dataset and evaluate RAG responses.

Usage::

    python scripts/run_experiment.py
"""

from __future__ import annotations

import asyncio
import ast
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, TextIO

# Workaround for Windows ProactorEventLoop cleanup bug during interpreter
# shutdown (https://bugs.python.org/issue39220).  The selector-based loop
# is the default on Unix and avoids "OSError: [WinError 6] 句柄无效".
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import pandas as pd
from dotenv import load_dotenv
load_dotenv()

from openai import AsyncOpenAI
from phoenix.client import Client
from ragas.llms import llm_factory

from knowflow.config import load_runtime_config, resolve_embedding_env
from knowflow.evaluation.evaluators import (
    answer_relevancy_evaluator,
    context_precision_evaluator,
    context_recall_evaluator,           # LLM-based, retained but not active
    faithfulness_evaluator,
    non_llm_context_recall_evaluator,   # Non-LLM, active in evaluators list
)
from knowflow.evaluation.experiment import rag_task
from knowflow.runtime.service import RuntimeRAGService
from knowflow.retrieval.bm25_loader import BM25Loader
from knowflow.retrieval.service import RetrievalService
from llama_index.embeddings.openai import OpenAIEmbedding
from llama_index.core import Settings
from llama_index.vector_stores.chroma import ChromaVectorStore
import chromadb


RAGAS_EVALUATOR_MAX_TOKENS = 8192
EXPERIMENT_DATASET_LIMIT = 48
EXPERIMENT_RATE_PER_MINUTE = 0  # Set to 0 to disable rate limiting


def _parse_reference_contexts(value: str) -> list[str]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        parsed = ast.literal_eval(value)
    if not isinstance(parsed, list):
        raise ValueError("reference_contexts must be a list")
    return [str(item) for item in parsed]


def _clean_value(value: Any) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def _prepare_dataset_examples(
    csv_path: str | Path | TextIO,
    *,
    limit: int,
) -> list[dict[str, Any]]:
    df = pd.read_csv(csv_path, encoding="utf-8-sig", keep_default_na=False)
    df = df.rename(columns=lambda column: str(column).lstrip("\ufeff"))
    df = df.head(limit)

    examples: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        metadata = {
            key: _clean_value(row.get(key, ""))
            for key in (
                "persona_name",
                "query_style",
                "query_length",
                "synthesizer_name",
                "test_category",
                "source",
            )
        }
        metadata = {key: value for key, value in metadata.items() if value}

        examples.append({
            "input": {"user_input": _clean_value(row["user_input"])},
            "output": {
                "reference": _clean_value(row["reference"]),
                "reference_contexts": _parse_reference_contexts(
                    _clean_value(row["reference_contexts"])
                ),
            },
            "metadata": metadata,
        })
    return examples


def _make_ragas_llm(*, model: str, api_key_env: str, base_url_env: str):
    return llm_factory(
        model,
        client=AsyncOpenAI(
            api_key=os.environ[api_key_env],
            base_url=os.environ[base_url_env],
        ),
        max_tokens=RAGAS_EVALUATOR_MAX_TOKENS,
    )


def _build_rag_service():
    cfg = load_runtime_config("configs/config.yaml")
    kb_root = Path(cfg.knowledge_base.root)
    persist_dir = kb_root / ".index"

    if cfg.embedding.provider == "local":
        from knowflow.indexing.local_embedding import LocalONNXEmbedding

        embed_model = LocalONNXEmbedding(
            cfg.embedding.model,
            embed_batch_size=cfg.embedding.batch_size or 32,
        )
    else:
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
        embed_model = OpenAIEmbedding(model=model, **embed_kwargs)

    Settings.llm = None

    chroma_client = chromadb.PersistentClient(path=str(persist_dir / "chroma"))
    chroma_collection = chroma_client.get_collection(name="knowflow_v1")
    vector_store = ChromaVectorStore(chroma_collection=chroma_collection)

    bm25_loader = BM25Loader(
        persist_dir=persist_dir / "bm25" / "bm25_index",
        top_k=cfg.retriever.top_k,
    )

    retrieval = RetrievalService(
        vector_store=vector_store,
        bm25_loader=bm25_loader,
        embed_model=embed_model,
    )

    return RuntimeRAGService(retrieval_service=retrieval, config=cfg), cfg


def _make_task(runtime: RuntimeRAGService, rate_per_minute: int = 0):
    """Build the task function for Phoenix experiment.

    When *rate_per_minute* > 0, each call waits so that at most N calls
    happen per minute.  Thread-safe: Phoenix may run tasks concurrently.
    """
    task_fn = lambda example_input: rag_task(example_input, runtime)

    if rate_per_minute <= 0:
        return task_fn

    delay = 60.0 / rate_per_minute
    lock = threading.Lock()
    next_allowed = [0.0]  # mutable closure

    def rate_limited_task(example_input) -> dict:
        with lock:
            now = time.time()
            wait = next_allowed[0] - now
            if wait > 0:
                time.sleep(wait)
            result = task_fn(example_input)
            next_allowed[0] = time.time() + delay
            return result

    return rate_limited_task


def main() -> None:
    print("Loading dataset...")
    csv_path = Path("knowledge_base/evaluation_dataset.csv")
    examples = _prepare_dataset_examples(csv_path, limit=EXPERIMENT_DATASET_LIMIT)
    print(f"  {len(examples)} rows loaded (limited to {EXPERIMENT_DATASET_LIMIT})")

    print("Building RAG service...")
    runtime, cfg = _build_rag_service()
    print(f"  LLM: {cfg.llm.provider}/{cfg.llm.model}")

    endpoint = cfg.phoenix.endpoint
    project_name = cfg.phoenix.project_name

    print(f"Connecting to Phoenix at {endpoint}...")
    client = Client(base_url=endpoint)

    # Look up or create dataset by fixed name
    ds_name = project_name
    print(f"Looking up dataset '{ds_name}' in Phoenix...")
    existing = client.datasets.list()
    dataset = None
    for ds in existing:
        if ds.name == ds_name:
            dataset = client.datasets.get_dataset(dataset=ds_name)
            print(f"  Found existing dataset: {dataset.id} ({dataset.example_count} examples)")
            break

    if dataset is None:
        print(f"Creating dataset '{ds_name}' from CSV...")
        dataset = client.datasets.create_dataset(
            name=ds_name,
            examples=examples,
        )
        print(f"  Dataset created: {dataset.id} ({dataset.example_count} examples)")

    print(f"Running experiment (rate: {EXPERIMENT_RATE_PER_MINUTE}/min)...")
    task = _make_task(runtime, rate_per_minute=EXPERIMENT_RATE_PER_MINUTE)

    from ragas.metrics.collections.faithfulness import Faithfulness
    from ragas.metrics.collections.answer_relevancy import AnswerRelevancy
    from ragas.metrics.collections.context_precision import ContextPrecisionWithReference
    from ragas.metrics.collections.context_recall import ContextRecall
    from ragas.metrics import NonLLMContextRecall  # ragas 0.4.3: collections path not yet available

    # Phoenix runs evaluations concurrently in a thread pool.  Ragas .score()
    # internally calls asyncio.run(ascore()) which triggers agenerate() on the
    # LLM.  Create fresh metric + LLM per evaluation to avoid cross-thread
    # conflicts with the async client.

    def _fresh_llm():
        return _make_ragas_llm(
            model="deepseek-v4-flash",
            api_key_env="DEEPSEEK_API_KEY",
            base_url_env="DEEPSEEK_BASE_URL",
        )

    def _fresh_embeddings():
        from knowflow.indexing.local_embedding import RagasLocalEmbedding

        return RagasLocalEmbedding(
            cfg.embedding.model,
            embed_batch_size=cfg.embedding.batch_size or 32,
        )

    def _eval_faithfulness(input, output, expected, **kwargs):
        return faithfulness_evaluator(
            input,
            output,
            expected,
            metric_factory=lambda: Faithfulness(llm=_fresh_llm()),
            **kwargs,
        )

    def _eval_answer_relevancy(input, output, expected, **kwargs):
        return answer_relevancy_evaluator(
            input,
            output,
            expected,
            metric_factory=lambda: AnswerRelevancy(
                llm=_fresh_llm(), embeddings=_fresh_embeddings()
            ),
            **kwargs,
        )

    def _eval_context_precision(input, output, expected, **kwargs):
        return context_precision_evaluator(
            input,
            output,
            expected,
            metric_factory=lambda: ContextPrecisionWithReference(llm=_fresh_llm()),
            **kwargs,
        )

    def _eval_context_recall(input, output, expected, **kwargs):
        """LLM-based: checks whether retrieved contexts can support the reference answer."""
        return context_recall_evaluator(
            input,
            output,
            expected,
            metric_factory=lambda: ContextRecall(llm=_fresh_llm()),
            **kwargs,
        )

    def _eval_non_llm_context_recall(input, output, expected, **kwargs):
        """Non-LLM: checks what fraction of golden reference contexts were actually retrieved."""
        return non_llm_context_recall_evaluator(
            input,
            output,
            expected,
            metric_factory=lambda: NonLLMContextRecall(),
            **kwargs,
        )

    experiment = client.experiments.run_experiment(
        dataset=dataset,
        task=task,
        evaluators=[
            _eval_faithfulness,
            _eval_answer_relevancy,
            _eval_context_precision,
            _eval_non_llm_context_recall,
        ],
        experiment_name="knowflow-v1-evaluation",
        experiment_description="Ragas evaluation of KnowFlow v1 RAG pipeline",
    )
    exp_id = experiment.get("id", "unknown") if isinstance(experiment, dict) else getattr(experiment, "id", "unknown")
    print(f"\nExperiment completed: {exp_id}")
    print(f"View dataset experiments: {endpoint}/datasets/{dataset.id}/experiments")


if __name__ == "__main__":
    main()
