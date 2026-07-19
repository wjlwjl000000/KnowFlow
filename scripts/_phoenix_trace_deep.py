"""Deep Phoenix trace analysis using phoenix SDK client."""
import json
from phoenix.client import Client

client = Client(base_url="http://localhost:6006")

# Check available projects
print("=== Projects ===")
projects = client.projects.list()
for p in projects:
    print(f"  {p.get('name')} (id={p.get('id')})")

# Get the knowflow-v1 project
kw = next((p for p in projects if p.get('name') == 'knowflow-v1'), None)
if not kw:
    print("knowflow-v1 project not found!")
    exit(1)

print(f"\n=== knowflow-v1 project ===")
print(f"  ID: {kw['id']}")

# Try to get spans for this project
# Phoenix SDK has a query_spans or similar method
# Let's try the client.spans approach
print("\n=== Querying spans ===")
try:
    # The Phoenix client might have different API than expected
    # Try using the HTTP API directly with Arrow parsing
    import pyarrow as pa
    import urllib.request
    import io

    query_body = json.dumps({
        "queries": [{"project_name": "knowflow-v1"}],
        "limit": 20,
    }).encode("utf-8")

    req = urllib.request.Request(
        "http://localhost:6006/v1/spans",
        data=query_body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    resp = urllib.request.urlopen(req, timeout=30)
    content_type = resp.headers.get("Content-Type", "")
    print(f"Content-Type: {content_type}")

    if "arrow" in content_type or "octet-stream" in content_type:
        # Decode Arrow IPC
        data = resp.read()
        reader = pa.ipc.open_stream(data)
        table = reader.read_all()
        print(f"Arrow table: {table.num_rows} rows, {table.num_columns} cols")
        print(f"Columns: {table.column_names}")
        if table.num_rows > 0:
            pdf = table.to_pandas()
            print(pdf.head(10).to_string())
            # Look for our specific traces
            for col in pdf.columns:
                if 'trace' in col.lower() or 'span' in col.lower() or 'name' in col.lower():
                    print(f"\n  Column '{col}' samples: {pdf[col].head(5).tolist()}")
    else:
        text = resp.read().decode("utf-8", errors="replace")
        print(f"Response: {text[:1000]}")

except Exception as e:
    print(f"Error: {e}")
    import traceback
    traceback.print_exc()
