# Agentic RAG Context Recall Diagnosis

Status: Draft
Last Updated: 2026-07-09
Owner: KnowFlow

## Background

The 48-example offline evaluation showed only a small non-LLM context recall
gain for Agentic RAG over Runtime RAG. This is surprising because the dataset
contains multi-hop examples where Runtime RAG should struggle to retrieve every
required evidence piece in one pass, while Agentic RAG should decompose the user
question into answer slots and retrieve each part precisely.

This spec defines a diagnosis procedure before changing retrieval, chunking, or
agent workflow design.

## Core Question

For multi-hop examples, determine whether Agentic RAG fails because:

1. It does not plan the required answer slots.
2. It plans slots correctly, but search does not retrieve the golden chunks.
3. Search retrieves the golden chunks, but the agent does not write their
   markers into slot memory.
4. Slot memory writes the right evidence, but final `sources` or the evaluator
   does not recognize it.
5. The dataset or chunking strategy makes the measured recall insensitive to
   the intended Agentic RAG advantage.

## Multi-Hop Subset Evaluation

Create a dedicated multi-hop subset from `knowledge_base/knowflow-v1.csv` using
these `test_type` values:

- `cross_doc_reasoning`
- `cross_chunk_reasoning`

The subset file is:

```text
knowledge_base/dataset/agentic_rag_multihop_diagnosis.jsonl
```

Each JSONL record uses this schema:

```json
{
  "input": {"user_input": "..."},
  "expected": {
    "reference_contexts": ["..."],
    "reference": "..."
  },
  "metadata": {
    "test_type": "cross_doc_reasoning",
    "source_dataset": "knowledge_base/knowflow-v1.csv",
    "source_row": 20
  }
}
```

Run both evaluation lines on this subset:

- Runtime RAG: existing runtime evaluator set.
- Agentic RAG: existing agentic evaluator set.

Compare the full 48-example aggregate with the multi-hop-only aggregate. If
Agentic RAG improves strongly on the multi-hop subset but only slightly on all
48 examples, the main cause is dataset dilution. If the multi-hop subset also
shows weak improvement, continue the layered diagnosis below.

## Multi-Hop Candidate Regeneration

When existing multi-hop examples appear to over-extend user intent or bind
irrelevant evidence into the reference answer, generate a fresh multi-hop
candidate pool instead of tuning Agentic RAG toward questionable references.

Use the Ragas dataset generator in multi-hop-specific mode:

```powershell
conda run --no-capture-output -n langchain python scripts/generate_ragas_dataset.py `
  --query-mode multi-hop-specific `
  --multi-hop-min-contexts 2 `
  --multi-hop-max-contexts 5 `
  --testset-size 50 `
  --output knowledge_base/ragas_multihop_candidates_50.csv
```

`multi-hop-specific` mode uses `MultiHopSpecificQuerySynthesizer` only. It
builds scenarios from `themes_overlap` relationships rather than default
`entities_overlap`, because KnowFlow's documents are policy and workflow texts
where business themes such as reimbursement, data export, approval, IT ticket,
and AI tool boundaries are more reliable than named entities.

Use the KnowFlow pair-aware wrapper for theme overlap multi-hop generation.
Ragas' native multi-hop specific synthesizer turns fuzzy overlap pairs into
single themes, which can make the scenario keep only one node and emit only a
`<1-hop>` context. The wrapper preserves fuzzy pairs such as `直属主管审批` and
`直属主管` as a two-theme combination and drops scenarios that still have fewer
than two nodes. For candidate generation, constrain query style to perfect
grammar so typo/noisy-query styles do not pollute the manual review pool.

The wrapper also supports variable-hop candidate generation through
`--multi-hop-min-contexts` and `--multi-hop-max-contexts`. It cycles target
context counts across the configured range, expands from a seed pair through
local `themes_overlap` neighbors, and requires the final scenario to contain
exactly the target number of production CHUNK contexts. If a seed cannot reach
the target count, the generator tries another seed instead of silently
downgrading the sample.

The generator should pass the `TestsetGenerator.from_langchain` Ragas wrapper
LLM into Ragas transforms, rather than the raw LangChain chat model. The wrapper
uses Ragas' output parser, which can extract JSON from markdown fenced model
responses during transform steps such as `CustomNodeFilter`.

Generated rows are candidates, not automatically accepted golden data. Review
each row before adding it to an evaluation set:

- The user question should sound like a real work scenario.
- Each reference context must correspond to an explicit user need.
- The reference answer must not introduce approval, permission, or risk topics
  that the user did not ask about.
- Equivalent evidence should be noted so future context recall analysis does
  not mistake a valid alternative chunk for a retrieval failure.

## Layered Recall Attribution

For every multi-hop example and every golden `reference_context`, assign one
diagnosis state.

| State | Meaning | Likely Cause |
|---|---|---|
| `slot_missing` | No answer slot covers the golden fact. | Slot planning prompt or model understanding. |
| `search_miss` | A suitable slot exists, but no search result matches the golden context. | Retrieval, query rewrite, reranker, or chunking. |
| `search_hit_write_miss` | Search returned the golden context, but no marker was written to slot memory. | Write selection, marker overload, strict candidate slot check, or prompt. |
| `write_hit_final_miss` | Slot memory contains the evidence, but final `sources` does not. | `source_pool` injection or state merge bug. |
| `eval_mismatch` | Agent used equivalent evidence but not the exact golden context. | Dataset reference choice or non-LLM recall limitation. |
| `answered` | Final sources match the golden context. | No recall failure for this evidence. |

## Diagnostic Trace Fields

Collect these fields temporarily for diagnosis. They are not permanent product
metrics unless later promoted by design review.

Per request:

- `example_id` or `source_row`
- `test_type`
- `runtime_non_llm_context_recall`
- `agentic_non_llm_context_recall`
- `agentic_factual_correctness`
- `agentic_faithfulness`

Per slot:

- `slot_id`
- `slot_question`
- `required`
- `search_round`
- `bm25_rewrite`
- `retrieved_markers`
- `retrieved_chunk_ids`
- `retrieved_titles`
- `retrieved_header_paths`
- `written_markers`
- `status`

Per golden context:

- `reference_context_index`
- `best_search_match_marker`
- `best_search_match_score`
- `best_written_match_chunk_id`
- `best_final_source_match_score`
- `diagnosis_state`

Keep the trace compact. Store chunk ids, titles, header paths, marker ids, and
short similarity scores. Do not store full duplicated chunks in the trace unless
needed for a one-off manual audit.

## Diagnosis Steps

1. Run Runtime RAG and Agentic RAG on the multi-hop JSONL subset.
2. Compare aggregate metrics on full dataset versus multi-hop subset.
3. For each multi-hop example, map each golden context to the layered diagnosis
   states above.
4. Inspect `slot_missing` cases first. A multi-hop advantage cannot appear if
   the agent did not create a required slot for each explicit fact obligation.
5. Inspect `search_miss` cases next. For each missed golden context, compare:
   original user question, slot question, BM25 rewrite, vector query, top ranked
   chunks, and the golden document section.
6. Inspect `search_hit_write_miss` cases. Check whether the marker was skipped,
   whether the marker belonged to a different `candidate_slots` list, or whether
   the agent wrote only one of several supporting chunks.
7. Inspect `eval_mismatch` cases. Decide whether the golden context is too
   narrow, duplicated by another document section, or not the only valid support
   for the reference answer.
8. Only after the attribution table is complete, pick optimization work.

## Hypotheses To Validate

### H1 Retrieval Is Not Reliable Enough For Slots

Evidence:

- Many golden contexts are `search_miss`.
- BM25 rewrite drops key entities, roles, systems, approval objects, or exception
  terms.
- Golden chunks rank below `agentic_rag.top_n`.
- Reranker demotes table rows or short policy sections.

Likely optimizations:

- Expand BM25 rewrite few-shot examples for permissions, IT tickets, security,
  data export, AI tool boundaries, and reimbursement workflows.
- Preserve original slot question for vector retrieval.
- Consider increasing diagnostic `top_n` only for attribution runs before
  changing production defaults.

### H2 Dataset Dilutes Or Misstates The Advantage

Evidence:

- Multi-hop-only Agentic RAG improves clearly, but all-48 aggregate improves only
  slightly.
- Single-context examples dominate the aggregate.
- Agentic RAG uses equivalent evidence not listed in `reference_contexts`.

Likely optimizations:

- Report multi-hop and single-hop slices separately.
- Add a separate evidence-equivalence audit for repeated policy content.
- Add more cross-document examples where each required fact maps to distinct
  evidence.

### H3 Chunking Adds Noise Or Breaks Evidence Units

Evidence:

- Golden contexts are table rows or short clauses inside large mixed chunks.
- Retrieved chunks contain many adjacent policies unrelated to the slot.
- Reranker prefers broad FAQ/process sections over exact policy rows.

Likely optimizations:

- Add table-aware derived chunks, such as table heading plus one row per chunk.
- Keep section-level chunks for synthesis, but add row-level chunks for
  retrieval.
- Revisit small-node handling so short FAQ or process clauses are neither too
  isolated nor merged into noisy neighbors.

### H4 Agent Writes Too Few Sources

Evidence:

- Golden contexts appear in search results but not in final `sources`.
- `write_slot_answers` markers cite only one chunk although several chunks
  support the same required conclusion.
- Candidate slot mismatch rejects useful markers.

Likely optimizations:

- Strengthen write prompt to cite every marker that supports the slot answer.
- Audit whether `candidate_slots` should be treated as a retrieval provenance
  hint rather than a hard write boundary.
- Add compact write-stage diagnostics before changing behavior.

### H5 Search Budget Or Search Granularity Is Too Tight

Evidence:

- Agent searches one slot at a time and exhausts `max_rounds`.
- Pending required slots remain when `exit_prompt` appears.
- Multi-hop examples with three or four evidence needs underperform.

Likely optimizations:

- Encourage batch search of all pending required slots in one tool call.
- Keep `max_rounds` unchanged until traces show budget exhaustion is common.

## Decision Rules

- If most failures are `slot_missing`, modify the Agentic system prompt and
  slot planning examples.
- If most failures are `search_miss`, modify retrieval, BM25 rewrite prompt, or
  chunking.
- If most failures are `search_hit_write_miss`, modify write behavior before
  touching retrieval.
- If most failures are `eval_mismatch`, revise evaluation slicing or dataset
  references before changing product behavior.

## Expected Output

The first diagnosis pass should produce:

1. Full dataset metrics for Runtime RAG and Agentic RAG.
2. Multi-hop-only metrics for Runtime RAG and Agentic RAG.
3. A per-golden-context attribution table using the diagnosis states.
4. A ranked list of the top two root causes by count and severity.
