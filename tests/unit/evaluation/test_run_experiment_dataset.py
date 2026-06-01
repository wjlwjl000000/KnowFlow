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
