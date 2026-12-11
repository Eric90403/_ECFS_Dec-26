# Sandbox: freewheel entity graph

Experimental, non-production. Reads one filing, lets the LLM discover an
entity/relation ontology, runs a second "graph classifier / labeling agent"
against a seed dictionary, and renders a self-contained interactive HTML. No
Neo4j writes; outputs are JSON + HTML for inspection.

## Pipeline

```
chunks (chunks.jsonl)
  → freewheel LLM extract (open entities, topics, claims, assumptions, relations)
  → labeling agent (canonicalize against sandbox/dictionary.json)
  → deterministic reconciliation (dictionary aliases beat LLM member_ids)
  → graph build (claim edges, document edges, stats)
  → force layout + HTML
```

## Run

```bash
cd /home/eric/_ECFS_

# fresh extraction (LLM calls, several minutes)
venv/bin/python -m sandbox.run --sid 1042817716000

# rebuild graph + HTML from saved JSON (no LLM)
venv/bin/python -m sandbox.run --sid 1042817716000 --reuse

# skip the labeling agent
venv/bin/python -m sandbox.run --sid 1042817716000 --skip-normalize
```

## Outputs (default)

- `/mnt/data/_ECFS_/sandbox/<sid>/freewheel.json` — raw LLM graph
- `/mnt/data/_ECFS_/sandbox/<sid>/normalized.json` — canonical graph + type/relation maps
- `/mnt/data/_ECFS_/sandbox/<sid>/graph.json` — final nodes/edges/stats/layout
- `/mnt/data/_ECFS_/sandbox/<sid>/freewheel_raw.txt`, `normalized_raw.txt` — raw LLM text
- `/home/eric/Desktop/ecfs-freewheel-<sid>.html` — interactive dashboard

Deep links: `?tab=graph|claims|topics|registry`, `?lens=interference`,
`?select=E17`.

## Files

| File | Role |
|---|---|
| `dictionary.json` | seed entity types, relation types, known entities/aliases, lenses |
| `extract.py` | freewheel prompt, labeling-agent prompt, coercion/reconciliation |
| `graph.py` | claim/document edges, stats, deterministic force layout |
| `html.py` | self-contained HTML (tabs, SVG graph, lenses, registry) |
| `run.py` | CLI orchestration |

## Design notes

- **Open entity vocabulary, closed relation registry.** The LLM can propose
  types/relations; the dictionary and reconciliation keep the graph queryable.
- **Claims are nodes.** `Claim`/`Assumption`/`Recommendation` carry
  `claim_kind`, `about_ids`, `asserted_by_id`, `challenges_ids`, `topic_ids`.
  They become `ABOUT` / `ASSERTED_BY` / `CHALLENGES` / `IN_TOPIC` edges.
- **Provenance everywhere.** Every node/edge carries a verbatim quote +
  `chunk_id` + `page`.
- **Filer ≠ author.** `AUTHORED`, `SUBMITTED_BY`, `ON_BEHALF_OF`, `RECEIVED_BY`
  are separate relations, so a consulting firm can be distinguished from the
  filer.
- **Deterministic reconciliation.** Canonical names/aliases (including the seed
  dictionary) win over the LLM's `member_ids`; unmatched raw entities become new
  canonical nodes.

## Known limits

- One document at a time; no cross-document entity/claim canonicalization yet.
- No Neo4j loader; this is a design probe.
- LLM output is large: compact JSON + thinking off + 60k cap is required for a
  ~7k-word filing.
- Force layout is heuristic; dense filings need lens/type filtering or zoom.
- The labeling agent is imperfect; the reconciliation pass fixes the obvious
  alias misassignments, not semantic ones.
