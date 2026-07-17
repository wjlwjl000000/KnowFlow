"""Deep analyze Phoenix experiment — compare n3, n5, n8 and find root cause."""
from __future__ import annotations

import json
import urllib.request
import sys


def graphql(query: str) -> dict:
    req = urllib.request.Request(
        "http://localhost:6006/graphql",
        data=json.dumps({"query": query}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


# Query all three experiments with per-run scores
EXP_IDS = {
    "n8": "RXhwZXJpbWVudDo2Nw==",
    "n5": "RXhwZXJpbWVudDo2NQ==",
    "n3": "RXhwZXJpbWVudDo2Ng==",
}

for label, exp_id in EXP_IDS.items():
    print(f"\n{'='*80}")
    print(f"=== Experiment: {label} ({exp_id})")
    print(f"{'='*80}")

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
                annotations {{
                  edges {{
                    annotation: node {{
                      name
                      score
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

    # Print aggregate scores
    print("\n--- Aggregate Scores ---")
    summaries = node.get("annotationSummaries", [])
    for s in summaries:
        print(f"  {s['annotationName']:30s}  mean={s['meanScore']:.4f}  "
              f"min={s['minScore']:.4f}  max={s['maxScore']:.4f}  n={s['count']}")

    # Sort runs by answer_correctness (lowest first)
    runs = []
    for edge in node.get("runs", {}).get("edges", []):
        run = edge["run"]
        scores = {}
        explanation = ""
        for ae in run.get("annotations", {}).get("edges", []):
            a = ae["annotation"]
            scores[a["name"]] = a["score"]
            if a.get("explanation"):
                explanation = a["explanation"]
        answer = run.get("output", {}).get("answer", "") if isinstance(run.get("output"), dict) else str(run.get("output", ""))
        sources = run.get("output", {}).get("sources", []) if isinstance(run.get("output"), dict) else []
        runs.append({
            "id": run["id"],
            "ac": scores.get("answer_correctness", -1),
            "faith": scores.get("faithfulness", -1),
            "recall": scores.get("non_llm_context_recall", -1),
            "answer": answer,
            "sources_count": len(sources) if sources else 0,
            "explanation": explanation,
            "answer_len": len(answer),
        })

    runs.sort(key=lambda r: r["ac"])

    print(f"\n--- Per-Run Scores (sorted by answer_correctness, lowest first) ---")
    print(f"{'#':<4} {'run_id':<35} {'AC':>6} {'faith':>6} {'recall':>6} {'srcs':>5} {'ans_len':>7}")
    for i, r in enumerate(runs):
        rid = r["id"].replace("RXhwZXJpbWVudFJ1bj", "Run")[-20:]
        print(f"{i:<4} {rid:<35} {r['ac']:>6.3f} {r['faith']:>6.3f} {r['recall']:>6.3f} "
              f"{r['sources_count']:>5} {r['answer_len']:>7}")

    # Print bottom 5 answers in full
    print(f"\n--- Bottom 5 by answer_correctness ---")
    for i, r in enumerate(runs[:5]):
        print(f"\n>>> #{i} AC={r['ac']:.3f} faith={r['faith']:.3f} recall={r['recall']:.3f} sources={r['sources_count']} ans_len={r['answer_len']}")
        print(f"ANSWER: {r['answer'][:500]}")
        if r['explanation']:
            print(f"EXPLANATION: {r['explanation'][:300]}")
        print("---")

    # Print top 3 for contrast
    print(f"\n--- Top 3 by answer_correctness ---")
    for i, r in enumerate(runs[-3:]):
        print(f"\n>>> AC={r['ac']:.3f} faith={r['faith']:.3f} recall={r['recall']:.3f} sources={r['sources_count']} ans_len={r['answer_len']}")
        print(f"ANSWER: {r['answer'][:400]}")
        print("---")

    if label == "n8":
        # For n8, also print the explanations for low-scoring ones to understand Ragas reasoning
        print(f"\n--- N8: Detailed low-AC explanations ---")
        low = [r for r in runs if r['ac'] < 0.5]
        for r in low:
            print(f"\nAC={r['ac']:.3f} faith={r['faith']:.3f} recall={r['recall']:.3f}")
            print(f"ANSWER (first 300): {r['answer'][:300]}")
            print(f"EXPLANATION: {r['explanation'][:500]}")
