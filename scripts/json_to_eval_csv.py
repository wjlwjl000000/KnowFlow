"""
Parse a JSON array of dicts with fields {test_type, user_input, reference_contexts}
and export to CSV.

Usage:
    python scripts/json_to_eval_csv.py --input data/eval_results.json --output data/eval_results.csv
"""

import argparse
import csv
import json
import sys
from pathlib import Path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert a JSON array of evaluation dicts to CSV."
    )
    parser.add_argument(
        "--input", "-i",
        required=True,
        help="Path to the input JSON file (array of dicts).",
    )
    parser.add_argument(
        "--output", "-o",
        required=True,
        help="Path for the output CSV file.",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8",
        help="Encoding of the input JSON file (default: utf-8).",
    )
    return parser.parse_args(argv)


REQUIRED_FIELDS = ("test_type", "user_input", "reference", "reference_contexts")


def validate_row(index: int, row: dict) -> None:
    missing = [f for f in REQUIRED_FIELDS if f not in row]
    if missing:
        print(
            f"WARNING: row [{index}] missing fields {missing}, skipping.",
            file=sys.stderr,
        )


def main() -> None:
    args = parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"ERROR: input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    with open(input_path, "r", encoding=args.encoding) as f:
        data = json.load(f)

    if not isinstance(data, list):
        print("ERROR: input JSON must be an array.", file=sys.stderr)
        sys.exit(1)

    if len(data) == 0:
        print("WARNING: input JSON array is empty, writing empty CSV.", file=sys.stderr)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=list(REQUIRED_FIELDS),
            quoting=csv.QUOTE_ALL,
        )
        writer.writeheader()

        written = 0
        for i, row in enumerate(data):
            validate_row(i, row)
            if not all(f in row for f in REQUIRED_FIELDS):
                continue

            ref_ctx = row["reference_contexts"]
            if isinstance(ref_ctx, list):
                ref_ctx = json.dumps(ref_ctx, ensure_ascii=False)

            writer.writerow({
                "test_type": row["test_type"],
                "user_input": row["user_input"],
                "reference": row["reference"],
                "reference_contexts": ref_ctx,
            })
            written += 1

    print(f"Done. Wrote {written} rows to {output_path}")


if __name__ == "__main__":
    main()
