# CHECKPOINT — start here

**Written:** 2026-12-21 (UTC). **Repo:** `<repo>`.
**Active branch:** `feat/mcp-server` (PR #9; `master` at `3fa1c33`).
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

## 2. Completed on `master` (2026-12-13 – 2026-12-15)

| Work | Commit | Verified state |
|---|---|---|
| P3.A / D75 — Certified Taxonomy, § 2.106 Allocations & W6 Crosswalk | `43bdd8b` | Fetched/parsed eCFR Title 47 (`77` `RulePart`s, `946` `AllocationFootnote`s) + FCC OET `fcctable.docx` (`1,039` `AllocationSlice`s, `29` canonical `RadioService`s, `38/38` Level-2 bands covered) + `fahf.docx` (`214` amendments). Loaded certified v1.0 `taxonomy/*.yaml` (`43` `SpectrumBand`, `15` `Technology`, `11` `LicensingPhilosophy`), tagged all `21,101` FR `Document`s with dual `fcc_doc_type` (`W6` resolved), pinned `W14–W16`. |
| P3.B / D76 — W5 Trust Metadata, Corporate Lineage & FCC Agency Signals | `1825b1d` | Closed `W5` (`438` `AMENDED_BY` tagged with confidence/method/review_status; `109` ambiguous joins stored on `RuleSection`). Loaded `11` certified `SUCCEEDED_BY` M&A edges + `3` rebrands + trust metadata on `40` `JOINT_MEMBER` edges. Joined `125` `fahf.docx` orders (`446` `AMENDS_ALLOCATION_FOOTNOTE`), scanned `19,860` FR abstracts → `1,318` `TOUCHES_BAND` (incl. `NG33A` bridge surfacing 2024 SCS R&O on `sub-1ghz`) & `733` `SIGNALS_PHILOSOPHY` across all `11/11` pillars. Added `queries/12` & `13`; pinned `W17–W19`. |
| P3.C / P3.2 / D77 — OBQC, GraphRAG Endpoint & Radar Digest | `319f0c1` | Built `lib/obqc.py` + `POST /cypher/validate`, `GET /band/{band_id}/trajectory` (deduplicated per action), `GET /filer/{name}/trajectory` (per-filing stance-set diff), and `POST /search/graphrag` (Qdrant + BGE reranker + Neo4j hydration) on `:8005`. Built `tools/radar_digest.py` (`P3.2`) with `--since` windowing + lineage rollup. Restarted `ecfs-research.service`; updated `docs/HERMES_AGENT_CONTRACT.md`. |
| P1.3 / D78 — Brave Search, 0-Credit Wikipedia & Firecrawl Guardrails | `d47f5bb` | Audited 100k Firecrawl burn (unconsumed scrapes, 367 PDFs / 98.5 MB, 94.9% Tier 2 citizens); cancelled Tier 2/3 bulk scrapes; built `lib/brave_search.py` + Hermes `brave-search` skill; hardened `fc.py batch` (`--proxy basic`, PDF guard) & verification harnesses (`REPRESENTED_BY` Tier 1 promotion, 0-credit Wikipedia API). |
| P2 / D79 — Full `25-110` V2 Enrichment, Numbered-Page Fix & vLLM Queueing | `cda8eea` | Synced Dec 10 filings (`LoRa Alliance`, `One Ministries` → `7,875` Qdrant points across `269` party filings). Fixed `chunk_numbered()` 1-indexed `\f` page tracking (`151 → 0` null pages). Added `--workers` + `--max-inflight` to `extract_positions.py` (`8` running / `12` queued on GPU host). Extracted all `269/269` + 42-filing retry (`+488` valid pos, `94.5%` valid); backed up & loaded **38** Issues · **3,825** Positions · **9,077** Arguments · **1,698** Recommendations (`265/269` filings). |
| P2 / D80 — End-to-End Docket Orchestrator & Full `MB 26-263` + `MB 25-168` V2 Enrichment | `267f066` | Built `tools/run_docket_pipeline.py` (`--auto`, `--incremental`, human gates), `is_commission_document()`, multi-attachment `docx_salvage`/`ocr_salvage`, `lib/anchor_docs.py` (`Petition + Public Notice`), `_merge_repaired_positions()` anti-bailout fix, stub `Proceeding` title backfill, and lossless `TAKES_POSITION` alias merges. Onboarded **`MB 26-263`** (`29/29` party filings, `23` Issues, `325` Positions [`99.4%` valid], `608` Arguments, `132` Recs, `fcc_26_263_trx` = `473` pts) and **`MB 25-168`** (`50/50` party filings [`3` OCR + `2` DOCX salvaged], `24` Issues, `365` Positions [`99.2%` valid], `685` Arguments, `126` Recs, `fcc_25_168_trx` = `713` pts). |
| P3.2 / D81 — Priority Docket Watch (`26-263` + `25-168`) & Daily Radar Timer | `16b9136` | Added Priority Docket Watch section to `tools/radar_digest.py` and enabled `ecfs-radar-daily.timer` (`06:30` daily → `/mnt/data/_ECFS_/reports/radar-<UTC-date>.md`). |
| P2 — Map-Reduce Issue Extraction, Truncation Guard, LLM Startup Ramp & Full `SB 25-306` V2 Enrichment | `5a35568` | Replaced silent 180k-char truncation in `tools/extract_issues.py` with full-coverage structural-boundary map-reduce + stanceability-based reduce synthesis + `issues_meta.json`/`issue_candidates_map.json`, added `--auto` incomplete-coverage gate pause in `tools/run_docket_pipeline.py`, updated default LLM to `qwen4-35b-a3b-fp8-abliterated` in `lib/config.py`, and added 8-call / 1s process-wide startup ramp in `lib/llm.py`. Onboarded **`SB 25-306`** (Space Modernization, 210-page `FCC-25-69` NPRM = `870,896` chars → `35` Issues [`100%` coverage, `0` warnings], `252/252` party filings [`1` OCR + `3` DOCX salvaged, `1` quarantined; `fcc_25_306_trx` = `8,437` pts], **1,894** Positions [`95.3%` valid, `0` parse errors], **5,753** Arguments, **1,463** Recommendations; `35/35` issues hit; `7` deferred ER candidates). |
| P2/P3 — Full `MB 25-322` V2 Enrichment & `stella-embeddings` Bidirectional-Attention Fix + `_trx` Re-index | `5a35568` | Patched GPU host `~/Documents/vllm/stella_server.py` (backup `.bak-20261214`) to restore bidirectional `Qwen2Model` attention (`layer.self_attn.is_causal = False` + `create_bidirectional_mask`; stock `transformers 5.13` causal masks had collapsed `S2P`-prefixed queries to ~0.99 cosine) and restarted `stella-embeddings.service`. Onboarded **`MB 25-322`** (`public_notice_only`, `DA-25-961` = `26,450` chars → `23` Issues [`100%` coverage], `42/42` party filings [`2` DOCX salvaged, `0` quarantined; `fcc_25_322_trx` = `972` pts], **471** Positions [`95.3%` valid, `0` parse errors, `11` repairs improved `9`], **1,226** Arguments, **296** Recommendations; `23/23` issues hit; `1` deferred law-firm candidate). Re-embedded all 6 `_trx` collections (`21,700` points) + refreshed all 5 `issue_vectors.json` caches in the bidirectional vector space. |

## 3. Verified system baseline (2026-12-19)

| Check | Value |
|---|---|
| Neo4j v1 core (`tools/sync_doc_counts.py`) | **20,508** Proceedings · **75,448** Standard Filings · **33,305** Filers · **21,586** Documents · **7,807** Rulemakings · **29** Bureaus · **0** Express Filings |
| Neo4j v2 enrichment (`16-142`, `22-459`, `25-110`, `25-168`, `25-306`, `25-322`, `25-331`, `26-263`, `26-54`) | **252** Issues · **42,373** Positions · **83,233** Arguments · **9,777** Recommendations (9 enriched dockets) |
| Qdrant `_trx` collections (bidirectional stella vectors) | `fcc_docs_trx` **3,230** · `fcc_25_110_trx` **7,875** · `fcc_26_263_trx` **473** · `fcc_25_168_trx` **713** · `fcc_25_306_trx` **8,437** · `fcc_25_322_trx` **972** |
| Neo4j taxonomy & § 2.106 (`P3.A–B`, D87) | **51** SpectrumBands (`5` macro + `40` Level-2 + `6` Level-3 sub-bands/blocks) · **1,039** AllocationSlices · **29** RadioServices · **955** AllocationFootnotes (`946` eCFR + `9` FAHF) · **77** RuleParts · **15** Technologies · **11** LicensingPhilosophies · **342** `HAS_SLICE` · **11** `SUCCEEDED_BY` · **42** `JOINT_MEMBER` · **1,318** `TOUCHES_BAND` · **733** `SIGNALS_PHILOSOPHY` |
| Filing spectrum mentions (D88) | **47,830** `MENTIONS_SPECTRUM_TERM` edges · **1,617** filings · **9** processed dockets · metadata channel off (0 live hits) |
| `tools/validate_graph.py` | **VALIDATION PASSED** (**23/23** invariants green: W1–W3, schema, reconcile, hash, W9–W22) |
| Offline unit tests (`python -m pytest --ignore=tests/test_loaders.py --ignore=tests/test_service.py --ignore=tests/test_mcp_service.py`) | **322 passed, 0 failed** |
| Live Research API & MCP smoke tests (`tests/test_service.py` on `:8005`, `tests/test_mcp_service.py` on `:8006`) | **12 passed, 0 failed** (`10` Research API + `2` MCP Streamable HTTP) |

## 4. Next actions (see `docs/ROADMAP.md` for full details)

1. ~~**Wire daily cron for `tools/radar_digest.py`~~ — DONE (D81, 2026-12-13):** `ecfs-radar-daily.timer` (systemd --user, 06:30 daily, after the 05:30 ETL) runs `tools/radar_daily.sh` → `/mnt/data/_ECFS_/reports/radar-<UTC-date>.md` with a new Priority Docket Watch section covering owner-designated MB 26-263 + 25-168.
2. **Topic crosswalk + spectrum band/block mentions (D85–D89): COMPLETE.** Locked plan `docs/PLAN_TOPIC_CROSSWALK_AND_BAND_MENTIONS.md` fully implemented: Phase 0 registry parity (PR #3), Phase 1 Topic crosswalk (PR #4), Phase 2 certified Level-3 spectrum taxonomy (PR #6), Phase 3 deterministic `MENTIONS_SPECTRUM_TERM` evidence (PR #7; 47,830 edges / 1,617 filings / 9 dockets), **Phase 4 term-generic API landed** — `GET /spectrum/term/{term_id}/filings` (descendant expansion, date filter, metadata toggle default off, grouped by docket with evidence/coverage), `queries/18-spectrum-term-filings.cypher`, OBQC/tests/docs. Future ideas captured in Issue #5 (advisory candidate-generation helper for Topic vocabulary/mappings).
3. **P1.3 rescoped (D78):** bulk Tier 2 scrapes and Tier 3 single-filing individuals cancelled; any future org-only identity top-off uses Brave Search (`--provider brave`) scoped to represented/org filers + `docs/DISPLAY_NAME_CANDIDATES.csv`, preserving the Dec 20 Firecrawl quota for Hermes research.
4. **P4 — Surgical v3 revival (later):** selectively revive the privately archived v3 pipeline, resolving directly into v1 `:Filer`.

## 5. Working rules & gotchas

- **Pre-commit hook:** any commit touching code (`lib|fetch|load|tools|queries`) must also update `docs/`, `NOTES.md`, or `README.md` in the same commit.
- **Secrets:** live in `pass` (`ecfs/neo4j_password`, `ecfs/api_key`, `aws/bedrock_inference_key`, `brave_api`, `firecrawl`), never in `.env`.
- **Research API & MCP services:** user systemd units `systemctl --user restart ecfs-research.service` (`:8005`) and `ecfs-mcp.service` (`:8006`, D90, see `docs/MCP_SERVER.md`).
- **LLM endpoint (`:8011`):** default `LLM_MODEL` in `lib/config.py` is `nemochonk-nano-95b` (override URL via `ECFS_LLM_URL`; default points to `http://localhost:8011/v1/chat/completions`, 1M ctx). The old `:8009` `qwen4-35b-a3b-fp8-abliterated` config is commented out for reference. `lib/llm.py` also applies a process-wide startup ramp (`ECFS_LLM_RAMP_CALLS=8`, `ECFS_LLM_RAMP_INTERVAL=1.0`).
- **Embedding endpoint (`:8003`):** GPU host `stella_server.py` MUST keep bidirectional `Qwen2Model` attention (patched 2026-12-14). Stored `_trx` vectors live in bidirectional space — never re-index or query them with a causal-mask server. Full details in `docs/embedding.md`.
