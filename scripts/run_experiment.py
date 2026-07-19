"""Run a Phoenix experiment: upload CSV dataset and evaluate RAG responses.

Usage::

    python scripts/run_experiment.py --mode runtime_rag
    python scripts/run_experiment.py --mode agentic_rag
"""

from __future__ import annotations

import asyncio
import ast
import json
import os
import sys
import threading
import time
import warnings
from pathlib import Path
from typing import Any, Callable, TextIO

# Suppress third-party deprecation noise
warnings.filterwarnings(
    "ignore", category=FutureWarning, module=r"google\.api_core"
)
warnings.filterwarnings(
    "ignore", message=r"Symbolic function.*already registered", module=r"torch"
)
warnings.filterwarnings(
    "ignore", message=r"Importing NonLLMContextRecall from.*is deprecated",
    category=DeprecationWarning,
)
# LangGraph ToolRuntime 创建时泛型参数 ContextT default=None，
# 导致 Pydantic serializer 期望 None 但收到实际 context 值。
# OpenInference tracing 序列化时触发此 warning，不影响功能。
warnings.filterwarnings("ignore", message=r"Pydantic serializer warnings:")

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

import knowflow._compat  # noqa: F401  isort: skip

from ragas.llms import llm_factory
from ragas.metrics.collections.answer_correctness import AnswerCorrectness
from ragas.metrics.collections.context_precision import ContextPrecisionWithReference
from ragas.metrics.collections.context_recall import ContextRecall
from ragas.metrics.collections.faithfulness import Faithfulness
from ragas.metrics import NonLLMContextRecall

from knowflow.config import load_runtime_config
from knowflow.evaluation.reference_claim_recall import ReferenceClaimRecall
from knowflow.evaluation.evaluators import (
    answer_correctness_evaluator,
    cache_hit_rate_evaluator,
    context_precision_evaluator,
    context_recall_evaluator,
    faithfulness_evaluator,
    non_llm_context_recall_evaluator,
    reference_claim_recall_evaluator,
)
from knowflow.evaluation.experiment import rag_task, agentic_rag_task


RAGAS_EVALUATOR_MAX_TOKENS = 16384
EXPERIMENT_DATASET_LIMIT = 48

EXPERIMENT_RATE_PER_MINUTE = 0  # Set to 0 to disable rate limiting


from phoenix.evals import create_evaluator


# ---------------------------------------------------------------------------
# Evaluator builders — one per metric.
# Uses Phoenix's create_evaluator(name=...) so the .name attribute is set
# and the Experiments UI displays the correct label.
# ---------------------------------------------------------------------------


def _make_faithfulness(make_llm):
    @create_evaluator(name="faithfulness", kind="LLM")
    def evaluate(input, output, expected):
        llm = make_llm()
        metric = Faithfulness(llm=llm)
        return faithfulness_evaluator(input, output, expected, metric_factory=lambda: metric)
    return evaluate


def _make_context_precision(make_llm):
    @create_evaluator(name="context_precision", kind="LLM")
    def evaluate(input, output, expected):
        llm = make_llm()
        metric = ContextPrecisionWithReference(llm=llm)
        return context_precision_evaluator(input, output, expected, metric_factory=lambda: metric)
    return evaluate


def _make_context_recall(make_llm):
    @create_evaluator(name="context_recall", kind="LLM")
    def evaluate(input, output, expected):
        llm = make_llm()
        metric = ContextRecall(llm=llm)
        return context_recall_evaluator(input, output, expected, metric_factory=lambda: metric)
    return evaluate


def _make_reference_claim_recall(make_llm):
    @create_evaluator(name="reference_claim_recall", kind="LLM")
    def evaluate(input, output, expected):
        llm = make_llm()
        metric = ReferenceClaimRecall(llm=llm)
        return reference_claim_recall_evaluator(
            input, output, expected, metric_factory=lambda: metric
        )
    return evaluate


def _make_reference_fact_f2(make_llm):
    @create_evaluator(name="reference_fact_f2", kind="LLM")
    def evaluate(input, output, expected):
        llm = make_llm()
        metric = AnswerCorrectness(llm=llm, weights=[1.0, 0.0], beta=2.0)
        return answer_correctness_evaluator(input, output, expected, metric_factory=lambda: metric)
    return evaluate


def _make_non_llm_context_recall(make_llm):
    @create_evaluator(name="non_llm_context_recall", kind="CODE")
    def evaluate(input, output, expected):
        metric = NonLLMContextRecall()
        return non_llm_context_recall_evaluator(input, output, expected, metric_factory=lambda: metric)
    return evaluate


def _make_cache_hit_rate(_=None):
    @create_evaluator(name="cache_hit_rate", kind="CODE")
    def evaluate(input, output, expected):
        return cache_hit_rate_evaluator(input, output, expected)
    return evaluate


EVALUATOR_REGISTRY: dict[str, Callable] = {
    "faithfulness": _make_faithfulness,
    "context_precision": _make_context_precision,
    "context_recall": _make_context_recall,
    "reference_claim_recall": _make_reference_claim_recall,
    "reference_fact_f2": _make_reference_fact_f2,
    "non_llm_context_recall": _make_non_llm_context_recall,
    "cache_hit_rate": _make_cache_hit_rate,
}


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
    """Build RuntimeRAGService via the shared factory (same as online)."""
    from knowflow.runtime.service import build_runtime_rag

    cfg = load_runtime_config("configs/config.yaml")
    return build_runtime_rag(cfg), cfg


def _build_agentic_rag_service():
    """Build AgenticRAGService for agentic RAG evaluation mode.

    Reuses the retrieval infrastructure from the RuntimeRAGService factory,
    then wraps it with the agentic RAG agent loop.
    """
    from langchain_openai import ChatOpenAI
    from knowflow.agentic_rag.service import AgenticRAGService

    # Build runtime first to get retrieval infrastructure
    runtime, cfg = _build_rag_service()

    if cfg.agentic_rag is None:
        raise ValueError("agentic_rag config section is required for agentic_rag mode")

    # Resolve env vars from the agentic_rag model provider (not cfg.llm)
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

    # Phase 2: knowledge memory for cross-chunk reasoning cache
    km_config = cfg.agentic_rag.knowledge_memory
    knowledge_memory = None
    if km_config.enabled:
        from knowflow.agentic_rag.knowledge_memory import KnowledgeMemoryService
        embed_model = runtime._retrieval._embed_model
        embed_fn = (
            getattr(embed_model, "embed_texts", None)
            or embed_model.embed_documents
        )
        km_persist_dir = os.path.join(cfg.knowledge_base.root, ".knowledge_memory")
        knowledge_memory = KnowledgeMemoryService(
            persist_dir=km_persist_dir,
            embed_fn=embed_fn,
            similarity_threshold=km_config.similarity_threshold,
        )

    service = AgenticRAGService(
        retrieval_service=runtime._retrieval,
        llm=agent_llm,
        config=cfg.agentic_rag,
        retriever_config=cfg.retriever,
        query_rewriter=query_rewriter,
        knowledge_memory=knowledge_memory,
    )
    return service, cfg


TASK_COOLDOWN_SECONDS = 10  # Cooldown between task runs for memory settling


def _make_task(service, task_func, rate_per_minute: int = 0):
    """Build the task function for Phoenix experiment.

    A post-task cooldown (TASK_COOLDOWN_SECONDS) is always applied to let
    knowledge memory operations settle.  When *rate_per_minute* > 0, an
    additional pre-task rate-limiting delay is enforced.
    """
    task_fn = lambda example_input: task_func(example_input, service)

    def _cooldown_task(example_input):
        result = task_fn(example_input)
        time.sleep(TASK_COOLDOWN_SECONDS)
        return result

    if rate_per_minute <= 0:
        return _cooldown_task

    delay = 60.0 / rate_per_minute
    lock = threading.Lock()
    next_allowed = [0.0]  # mutable closure

    def rate_limited_task(example_input) -> dict:
        with lock:
            now = time.time()
            wait = next_allowed[0] - now
            if wait > 0:
                time.sleep(wait)
        result = _cooldown_task(example_input)
        with lock:
            next_allowed[0] = time.time() + delay
        return result

    return rate_limited_task


def main(mode: str = "runtime_rag") -> None:
    """Run a Phoenix experiment for the given evaluation mode.

    *mode* determines:
    - ``"runtime_rag"``: RuntimeRAGService + rag_task + runtime_rag evaluator set
    - ``"agentic_rag"``: AgenticRAGService + agentic_rag_task + agentic_rag evaluator set
    """
    # Suppress "Event loop is closed" noise during httpx client cleanup at shutdown.
    # asyncio prints this via both the loop exception handler and the logger.
    import logging

    class _SuppressEventLoopClosed(logging.Filter):
        def filter(self, record):
            return "Event loop is closed" not in record.getMessage()

    logging.getLogger("asyncio").addFilter(_SuppressEventLoopClosed())

    def _quiet_event_loop(loop, context):
        msg = context.get("message", "")
        exc = context.get("exception")
        if "Event loop is closed" in msg:
            return
        if isinstance(exc, RuntimeError) and "Event loop is closed" in str(exc):
            return
        loop.default_exception_handler(context)

    loop = asyncio.get_event_loop_policy().get_event_loop()
    loop.set_exception_handler(_quiet_event_loop)

    if mode not in ("runtime_rag", "agentic_rag"):
        raise ValueError(f"Unknown mode: {mode!r}. Expected 'runtime_rag' or 'agentic_rag'")

    # Load config early — needed for dataset path
    cfg = load_runtime_config("configs/config.yaml")

    # Build service for the selected mode — done early to avoid repeating config load
    if mode == "agentic_rag":
        print("Building AgenticRAG service...")
        service, cfg = _build_agentic_rag_service()
        task_func = agentic_rag_task
        print(f"  Agent model: {cfg.agentic_rag.model.provider}/{cfg.agentic_rag.model.model}")
    else:
        print("Building RAG service...")
        service, cfg = _build_rag_service()
        task_func = rag_task
        print(f"  LLM: {cfg.llm.provider}/{cfg.llm.model}")

    endpoint = cfg.phoenix.endpoint
    project_name = cfg.phoenix.project_name

    # Dataset: first look up in Phoenix by name, only load CSV if not found
    kb_root = Path(cfg.knowledge_base.root)
    csv_path = kb_root / cfg.knowledge_base.dataset
    ds_name = Path(cfg.knowledge_base.dataset).stem

    print(f"Connecting to Phoenix at {endpoint}...")
    client = Client(base_url=endpoint)

    print(f"Looking up dataset '{ds_name}' in Phoenix...")
    existing = client.datasets.list()
    ds_dict = next((d for d in existing if d["name"] == ds_name), None)

    if ds_dict is not None:
        dataset = client.datasets.get_dataset(dataset=ds_dict["id"])
        print(f"  Found existing dataset: {dataset.id} ({dataset.example_count} examples)")
    else:
        print(f"Dataset '{ds_name}' not found in Phoenix, loading CSV...")
        examples = _prepare_dataset_examples(csv_path, limit=EXPERIMENT_DATASET_LIMIT)
        print(f"  {len(examples)} rows loaded (limited to {EXPERIMENT_DATASET_LIMIT})")
        print(f"Creating dataset '{ds_name}'...")
        dataset = client.datasets.create_dataset(
            name=ds_name,
            examples=examples,
        )
        print(f"  Dataset created: {dataset.id} ({dataset.example_count} examples)")

    print(f"Running experiment (rate: {EXPERIMENT_RATE_PER_MINUTE}/min, mode: {mode})...")
    task = _make_task(service, task_func, rate_per_minute=EXPERIMENT_RATE_PER_MINUTE)

    # Build evaluators from the registry based on config's evaluator set.
    # Phoenix runs evaluations concurrently in a thread pool.  httpx.AsyncClient
    # is NOT thread-safe when shared, so each evaluator invocation creates its
    # own LLM client via a factory to avoid "client has been closed" races.
    _fresh_llm_factory = lambda: _make_ragas_llm(
        model="deepseek-v4-flash",
        api_key_env="DEEPSEEK_API_KEY",
        base_url_env="DEEPSEEK_BASE_URL",
    )

    evaluator_set = cfg.evaluation.evaluator_sets[mode]
    evaluators = []
    for name in evaluator_set:
        if name in EVALUATOR_REGISTRY:
            factory = EVALUATOR_REGISTRY[name]
            evaluators.append(factory(_fresh_llm_factory))
        else:
            print(f"  Warning: unknown evaluator '{name}' — skipping")

    print(f"  Mode: {mode}  Evaluators: {evaluator_set}")

    mode_labels = {
        "runtime_rag": ("Runtime RAG 单线检索-n3", "KnowFlow Runtime RAG pipeline evaluation"),
        "agentic_rag": ("Agentic RAG 多线推理-clean-final-n8", "KnowFlow Agentic RAG pipeline evaluation"),
    }
    exp_name, exp_desc = mode_labels.get(mode, (f"KnowFlow {mode}", f"KnowFlow {mode} evaluation"))

    experiment = client.experiments.run_experiment(
        dataset=dataset,
        task=task,
        evaluators=evaluators,
        experiment_name=exp_name,
        experiment_description=exp_desc,
    )
    exp_id = experiment.get("id", "unknown") if isinstance(experiment, dict) else getattr(experiment, "id", "unknown")
    print(f"\nExperiment completed: {exp_id}")
    print(f"View dataset experiments: {endpoint}/datasets/{dataset.id}/experiments")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run KnowFlow evaluation experiment")
    parser.add_argument(
        "--mode", choices=["runtime_rag", "agentic_rag"], default="runtime_rag",
        help="Evaluation mode (default: runtime_rag)",
    )
    args = parser.parse_args()
    main(mode=args.mode)
