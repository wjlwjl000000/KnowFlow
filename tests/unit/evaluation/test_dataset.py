"""Unit tests for evaluation dataset importer."""

import pytest
from pydantic import ValidationError

from knowflow.evaluation.dataset import prepare_rows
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
