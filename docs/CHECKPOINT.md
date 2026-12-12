# CHECKPOINT — start here

**Written:** 2026-12-12 (PST). **Repo:** `/home/eric/_ECFS_`.
**Active branch:** `cleanup/foundation-v1-v2` (branched from `master` at `184f50f`).
**Background jobs:** none running.

This file is the "start here" handoff for a fresh session. It is overwritten at
each checkpoint. For the multi-step engineering plan, see `docs/ROADMAP.md`.

---

## 1. One-line state

Production foundation is consolidated on branch `cleanup/foundation-v1-v2`
around **v1 (Neo4j metadata + truth spine + unified identity) + Qdrant + v2
(structured issue/position enrichment)**. Broken `REPRESENTED_BY` queries and
GDS projection leaks in `load/research_api.py` are fixed, live on `:8005`, and
verified. The experimental v3 pipeline, `load_doc_graph.py`, `sandbox/`, and
v3 triage/review docs are archived cleanly in `archive/v3/` (`git mv`, zero
data deleted).

## 2. Completed on `cleanup/foundation-v1-v2` (2026-12-12)

| Work | Commit | Verified state |
|---|---|---|
| Research API & Cypher bugfixes | `610b036` | Fixed 3 broken `REPRESENTED_BY` queries + blank `norm_key=''` filter + per-request UUID GDS names + `try/finally` drop in `load/research_api.py` and `queries/10-shared-counsel.cypher`. `ecfs-research.service` restarted & live. |
| Archive v3 & prototypes | `610b036` | Moved v3 `lib/`, `load/`, 15 `tools/`, `sandbox/`, `fcc_doc_graph_triage/`, `test_mention_provenance.py`, and 3 v3 docs to `archive/v3/` with `archive/v3/README.md`. Zero production imports from `sandbox/` or `archive/`. |
| Test isolation & regression tests | `610b036` | Added `pytest.ini` (`testpaths = tests`) and `tests/test_research_api.py`; decoupled `tests/test_normalize_identity.py`. |
| Documentation overhaul | *(this commit)* | Rewrote `README.md`, `docs/CHECKPOINT.md`, added `docs/ROADMAP.md`, updated `docs/ARCHITECTURE.md` & `docs/DATA_MODEL.md` (fixed stale W1–W3 notes, logged W12, refreshed live counts), appended D73 to `NOTES.md`. |

## 3. Verified system baseline (2026-12-12)

| Check | Value |
|---|---|
| Neo4j v1 counts (`tools/sync_doc_counts.py`) | **20,492** Proceedings · **391,842** Filings · **198,682** Filers · **21,567** Documents · **7,807** Rulemakings · **27** Bureaus |
| Neo4j v2 enrichment (`Issue`/`Position`/`Recommendation`/`Argument`) | **0 loaded** (pilot artifacts ready on disk at `/mnt/data/_ECFS_/enrichment/25-110/`: 38 issues, 25 filings, 320 positions, 501 arguments; `recommendations.json` not yet generated) |
| Neo4j archived namespaces (untouched on disk) | `:FCCDocGraphV3` 8,819 nodes · `:FCCDocGraph` 1,534 nodes |
| `tools/validate_graph.py` | **VALIDATION PASSED** (all 11 invariants green; W9–W11 vacuous until v2 loads) |
| Offline unit tests (`pytest --ignore=test_loaders --ignore=test_service`) | **147 passed, 0 failed** (0.79s) |
| Live Research API smoke tests (`tests/test_service.py` on `:8005`) | **7 passed, 0 failed** (3.89s) |
| Law-firm web evidence (`/mnt/data/_ECFS_/identity/lawfirms/`) | 968/969 searched · **797** firms w/ pages across **643** `.md` files · 17 MB |
| Firecrawl credits | **94,072 / 100,000** remaining · resets **2026-12-20** |

## 4. Next actions (see `docs/ROADMAP.md` for full details)

1. **Merge `cleanup/foundation-v1-v2` → `master`** once reviewed (keeps `ecfs-research.service` aligned with `master`).
2. **P1 — `Filing`/`Filer` & Law-Firm identity cleanup:** fix W12 (`load/load_filings.py` empty/junk guard + prune blank `norm_key=''` node), synthesize the 797 law-firm pages into `aliases.csv`, and run Firecrawl on the 4,926 duplicate filer clusters before **2026-12-20**.
3. **P2 — V2 enrichment load for `25-110`:** pick canonical pilot batch, run `canonicalize_recommendations.py`, and load into Neo4j via `load/load_enrichment.py`.

## 5. Working rules & gotchas

- **Pre-commit hook:** any commit touching code (`lib|fetch|load|tools|queries`) must also update `docs/`, `NOTES.md`, or `README.md` in the same commit.
- **Secrets:** live in `pass` (`ecfs/neo4j_password`, `ecfs/api_key`, `aws/bedrock_inference_key`), never in `.env`.
- **`tests/test_loaders.py::test_loader_rerun_is_noop`** loads any newly fetched ETL filings into Neo4j if run after a daily fetch.
- **Read-only identity probes:**
  ```bash
  venv/bin/python -B docs/identity-evidence/in_docket_variants.py
  venv/bin/python -B docs/identity-evidence/normalizer_compare.py
  venv/bin/python -B docs/identity-evidence/cross_docket_variance.py
  ```
