"""Analyze Phoenix experiment results."""
from __future__ import annotations

from phoenix.client import Client

client = Client(base_url="http://localhost:6006")

# List datasets
datasets = client.datasets.list()
print("=== Datasets ===")
for d in datasets:
    print(f"  {d['name']}  id={d['id']}  count={d.get('example_count', '?')}")

# List recent experiments
print()
print("=== Recent Experiments ===")
experiments = client.experiments.list()
for e in experiments[:20]:
    name = e.get("experiment_name", e.get("name", "unknown"))
    eid = e["id"]
    print(f"  [{eid}] {name}")


# Find the target experiment
target_name = "Agentic RAG 多线推理-数据集重构-n8"
target = None
for e in experiments:
    name = e.get("experiment_name", e.get("name", "unknown"))
    if target_name in name:
        target = e
        break

if target is None:
    print(f"\nTarget experiment '{target_name}' not found!")
    # Try to find closest match
    for e in experiments:
        name = e.get("experiment_name", e.get("name", "unknown"))
        if "agentic" in name.lower() or "重构" in name:
            print(f"  Possible match: [{e['id']}] {name}")
else:
    print(f"\n=== Target: {target_name} ===")
    print(f"ID: {target['id']}")
    # Get experiment details
    exp = client.experiments.get_experiment(target["id"])
    print(f"Status: {exp.get('status', 'unknown')}")
    print(f"Metadata: {exp.get('metadata', {})}")

    # Get evaluations
    evals = client.experiments.get_evaluations(target["id"])
    print(f"\nEvaluations count: {len(evals) if evals else 0}")

    # Try getting runs
    runs = client.experiments.get_runs(target["id"])
    print(f"Runs count: {len(runs) if runs else 0}")

    if runs:
        print("\n=== Run Details ===")
        for i, run in enumerate(runs[:5]):
            rtype = type(run).__name__
            rrepr = repr(run)[:500]
            print(f"\nRun {i}: type={rtype}")
            print(f"  {rrepr}")
