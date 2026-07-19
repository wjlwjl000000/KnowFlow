"""Query experiment scores via GraphQL annotationSummaries."""
import urllib.request, json

def graphql(query: str) -> dict:
    req = urllib.request.Request(
        "http://localhost:6006/graphql",
        data=json.dumps({"query": query}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))

# Step 1: Find dataset
ds = graphql("{ datasets { edges { node { id name } } } }")
ds_id = None
for edge in ds["data"]["datasets"]["edges"]:
    if edge["node"]["name"] == "agentic_rag_multihop":
        ds_id = edge["node"]["id"]
        print(f"Dataset: {edge['node']['name']} ({ds_id})")
        break

if not ds_id:
    print("Dataset not found")
    exit()

# Step 2: Get all experiments on dataset
exps = graphql(f"""
{{{{
  node(id: "{ds_id}") {{{{
    ... on Dataset {{{{
      experiments {{{{
        edges {{{{
          node {{{{
            id
            name
            sequenceNumber
            annotationSummaries {{{{
              annotationName
              meanScore
              minScore
              maxScore
            }}}}
          }}}}
        }}}}
      }}}}
    }}}}
  }}}}
}}}}""")
# The triple braces are because Python f-string requires {{ for literal {

# Actually let me use a regular string to avoid escaping issues
query = """
{
  node(id: "%s") {
    ... on Dataset {
      experiments {
        edges {
          node {
            id
            name
            sequenceNumber
            annotationSummaries {
              annotationName
              meanScore
              minScore
              maxScore
            }
          }
        }
      }
    }
  }
}
""" % ds_id

result = graphql(query)
experiments = result["data"]["node"]["experiments"]["edges"]

print(f"\nFound {len(experiments)} experiments on this dataset\n")

for edge in experiments:
    exp = edge["node"]
    name = exp.get("name") or "unnamed"
    seq = exp.get("sequenceNumber", "?")
    summaries = exp.get("annotationSummaries") or []

    # Skip experiments that don't match
    if "n8" not in name:
        continue

    print(f"{'='*70}")
    print(f"[seq={seq}] {name}")
    print(f"  ID: {exp['id']}")
    print(f"  Scores:")
    for s in summaries:
        aname = s.get("annotationName", "?")
        mean = s.get("meanScore", 0)
        lo = s.get("minScore", 0)
        hi = s.get("maxScore", 0)
        print(f"    {aname}: mean={mean:.4f}  min={lo:.4f}  max={hi:.4f}")
    print()
