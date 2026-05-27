"""Phoenix dataset importer for Ragas CSV data.

Reads the fixed-format CSV from knowledge_base/ragas_dataset.csv,
validates each row, deduplicates by user_input, and imports rows
into a Phoenix dataset.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from knowflow.evaluation.models import RagasDatasetRow


def prepare_rows(
    existing: set[str],
    incoming: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Filter out rows whose user_input is already in *existing*."""
    return [row for row in incoming if row["user_input"] not in existing]


def import_dataset(
    csv_path: str | Path,
    dataset_client,
    project_name: str,
    existing_user_inputs: set[str],
) -> int:
    """Import a Ragas CSV dataset into a Phoenix dataset.

    Parameters
    ----------
    csv_path:
        Path to the Ragas CSV file (e.g. knowledge_base/ragas_dataset.csv).
    dataset_client:
        Phoenix client with a ``datasets`` sub-resource that supports
        ``create_dataset``.
    project_name:
        Phoenix dataset name (project name used to scope the dataset).
    existing_user_inputs:
        Already-imported user_input values for deduplication.

    Returns
    -------
    int
        Number of new rows imported.
    """
    csv_path = Path(csv_path)

    # Read CSV
    with open(csv_path, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        raw_rows = list(reader)

    # Validate each row
    validated: list[dict[str, str]] = []
    for row in raw_rows:
        validated.append(RagasDatasetRow(**row).model_dump())

    # Dedup: skip already-imported rows
    new_rows = prepare_rows(existing_user_inputs, validated)

    if not new_rows:
        return 0

    examples = [
        {
            "input": {"user_input": row["user_input"]},
            "output": {
                "reference": row["reference"],
                "reference_contexts": json.loads(row["reference_contexts"]),
            },
            "metadata": {
                "persona_name": row["persona_name"],
                "query_style": row["query_style"],
                "query_length": row["query_length"],
                "synthesizer_name": row["synthesizer_name"],
                "test_category": row["test_category"],
                "source": row["source"],
            },
        }
        for row in new_rows
    ]
    dataset_client.datasets.create_dataset(name=project_name, examples=examples)

    return len(new_rows)
