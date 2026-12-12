# CHECKPOINT — start here

**Written:** 2026-12-12 (PST). **Repo:** `/home/eric/_ECFS_`.
**Active branch:** `master` (HEAD `16e8746` + this doc sync; `cleanup/foundation-v1-v2` fast-forward merged).
**Background jobs:** `tools/verify_filers.py` Tier 1 + Tier 2 Firecrawl run → `/mnt/data/_ECFS_/logs/verify-filers.log` (Tier 1 3,312/3,312 searched; scraping in progress).

This file is the "start here" handoff for a fresh session. It is overwritten at
each checkpoint. For the multi-step engineering plan, see `docs/ROADMAP.md`.

---

## 1. One-line state

Production foundation is live on `master`: **v1 standard-only Neo4j warehouse
(Express filings purged end-to-end) + Qdrant semantic retrieval + v2 structured
policy enrichment (`25-110` live) + cleaned Law-Firm identities**, with the
Hermes Research Agent Contract active (`docs/HERMES_AGENT_CONTRACT.md`) and
P1.3 Standard-filer Firecrawl verification running in the background. Experimental
v3 code/docs are cleanly archived in `archive/v3/`.

## 2. Completed on `master` (2026-12-12)

| Work | Commit | Verified state |
|---|---|---|
| Research API & Cypher bugfixes | `610b036` | Fixed 3 broken `REPRESENTED_BY` queries + blank `norm_key=''` filter + per-request UUID GDS names + `try/finally` drop in `load/research_api.py` and `queries/10-shared-counsel.cypher`. `ecfs-research.service` restarted & live. |
| Archive v3 & prototypes | `610b036` | Moved v3 `lib/`, `load/`, 15 `tools/`, `sandbox/`, `fcc_doc_graph_triage/`, `test_mention_provenance.py`, and 3 v3 docs to `archive/v3/` with `archive/v3/README.md`. Zero production imports from `sandbox/` or `archive/`. |
| Test isolation & regression tests | `610b036` | Added `pytest.ini` (`testpaths = tests`) and `tests/test_research_api.py`; decoupled `tests/test_normalize_identity.py`. |
| Documentation overhaul | `475c492` | Rewrote `README.md`, `docs/CHECKPOINT.md`, added `docs/ROADMAP.md`, updated `docs/ARCHITECTURE.md` & `docs/DATA_MODEL.md`, appended D73 to `NOTES.md`. |
| P1.1 — W12 empty/junk hygiene | `ac183e6` | Promoted `is_junk_lawfirm()` into `lib/normalize.py`; purged 365,956 junk `REPRESENTED_BY` edges (incl. 363,515 to `''`) + 20 orphan nodes; added W12 to `validate_graph.py`. |
| P1.2 — Law-firm synthesis & merges | `8fab3ff` | Added `PLLC` + dotted legal suffix folding (`NORM_VERSION="2"`); applied 73 verified law-firm merges (1,127 edges moved; modern successors preserved) via `tools/synthesize_lawfirms.py` + `aliases.csv`. |
| P2 + D74 — V2 load & Express purge | `5f8081c` | Fixed `extract-v4` span-dict support in `canonicalize_recommendations.py` & `load_enrichment.py`; loaded `25-110-paragraph` (38 Issues, 355 Positions, 1,130 Arguments, 182 Recommendations); excluded Express filings end-to-end (W13) and purged 317,273 express Filings + 165,432 orphan Filers; activated `docs/HERMES_AGENT_CONTRACT.md` v1.0. |
| P1.3 — Standard-filer Firecrawl harness | `16e8746` | Added parallelized, resumable `tools/verify_filers.py` (`ThreadPoolExecutor` search + deduped `/v2/batch/scrape`, append-only `search.jsonl`); harvested 32,430 standard filers (3,312 org / 11,069 multi / 18,049 single); launched Tier 1 + Tier 2 background run. |

## 3. Verified system baseline (2026-12-12)

| Check | Value |
|---|---|
| Neo4j v1 counts (`tools/sync_doc_counts.py`) | **20,492** Proceedings · **74,569** Standard Filings · **33,157** Filers · **21,567** Documents · **7,807** Rulemakings · **27** Bureaus · **0** Express Filings |
| Neo4j v2 enrichment (`25-110-paragraph`) | **38** Issues · **355** Positions · **1,130** Arguments · **182** Recommendations (live on `:8005`) |
| Neo4j archived namespaces (untouched on disk) | `:FCCDocGraphV3` 8,819 nodes · `:FCCDocGraph` 1,534 nodes |
| `tools/validate_graph.py` | **VALIDATION PASSED** (**14/14** invariants green, incl. W9–W11 real nodes, W12, W13) |
| Offline unit tests (`pytest --ignore=test_loaders --ignore=test_service`) | **175 passed, 0 failed** (1.02s) |
| Live Research API smoke tests (`tests/test_service.py` on `:8005`) | **7 passed, 0 failed** (5.38s) |
| Law-firm web evidence (`/mnt/data/_ECFS_/identity/lawfirms/`) | 968/969 searched · **797** firms w/ pages · 73 merges applied |
| Standard-filer web evidence (`/mnt/data/_ECFS_/identity/filers/`) | **3,312/3,312** Tier 1 searched (scraping 2,462 URLs in progress) · Tier 2 (11,069) queued next |

## 4. Next actions (see `docs/ROADMAP.md` for full details)

1. **P1.3 — Standard-filer synthesis & merge:** once `tools/verify_filers.py` finishes Tier 1 + Tier 2 (and optional Tier 3 before **2026-12-20** credit reset), synthesize shared-URL / normalizer-v2 / M&A clusters into `aliases.csv` and apply via `load/apply_aliases.py` (same discipline as P1.2).
2. **P3.2 — Automated daily cron report generator:** build daily policy digest on top of Tier 1 deltas + `:8005` Research API following `docs/HERMES_AGENT_CONTRACT.md`.
3. **P4 — Surgical v3 revival (later):** selectively revive `archive/v3/` with local LLMs once P1–P3 are stable.

## 5. Working rules & gotchas

- **Pre-commit hook:** any commit touching code (`lib|fetch|load|tools|queries`) must also update `docs/`, `NOTES.md`, or `README.md` in the same commit.
- **Secrets:** live in `pass` (`ecfs/neo4j_password`, `ecfs/api_key`, `aws/bedrock_inference_key`), never in `.env`.
- **Monitor background Firecrawl job:**
  ```bash
  tail -f /mnt/data/_ECFS_/logs/verify-filers.log
  venv/bin/python tools/verify_filers.py report
  ```
- **`tests/test_loaders.py::test_loader_rerun_is_noop`** loads any newly fetched ETL filings into Neo4j if run after a daily fetch.
