"""Find low reference_claim_recall examples from Phoenix experiments."""
import json
import urllib.request

API = 'http://localhost:6006'


def graphql(query):
    req = urllib.request.Request(
        f'{API}/graphql',
        data=json.dumps({'query': query}).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode('utf-8'))


# Step 1: Fetch dataset examples to get questions
ds_examples = {}
resp = urllib.request.urlopen(f'{API}/v1/datasets/RGF0YXNldDoxMg==/examples')
ds_data = json.loads(resp.read().decode('utf-8'))
for ex in ds_data['data']['examples']:
    ds_examples[ex['id']] = ex

print(f"Loaded {len(ds_examples)} dataset examples")

# Step 2: Query experiment — get runs with example IDs, scores, and output
# Use a simpler query that gets everything available
EXP_ID = "RXhwZXJpbWVudDo3Mg=="  # n8 clean final

query = """
{
  node(id: "%s") {
    ... on Experiment {
      name
      annotationSummaries {
        annotationName
        meanScore
      }
      runs(first: 50) {
        edges {
          run: node {
            id
            example {
              id
            }
            output
            annotations {
              edges {
                annotation: node {
                  name
                  score
                  explanation
                }
              }
            }
          }
        }
      }
    }
  }
}
""" % EXP_ID

result = graphql(query)
node = result['data']['node']
print(f"Experiment: {node['name']}")
print(f"Summaries: {json.dumps(node.get('annotationSummaries', []), ensure_ascii=False)}")

# Process runs
runs = []
for edge in node.get('runs', {}).get('edges', []):
    run = edge['run']

    # Get question from dataset example
    ex_id = run.get('example', {}).get('id', '')
    ex = ds_examples.get(ex_id, {})
    inp = ex.get('input', {}) or {}
    question = inp.get('user_input', '') if isinstance(inp, dict) else ''
    reference = ''
    ref_output = ex.get('output', {}) or {}
    if isinstance(ref_output, dict):
        reference = ref_output.get('reference', '')

    # Get scores
    scores = {}
    explanations = {}
    for ae in run.get('annotations', {}).get('edges', []):
        a = ae['annotation']
        scores[a['name']] = a['score']
        if a.get('explanation'):
            explanations[a['name']] = a['explanation']

    # Get answer
    output = run.get('output', {}) or {}
    answer = ''
    if isinstance(output, dict):
        answer = output.get('answer', '')
    elif isinstance(output, str):
        answer = output

    runs.append({
        'id': run['id'],
        'ex_id': ex_id,
        'question': question,
        'reference': reference,
        'rcr': scores.get('reference_claim_recall', -1),
        'faith': scores.get('faithfulness', -1),
        'ac': scores.get('answer_correctness', -1),
        'cp': scores.get('context_precision', -1),
        'cr': scores.get('context_recall', -1),
        'non_llm_cr': scores.get('non_llm_context_recall', -1),
        'answer': answer,
        'rcr_expl': explanations.get('reference_claim_recall', ''),
        'faith_expl': explanations.get('faithfulness', ''),
    })

# Sort by RCR
runs.sort(key=lambda r: r['rcr'])

print(f"\nTotal runs: {len(runs)}")
print("\n" + "=" * 80)
print("ALL RUNS SORTED BY reference_claim_recall (lowest first)")
print("=" * 80)

for i, r in enumerate(runs):
    print(f"\n{'='*60}")
    print(f"#{i}  RCR={r['rcr']:.3f}  AC={r['ac']:.3f}  faith={r['faith']:.3f}  "
          f"cp={r['cp']:.3f}  cr={r['cr']:.3f}  non_llm_cr={r['non_llm_cr']:.3f}")
    print(f"EX_ID: {r['ex_id']}")
    print(f"QUESTION: {r['question']}")
    print(f"REFERENCE: {r['reference'][:300]}")
    print(f"ANSWER: {r['answer'][:600]}")
    if r['rcr_expl']:
        print(f"RCR_EXPLANATION: {r['rcr_expl'][:500]}")
    if r['faith_expl']:
        print(f"FAITH_EXPLANATION: {r['faith_expl'][:400]}")

# Save to JSON for later use
output = {
    'experiment_id': EXP_ID,
    'experiment_name': node['name'],
    'summaries': node.get('annotationSummaries', []),
    'runs': [
        {k: v for k, v in r.items() if k not in ('id', 'ex_id')}
        for r in runs
    ]
}
with open('scripts/_low_rcr_results.json', 'w', encoding='utf-8') as f:
    json.dump(output, f, ensure_ascii=False, indent=2)
print(f"\n\nSaved results to scripts/_low_rcr_results.json")
