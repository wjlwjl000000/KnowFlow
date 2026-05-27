"""Unit tests for evaluation dataset importer."""

import csv
from io import StringIO

import pytest
from pydantic import ValidationError

from knowflow.evaluation.dataset import import_dataset, prepare_rows
from knowflow.evaluation.models import RagasDatasetRow


def _make_row(user_input: str) -> dict[str, str]:
    """Minimal valid row dict for dedup tests."""
    return {
        "user_input": user_input,
        "reference_contexts": '["context1"]',
        "reference": "参考回答",
        "persona_name": "员工",
        "query_style": "direct",
        "query_length": "short",
        "synthesizer_name": "simple",
        "test_category": "policy",
        "source": "documents/policy.md",
    }


def test_dataset_import_skips_existing_user_input():
    """prepare_rows filters out rows whose user_input already exists."""
    rows = prepare_rows(
        existing={"问题A"},
        incoming=[_make_row("问题A"), _make_row("问题B")],
    )
    assert [item["user_input"] for item in rows] == ["问题B"]


def test_dataset_row_rejects_invalid_reference_contexts():
    """RagasDatasetRow rejects reference_contexts that is not a JSON list."""
    with pytest.raises(ValidationError):
        RagasDatasetRow(
            user_input="问题",
            reference_contexts="invalid",  # not a JSON list
            reference="答案",
            persona_name="员工",
            query_style="direct",
            query_length="short",
            synthesizer_name="simple",
            test_category="policy",
            source="documents/policy.md",
        )


def test_dataset_row_rejects_blank_user_input():
    with pytest.raises(ValidationError):
        RagasDatasetRow(**_make_row("   "))


def test_import_dataset_sends_new_rows_as_phoenix_examples(monkeypatch):
    csv_text = StringIO()
    writer = csv.DictWriter(csv_text, fieldnames=list(_make_row("问题A")))
    writer.writeheader()
    writer.writerows([_make_row("问题A"), _make_row("问题B")])
    monkeypatch.setattr(
        "builtins.open",
        lambda *args, **kwargs: StringIO(csv_text.getvalue()),
    )

    class FakeDatasets:
        def __init__(self):
            self.created = []

        def create_dataset(self, *, name, examples):
            self.created.append({"name": name, "examples": examples})

    class FakeClient:
        def __init__(self):
            self.datasets = FakeDatasets()

    client = FakeClient()

    imported = import_dataset(
        "ragas_dataset.csv",
        dataset_client=client,
        project_name="knowflow-evaluation",
        existing_user_inputs={"问题A"},
    )

    assert imported == 1
    assert client.datasets.created == [{
        "name": "knowflow-evaluation",
        "examples": [{
            "input": {"user_input": "问题B"},
            "output": {
                "reference": "参考回答",
                "reference_contexts": ["context1"],
            },
            "metadata": {
                "persona_name": "员工",
                "query_style": "direct",
                "query_length": "short",
                "synthesizer_name": "simple",
                "test_category": "policy",
                "source": "documents/policy.md",
            },
        }],
    }]
