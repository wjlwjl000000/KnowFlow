"""Tests for Phoenix experiment dataset preparation."""

import importlib.util
from io import StringIO
from pathlib import Path

import pandas as pd


def _load_run_experiment_module():
    module_path = Path(__file__).parents[3] / "scripts" / "run_experiment.py"
    spec = importlib.util.spec_from_file_location("run_experiment", module_path)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_prepare_dataset_examples_normalizes_csv_compatibility_fields():
    df = pd.DataFrame({
        "\ufeffuser_input": ["差旅额度是多少？"],
        "reference_contexts": ["['员工差旅额度为每日 300 元。']"],
        "reference": ["每日 300 元。"],
        "persona_name": [float("nan")],
        "query_style": [float("nan")],
        "query_length": [float("nan")],
        "synthesizer_name": ["manual"],
        "test_category": ["policy"],
        "source": ["knowledge_base/policy.md"],
    })
    csv_buffer = StringIO()
    df.to_csv(csv_buffer, index=False, lineterminator="\r\n")

    module = _load_run_experiment_module()
    examples = module._prepare_dataset_examples(
        StringIO(csv_buffer.getvalue()),
        limit=10,
    )

    assert examples == [
        {
            "input": {"user_input": "差旅额度是多少？"},
            "output": {
                "reference": "每日 300 元。",
                "reference_contexts": ["员工差旅额度为每日 300 元。"],
            },
            "metadata": {
                "synthesizer_name": "manual",
                "test_category": "policy",
                "source": "knowledge_base/policy.md",
            },
        }
    ]


def test_make_ragas_llm_sets_large_structured_output_limit(monkeypatch):
    module = _load_run_experiment_module()
    calls = []

    class FakeAsyncOpenAI:
        def __init__(self, *, api_key, base_url):
            self.api_key = api_key
            self.base_url = base_url

    def fake_llm_factory(model, *, client, max_tokens):
        calls.append({
            "model": model,
            "client": client,
            "max_tokens": max_tokens,
        })
        return "llm"

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://example.test/v1")
    monkeypatch.setattr(module, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setattr(module, "llm_factory", fake_llm_factory)

    result = module._make_ragas_llm(
        model="deepseek-v4-flash",
        api_key_env="DEEPSEEK_API_KEY",
        base_url_env="DEEPSEEK_BASE_URL",
    )

    assert result == "llm"
    assert calls[0]["model"] == "deepseek-v4-flash"
    assert calls[0]["client"].api_key == "test-key"
    assert calls[0]["client"].base_url == "https://example.test/v1"
    assert calls[0]["max_tokens"] >= 16384
