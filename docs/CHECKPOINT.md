# CHECKPOINT — start here

**Written:** 2026-12-13 (PST). **Repo:** `/home/eric/_ECFS_`.
**Active branch:** `master` (North Star Phases A–C + D78 Brave/Firecrawl guardrails + D79 `25-110` + D80/D81 `run_docket_pipeline.py`, `26-263` & `25-168` V2 enrichment + daily radar timer complete).
**Background jobs:** none running.

This file is the "start here" handoff for a fresh session. It is overwritten at
each checkpoint. For the multi-step engineering plan, see `docs/ROADMAP.md` and
`docs/NORTH_STAR.md`.

---

## 1. One-line state

**Active Regulatory Radar (North Star Axes 1–3) is live on `master`:** standard-only
v1 Neo4j warehouse + certified cross-docket taxonomy & `47 CFR § 2.106` U.S. Table
of Frequency Allocations (`1,039` slices, `955` footnotes) + temporal corporate
lineage & FCC agency policy signals + Qdrant/BGE one-step GraphRAG & OBQC Cypher
validator on `:8005` + `tools/radar_digest.py` (`P3.2`).

## 2. Completed on `master` (2026-12-13)

| Work | Commit | Verified state |
|---|---|---|
| P3.A / D75 — Certified Taxonomy, § 2.106 Allocations & W6 Crosswalk | `43bdd8b` | Fetched/parsed eCFR Title 47 (`77` `RulePart`s, `946` `AllocationFootnote`s) + FCC OET `fcctable.docx` (`1,039` `AllocationSlice`s, `29` canonical `RadioService`s, `38/38` Level-2 bands covered) + `fahf.docx` (`214` amendments). Loaded certified v1.0 `taxonomy/*.yaml` (`43` `SpectrumBand`, `15` `Technology`, `11` `LicensingPhilosophy`), tagged all `21,101` FR `Document`s with dual `fcc_doc_type` (`W6` resolved), pinned `W14–W16`. |
| P3.B / D76 — W5 Trust Metadata, Corporate Lineage & FCC Agency Signals | `1825b1d` | Closed `W5` (`438` `AMENDED_BY` tagged with confidence/method/review_status; `109` ambiguous joins stored on `RuleSection`). Loaded `11` certified `SUCCEEDED_BY` M&A edges + `3` rebrands + trust metadata on `40` `JOINT_MEMBER` edges. Joined `125` `fahf.docx` orders (`446` `AMENDS_ALLOCATION_FOOTNOTE`), scanned `19,860` FR abstracts → `1,318` `TOUCHES_BAND` (incl. `NG33A` bridge surfacing 2024 SCS R&O on `sub-1ghz`) & `733` `SIGNALS_PHILOSOPHY` across all `11/11` pillars. Added `queries/12` & `13`; pinned `W17–W19`. |
| P3.C / P3.2 / D77 — OBQC, GraphRAG Endpoint & Radar Digest | `319f0c1` | Built `lib/obqc.py` + `POST /cypher/validate`, `GET /band/{band_id}/trajectory` (deduplicated per action), `GET /filer/{name}/trajectory` (per-filing stance-set diff), and `POST /search/graphrag` (Qdrant + BGE reranker + Neo4j hydration) on `:8005`. Built `tools/radar_digest.py` (`P3.2`) with `--since` windowing + lineage rollup. Restarted `ecfs-research.service`; updated `docs/HERMES_AGENT_CONTRACT.md`. |
| P1.3 / D78 — Brave Search, 0-Credit Wikipedia & Firecrawl Guardrails | `d47f5bb` | Audited 100k Firecrawl burn (unconsumed scrapes, 367 PDFs / 98.5 MB, 94.9% Tier 2 citizens); cancelled Tier 2/3 bulk scrapes; built `lib/brave_search.py` + Hermes `brave-search` skill; hardened `fc.py batch` (`--proxy basic`, PDF guard) & verification harnesses (`REPRESENTED_BY` Tier 1 promotion, 0-credit Wikipedia API). |
| P2 / D79 — Full `25-110` V2 Enrichment, Numbered-Page Fix & vLLM Queueing | `cda8eea` | Synced Dec 10 filings (`LoRa Alliance`, `One Ministries` → `7,875` Qdrant points across `269` party filings). Fixed `chunk_numbered()` 1-indexed `\f` page tracking (`151 → 0` null pages). Added `--workers` + `--max-inflight` to `extract_positions.py` (`8` running / `12` queued on TRX50). Extracted all `269/269` + 42-filing retry (`+488` valid pos, `94.5%` valid); backed up & loaded **38** Issues · **3,825** Positions · **9,077** Arguments · **1,698** Recommendations (`265/269` filings). |
| P2 / D80 — End-to-End Docket Orchestrator & Full `MB 26-263` + `MB 25-168` V2 Enrichment | *(this series)* | Built `tools/run_docket_pipeline.py` (`--incremental` monitor mode + human gates), `is_commission_document()`, multi-attachment `docx_salvage`/`ocr_salvage`, `lib/anchor_docs.py` (`Petition + Public Notice`), `_merge_repaired_positions()` anti-bailout fix, stub `Proceeding` title backfill, and lossless `TAKES_POSITION` alias merges. Onboarded **`MB 26-263`** (`29/29` party filings, `23` Issues, `325` Positions [`99.4%` valid], `608` Arguments, `132` Recs, `fcc_26_263_trx` = `473` pts) and **`MB 25-168`** (`50/50` party filings [`3` OCR + `2` DOCX salvaged], `24` Issues, `365` Positions [`99.2%` valid], `685` Arguments, `126` Recs, `fcc_25_168_trx` = `713` pts). |
| P3.2 / D81 — Priority Docket Watch (`26-263` + `25-168`) & Daily Radar Timer | `16b9136` | Added Priority Docket Watch section to `tools/radar_digest.py` and enabled `ecfs-radar-daily.timer` (`06:30` daily → `/mnt/data/_ECFS_/reports/radar-<UTC-date>.md`). |

## 3. Verified system baseline (2026-12-13)

| Check | Value |
|---|---|
| Neo4j v1 core (`tools/sync_doc_counts.py`) | **20,492** Proceedings · **74,643** Standard Filings · **33,138** Filers · **21,569** Documents · **7,807** Rulemakings · **27** Bureaus · **0** Express Filings |
| Neo4j v2 enrichment (`25-110` + `26-263` + `25-168`) | **85** Issues (`38` + `23` + `24`) · **4,515** Positions (`3,825` + `325` + `365`) · **10,370** Arguments (`9,077` + `608` + `685`) · **1,956** Recommendations (`1,698` + `132` + `126`) |
| Neo4j taxonomy & § 2.106 (`P3.A–B`) | **43** SpectrumBands · **1,039** AllocationSlices · **29** RadioServices · **955** AllocationFootnotes (`946` eCFR + `9` FAHF) · **77** RuleParts · **15** Technologies · **11** LicensingPhilosophies · **11** `SUCCEEDED_BY` · **42** `JOINT_MEMBER` · **1,318** `TOUCHES_BAND` · **733** `SIGNALS_PHILOSOPHY` |
| `tools/validate_graph.py` | **VALIDATION PASSED** (**20/20** invariants green: W1–W3, schema, reconcile, hash, W9–W19) |
| Offline unit tests (`python -m pytest --ignore=tests/test_loaders.py --ignore=tests/test_service.py`) | **243 passed, 0 failed** |
| Live Research API smoke tests (`tests/test_service.py` on `:8005`) | **7 passed, 0 failed** |

## 4. Next actions (see `docs/ROADMAP.md` for full details)

1. ~~**Wire daily cron for `tools/radar_digest.py`~~ — DONE (D81, 2026-12-13):** `ecfs-radar-daily.timer` (systemd --user, 06:30 daily, after the 05:30 ETL) runs `tools/radar_daily.sh` → `/mnt/data/_ECFS_/reports/radar-<UTC-date>.md` with a new Priority Docket Watch section covering owner-designated MB 26-263 + 25-168.
2. **Expand v2 structured policy enrichment (`P2`):** `25-110` full standard docket is **DONE** (`269/269` extracted, `3,825` Positions loaded); run `extract-v4` with `--workers 16 --max-inflight 20` on the next priority docket (e.g., `16-142` ATSC 3.0 / `22-459` QRR / `23-65` SCS) so `stance_shifts` & `/filer/{name}/trajectory` span multiple dockets.
3. **P1.3 rescoped (D78):** bulk Tier 2 scrapes and Tier 3 single-filing individuals cancelled; any future org-only identity top-off uses Brave Search (`--provider brave`) scoped to represented/org filers + `docs/DISPLAY_NAME_CANDIDATES.csv`, preserving the Dec 20 Firecrawl quota for Hermes research.
4. **P4 — Surgical v3 revival (later):** selectively revive `archive/v3/` resolving directly into v1 `:Filer`.

## 5. Working rules & gotchas

- **Pre-commit hook:** any commit touching code (`lib|fetch|load|tools|queries`) must also update `docs/`, `NOTES.md`, or `README.md` in the same commit.
- **Secrets:** live in `pass` (`ecfs/neo4j_password`, `ecfs/api_key`, `aws/bedrock_inference_key`, `brave_api`, `firecrawl`), never in `.env`.
- **Research API service:** user systemd unit `systemctl --user restart ecfs-research.service`.
