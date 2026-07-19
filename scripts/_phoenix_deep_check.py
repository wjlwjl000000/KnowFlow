"""Deep-check Phoenix experiment: per-sample scores for low reference_claim_recall samples.

Target: Agentic RAG 多线推理-回答正确指标重构-n8 on dataset agentic_rag_multihop

Usage:
    conda activate langchain && python scripts/_phoenix_deep_check.py
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

PHOENIX_GRAPHQL = "http://localhost:6006/graphql"


def graphql(query: str) -> dict:
    """Execute a GraphQL query against Phoenix and return the deserialized JSON."""
    req = urllib.request.Request(
        PHOENIX_GRAPHQL,
        data=json.dumps({"query": query}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read().decode("utf-8")
            return json.loads(data)
    except urllib.error.URLError as e:
        print(f"ERROR: Cannot connect to Phoenix at {PHOENIX_GRAPHQL}")
        print(f"  {e.reason}")
        sys.exit(1)
    except urllib.error.HTTPError as e:
        print(f"ERROR: Phoenix returned HTTP {e.code}")
        print(f"  {e.reason}")
        body = e.read().decode("utf-8", errors="replace")
        print(f"  Body: {body[:500]}")
        sys.exit(1)


def main() -> None:
    # 1. Check connectivity
    print("Checking Phoenix connectivity...")
    try:
        graphql("{ __typename }")
        print("  Connected OK\n")
    except SystemExit:
        raise
    except Exception:
        print("  FAILED - Phoenix may not be running at http://localhost:6006")
        sys.exit(1)

    # 2. Find dataset
    print("=== Datasets ===")
    ds = graphql("{ datasets { edges { node { id name exampleCount } } } }")
    datasets = []
    for edge in ds["data"]["datasets"]["edges"]:
        n = edge["node"]
        datasets.append(n)
        print(f"  [{n['id']}]  {n['name']}  ({n['exampleCount']} examples)")

    target_ds = "agentic_rag_multihop"
    ds_node = next((d for d in datasets if d["name"] == target_ds), None)
    if ds_node is None:
        print(f"\nDataset '{target_ds}' not found!")
        return
    ds_id = ds_node["id"]
    print(f"\nTarget dataset: {target_ds}  id={ds_id}  ({ds_node['exampleCount']} examples)")

    # 3. Get experiments for the target dataset
    print("\n=== Experiments on this dataset ===")
    exps = graphql(f"""
    {{
      node(id: "{ds_id}") {{
        ... on Dataset {{
          experiments {{
            edges {{
              node {{
                id
                name
                sequenceNumber
              }}
            }}
          }}
        }}
      }}
    }}
    """)
    ds_node_data = exps["data"]["node"]
    if ds_node_data is None:
        print("  No dataset node returned!")
        return

    experiments = []
    exp_edges = ds_node_data.get("experiments", {}).get("edges", [])
    for edge in exp_edges:
        n = edge["node"]
        experiments.append(n)
        name = n.get("name") or "unnamed"
        seq = n.get("sequenceNumber", "?")
        display = name[:120] + ("..." if len(name) > 120 else "")
        print(f"  [{n['id']}]  seq={seq}  {display}")

    if not experiments:
        print("  No experiments found on this dataset!")
        return

    target_keyword = "回答正确指标重构-n8"
    matches = [e for e in experiments if target_keyword in (e.get("name") or "")]
    if not matches:
        print(f"\nNo experiment found matching '{target_keyword}'!")
        print("\n  Available experiments with 'n8' in name:")
        for e in experiments:
            if "n8" in (e.get("name") or ""):
                print(f"    [{e['id']}]  seq={e.get('sequenceNumber','?')}  {e['name']}")
        return

    if len(matches) > 1:
        print(f"\nWARNING: {len(matches)} experiments match, using first one")
        for e in matches:
            print(f"  [{e['id']}]  {e['name']}")

    exp_node = matches[0]
    exp_id = exp_node["id"]
    print(f"\nTarget experiment: {exp_node['name']}")
    print(f"  ID: {exp_id}")

    # 4. Get detailed experiment data with per-run scores
    print("\n=== Fetching per-sample scores... ===")
    query = f"""
    {{
      node(id: "{exp_id}") {{
        ... on Experiment {{
          name
          annotationSummaries {{
            annotationName
            meanScore
            minScore
            maxScore
            count
          }}
          runs(first: 50) {{
            edges {{
              run: node {{
                id
                output
                trace {{
                  rootSpan {{
                    input {{
                      value
                    }}
                  }}
                }}
                example {{
                  id
                  revision {{
                    input
                    output
                  }}
                }}
                annotations {{
                  edges {{
                    annotation: node {{
                      name
                      score
                      label
                      explanation
                    }}
                  }}
                }}
              }}
            }}
          }}
        }}
      }}
    }}
    """
    result = graphql(query)
    node = result["data"]["node"]

    if node is None:
        print("  ERROR: Experiment not found (null node)")
        return

    # 5. Print aggregate scores
    print("\n=== Aggregate Scores ===")
    summaries = node.get("annotationSummaries") or []
    for s in sorted(summaries, key=lambda x: x["annotationName"]):
        print(f"  {s['annotationName']:30s}  mean={s['meanScore']:.4f}  "
              f"min={s['minScore']:.4f}  max={s['maxScore']:.4f}  n={s['count']}")

    # 6. Parse per-run data
    runs_data = []
    for edge in node.get("runs", {}).get("edges", []):
        run = edge["run"]
        run_id = run["id"]

        # Parse output - could be string or dict
        output = run.get("output")
        if isinstance(output, str):
            try:
                output = json.loads(output)
            except json.JSONDecodeError:
                output = {"raw": output}

        # Parse trace rootSpan input -> user_input (question)
        user_input = ""
        trace = run.get("trace") or {}
        root_span = trace.get("rootSpan") or {}
        span_input = root_span.get("input") or {}
        span_input_val = span_input.get("value", "")
        if isinstance(span_input_val, str) and span_input_val:
            try:
                span_input_val = json.loads(span_input_val)
            except json.JSONDecodeError:
                pass
        if isinstance(span_input_val, dict):
            user_input = span_input_val.get("user_input") or span_input_val.get("input") or span_input_val.get("question") or ""

        # Parse example revision -> reference + reference_contexts
        reference = ""
        reference_contexts = []
        example = run.get("example") or {}
        revision = example.get("revision") or {}
        rev_output = revision.get("output") or {}
        if isinstance(rev_output, str) and rev_output:
            try:
                rev_output = json.loads(rev_output)
            except json.JSONDecodeError:
                pass
        if isinstance(rev_output, dict):
            reference = rev_output.get("reference") or ""
            reference_contexts = rev_output.get("reference_contexts") or []

        # Parse annotations into a dict
        annotations = {}
        for ae in run.get("annotations", {}).get("edges", []):
            a = ae["annotation"]
            annotations[a["name"]] = {
                "score": a.get("score"),
                "label": a.get("label"),
                "explanation": a.get("explanation"),
            }

        runs_data.append({
            "id": run_id,
            "output": output,
            "user_input": user_input,
            "reference": reference,
            "reference_contexts": reference_contexts,
            "annotations": annotations,
        })

    print(f"\nTotal runs: {len(runs_data)}")

    # 7. Sort by reference_claim_recall and identify low-scoring samples
    target_metric = "reference_claim_recall"
    threshold = 0.7

    # Extract reference_claim_recall scores
    for run in runs_data:
        rcr_ann = run["annotations"].get(target_metric)
        run["rcr_score"] = rcr_ann["score"] if rcr_ann else None

    scored_runs = [r for r in runs_data if r["rcr_score"] is not None]
    low_runs = [r for r in scored_runs if r["rcr_score"] < threshold]
    low_runs.sort(key=lambda r: r["rcr_score"])

    print(f"Runs with {target_metric}: {len(scored_runs)}/{len(runs_data)}")
    print(f"Runs with {target_metric} < {threshold}: {len(low_runs)}")

    # 8. Print all scores overview (sorted by reference_claim_recall)
    print(f"\n=== All Runs Sorted by {target_metric} ===")
    print(f"{'#':<4} {'run_id':<28} {'claim_recall':>13} {'ctx_recall':>11} "
          f"{'faith':>7} {'corr_f2':>8} {'ctx_prec':>9} {'cache_rate':>10}")
    for i, r in enumerate(sorted(scored_runs, key=lambda x: x["rcr_score"])):
        rid = r["id"].split(":")[-1][:26]
        scores = r["annotations"]
        def s(name):
            ann = scores.get(name)
            return f"{ann['score']:.4f}" if ann and ann["score"] is not None else "N/A"
        print(f"{i:<4} {rid:<28} {s(target_metric):>13} "
              f"{s('context_recall'):>11} {s('faithfulness'):>7} "
              f"{s('reference_fact_f2'):>8} {s('context_precision'):>9} "
              f"{s('cache_hit_rate'):>10}")

    # 9. Print detailed info for low-scoring samples
    print(f"\n{'='*80}")
    print(f"=== DETAIL: Low {target_metric} (< {threshold}) Samples ===")
    print(f"{'='*80}")

    for i, run in enumerate(low_runs):
        output = run["output"]
        annotations = run["annotations"]

        print(f"\n{'─'*80}")
        print(f"  Sample #{i+1}  |  run_id: {run['id']}")

        # Extract data from parsed fields
        user_input = run.get("user_input", "")
        reference = run.get("reference", "")
        reference_contexts = run.get("reference_contexts", [])
        answer = ""
        sources = []

        if isinstance(output, dict):
            answer = output.get("answer") or output.get("response") or output.get("output") or ""
            sources = output.get("sources") or output.get("contexts") or []

        # Truncate for display
        def trunc(s, max_len=500):
            s = str(s)
            return s if len(s) <= max_len else s[:max_len] + f"...(truncated, total {len(s)} chars)"

        print(f"  Question:   {trunc(user_input, 400)}")
        print(f"  Reference:  {trunc(reference, 500)}")
        print(f"  Generated:  {trunc(answer, 500)}")
        if sources:
            print(f"  Sources: {len(sources)} documents")
            for si, src in enumerate(sources[:3]):
                print(f"    src[{si}]: {trunc(src, 200)}")

        # All scores
        print(f"\n  --- Scores ---")
        for ann_name, ann_data in sorted(annotations.items()):
            score_val = ann_data["score"]
            if score_val is not None:
                print(f"    {ann_name:30s} = {score_val:.4f}")
            else:
                print(f"    {ann_name:30s} = None")
            if ann_data.get("label"):
                print(f"      label: {ann_data['label']}")
            if ann_data.get("explanation"):
                expl = ann_data["explanation"]
                expl_display = trunc(expl, 500)
                if isinstance(expl, str) and len(expl) > 500:
                    expl_display = expl[:500] + f"...(truncated, total {len(expl)} chars)"
                print(f"      explanation: {expl_display}")

        # Any slot-related or trace data in the output
        if isinstance(output, dict):
            slot_keys = [k for k in output if "slot" in str(k).lower() or "trace" in str(k).lower()]
            if slot_keys:
                print(f"\n  --- Slot/Trace Data ---")
                for k in slot_keys:
                    val = output[k]
                    val_str = trunc(val, 400)
                    print(f"    {k}: {val_str}")

            # Also check if there's any nested structure with slot info
            # Print all top-level keys as context
            print(f"\n  --- Output keys: {list(output.keys())} ---")

    # 10. Summary statistics
    print(f"\n{'='*80}")
    print("=== Summary ===")
    print(f"  Total runs: {len(runs_data)}")
    print(f"  Runs with {target_metric}: {len(scored_runs)}")
    print(f"  Runs with {target_metric} < {threshold}: {len(low_runs)}")
    if scored_runs:
        all_rcr = [r["rcr_score"] for r in scored_runs]
        print(f"  {target_metric} mean: {sum(all_rcr)/len(all_rcr):.4f}")
        print(f"  {target_metric} min: {min(all_rcr):.4f}")
        print(f"  {target_metric} max: {max(all_rcr):.4f}")
    print(f"\n  Low-score run IDs:")
    for i, run in enumerate(low_runs):
        print(f"    #{i+1} {run['id']}  rcr={run['rcr_score']:.4f}")


if __name__ == "__main__":
    main()
