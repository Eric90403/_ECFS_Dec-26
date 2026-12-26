# CHECKPOINT — start here

**Written:** 2026-12-26 (UTC). **Repo:** `<repo>`.
**Active branch:** `master` (`9f32e43`).
**Background jobs:** none running.

This file is the "start here" handoff for a fresh session. It is overwritten at
each checkpoint. For the multi-step engineering plan, see `docs/ROADMAP.md` and
`docs/NORTH_STAR.md`.

---

## 1. One-line state

**Active Regulatory Radar (North Star Axes 1–3) + Docket-Less FCC Bureau/EDOCS Ingestion (`D91`) + Read-Only MCP Sidecar (`:8006`) + 13 Mistral 5 Nano V2-Enriched Dockets are live on `master`:** standard-only v1 Neo4j warehouse + certified cross-docket taxonomy & `47 CFR § 2.106` U.S. Table of Frequency Allocations (`1,039` slices, `955` footnotes) + daily FCC EDOCS Bureau RSS / Daily Digest / ULS `fileNumber` ingestion (`65` docket-less EDOCS docs + `2` in-place EDOCS-enriched ECFS docs, `87` `ISSUED_BY` edges [`84` EDOCS + `3` ECFS-enriched], `W23` green) + temporal corporate lineage & FCC agency policy signals + Qdrant/BGE one-step GraphRAG & OBQC Cypher validator on `:8005` (`18` routes) + Streamable HTTP MCP server on `:8006` (`19` tools) + hardened Mistral 5 Nano V2 enrichment across **13 dockets** (`0` Qwen4 nodes remaining).

## 2. Recent milestones on `master` (2026-12-13 – 2026-12-26)

| Work | Commit / PR | Verified state |
|---|---|---|
| P3.A–C / D75–D77 — Certified Taxonomy, § 2.106 Allocations, Lineage, Agency Signals, OBQC, GraphRAG & Radar Digest | `43bdd8b`, `1825b1d`, `319f0c1` | Loaded certified v1.0 `taxonomy/*.yaml` + eCFR Title 47 (`77` `RulePart`s, `955` `AllocationFootnote`s, `1,039` `AllocationSlice`s, `29` `RadioService`s, `W6` FR crosswalk), W5 trust metadata, `11` `SUCCEEDED_BY` edges, `1,318` FR/FAHF `TOUCHES_BAND`, `733` `SIGNALS_PHILOSOPHY`, `:8005` OBQC / trajectories / GraphRAG, and daily `tools/radar_digest.py` (`ecfs-radar-daily.timer`). |
| P2 / D79–D83 — Docket Orchestrator, Map-Reduce Issue Spine & Bidirectional Stella Fix | `cda8eea`, `267f066`, `5a35568` | Unified `<repo>/venv`; built 9-stage `tools/run_docket_pipeline.py` (`--auto`, `--incremental`, human gates), composite `Petition + Public Notice` anchor discovery (`lib/anchor_docs.py`), structural-boundary map-reduce in `tools/extract_issues.py`, and patched GPU host `stella_server.py` for bidirectional `Qwen2Model` attention (`docs/embedding.md` §3B). |
| Topic Crosswalk & Spectrum Band Mentions (D85–D89) | PR #3–#7 | Added `W20` registry parity (`dockets.yaml`), curated `Topic` crosswalk (`load/load_topics.py`, `W21`), Level-3 spectrum sub-bands/blocks (`51` `SpectrumBand` nodes), deterministic `MENTIONS_SPECTRUM_TERM` evidence (`W22`), and `GET /spectrum/term/{term_id}/filings`. |
| Read-Only Streamable HTTP MCP Sidecar (`:8006`, D90) | PR #9, PR #10 | Deployed `load/mcp_server.py` (`ecfs-mcp.service`) exposing read-only tools (now `19`) + 4 discovery resources (`ecfs://contract`, `ecfs://dockets`, `ecfs://taxonomy/spectrum`, `ecfs://taxonomy/topics`), hashed per-user Bearer auth (`tools/mcp_tokens.py`), rate limits, heavy semaphore, proportional multi-list truncation, and JSONL audit log (`docs/MCP_SERVER.md`). |
| Issue #13 — W20 Pending Onboarding Parity | PR #14 (`685119c`) | `stage_load_and_verify()` passes `--pending-v2-enriched <docket>` to `validate_graph.py` and persists `v2_enriched: true` only after load + validation + `:8005` live smoke verification succeed. |
| Truncation Hardening, Full Mistral 5 Nano Migration & Surgical Heal | PR #15 (`c2a71fd`) | Fixed silent `finish_reason="length"` truncation (`lib/llm.py:parse_json()` refuses descending into truncated outer JSON; `extract_positions.py` & `extract_issues.py` reject `finish_reason="length"` and escalate budgets up to `131,072`; defaults `--max-tokens 65536`, `--reasoning-effort high`). Added window-level `*/w*.json` parse-error auditing and automatic `load/load_topics.py` restore after `--replace-docket`. Added `tools/reenrich_dockets.py` (OpenRouter `mistralai/mistral-5-nano` or local `:8011` vLLM) and `tools/heal_truncated_windows.py` (`+750` valid positions recovered). Onboarded `24-240`, `24-99`, `17-200`, `25-240` and re-enriched all 9 prior Qwen4 dockets (13/13 dockets now 100% Mistral 5 Nano; `16-142` purged ~27.4k hallucinated Qwen4 EMF spam positions). |
| Issue #16 / D91 — Docket-Less FCC Bureau/EDOCS Ingestion (Bureau RSS, Daily Digest & ULS `fileNumber` Lookup) | PR #17 (`9f32e43`) | Added `lib/edocs.py` (depth-aware HTML/XML/TXT parsers, W6 crosswalk, verbatim ordering-clause excerpting), `lib/fetch.py:fetch_with_headers()` (curl exit-code guard + `x-ratelimit-*` backoff), append-only `fetch/fetch_edocs.py` (`/mnt/data/_ECFS_/raw/edocs/` with SHA-256 manifests), offline-replayable `load/load_edocs.py` (`(:Document)-[:ISSUED_BY]->(:Bureau)`, non-destructive dedup coexisting with `load_truth_spine.py`), read-only `:8005/documents/edocs{,/{doc_number}}` + `:8006` MCP tools (`search_edocs_documents`, `get_edocs_document`), `etl_daily.sh` + `radar_digest.py` Section 6, and Gate `W23`. Verified live: `0011022019` → `DA-25-535` (WTB MO&O, 0 fabricated dockets) + `DOC-412634` (Report No. 19674), `DA-24-776`/`FCC-25-20` enriched in place (0 duplicates). |

## 3. Verified system baseline (2026-12-26)

| Check | Value |
|---|---|
| Neo4j v1 core (`tools/sync_doc_counts.py`) | **20,514** Proceedings · **76,361** Standard Filings · **33,711** Filers · **21,703** Documents (`21,101` FR · `536` ECFS · `65` EDOCS · `1` owner; `67` EDOCS-enriched; `87` `ISSUED_BY` = `84` on 65 EDOCS docs + `3` on 2 ECFS-enriched docs) · **7,807** Rulemakings · **29** Bureaus · **0** Express Filings |
| Neo4j v2 enrichment (**13** dockets, 100% Mistral 5 Nano: `16-142`, `17-200`, `22-459`, `24-99`, `24-240`, `25-110`, `25-168`, `25-240`, `25-306`, `25-322`, `25-331`, `26-54`, `26-263`) | **455** Issues · **17,446** Positions · **37,458** Arguments · **11,338** Recommendations |
| Qdrant `_trx` collections (**15** active bidirectional Stella collections, **330,419** points total) | `fcc_docs_trx` **3,230** · `fcc_16_142_trx` **265,655** · `fcc_22_459_trx` **12,103** · `fcc_24_240_trx` **10,727** · `fcc_17_200_trx` **8,918** · `fcc_25_306_trx` **8,437** · `fcc_25_110_trx` **7,875** · `fcc_25_331_trx` **3,954** · `fcc_26_54_trx` **2,933** · `fcc_25_180_trx` **2,316** · `fcc_24_99_trx` **2,050** · `fcc_25_322_trx` **972** · `fcc_25_168_trx` **713** · `fcc_26_263_trx` **473** · `fcc_25_240_trx` **63** |
| Neo4j taxonomy & § 2.106 (`P3.A–B`, D87/D91) | **51** SpectrumBands (`5` macro + `40` Level-2 + `6` Level-3 sub-bands/blocks) · **1,039** AllocationSlices · **29** RadioServices · **955** AllocationFootnotes (`946` eCFR + `9` FAHF) · **77** RuleParts · **15** Technologies · **11** LicensingPhilosophies · **4** Topics (`6` `MAPS_TO_TOPIC`) · **342** `HAS_SLICE` · **11** `SUCCEEDED_BY` · **50** `JOINT_MEMBER` · **1,325** `TOUCHES_BAND` (`1,318` FR/FAHF + `6` EDOCS + `1` EDOCS-enriched ECFS) · **733** `SIGNALS_PHILOSOPHY` |
| Filing spectrum mentions (D88) | **64,240** `MENTIONS_SPECTRUM_TERM` edges · **2,249** filings · **12** processed dockets · metadata channel off (0 live hits) |
| `tools/validate_graph.py` | **VALIDATION PASSED** (**24/24** invariants green: W1–W3, schema, reconcile, hash, W9–W23) |
| Offline unit tests (`python -m pytest --ignore=tests/test_loaders.py --ignore=tests/test_service.py --ignore=tests/test_mcp_service.py`) | **362 tests** *(note: `test_config_enrichment.py` expects localhost defaults when `.env` overrides `ECFS_EMBED_URL`/`ECFS_RERANK_URL`)* |
| Live Research API & MCP smoke tests (`tests/test_service.py` on `:8005`, `tests/test_mcp_service.py` on `:8006`) | **13 passed, 0 failed** (`11` Research API + `2` MCP Streamable HTTP) |

## 4. Open backlog (GitHub issues & roadmap)

1. **Issue #12:** Tighten spectrum `channel_alias` matcher to exclude medical/hyphenated false positives (e.g. `'Three-channel 24-h'`).
2. **Issue #11:** Backfill local Commission anchor text files for remaining v2-enriched dockets.
3. **Issue #5 / #1:** Advisory candidate-generation helper for Topic vocabulary and `Issue → Topic` mappings (currently 5/455 issues mapped).
4. **Issue #2:** Review 4 deferred law-firm merge candidates on `22-459` (plus `docs/DISPLAY_NAME_CANDIDATES.csv`).
5. **P4 — Surgical v3 revival (later):** selectively revive privately archived v3 deep document extraction, resolving directly into v1 `:Filer`.

## 5. Working rules & gotchas

- **Pre-commit hook:** any commit touching code (`lib|fetch|load|tools|queries`) must also update `docs/`, `NOTES.md`, or `README.md` in the same commit.
- **Secrets:** live in `pass` (`ecfs/neo4j_password`, `ecfs/api_key`, `aws/bedrock_inference_key`, `brave_api`, `firecrawl`, `openrouter/hermes`), never in `.env`.
- **Research API & MCP services:** user systemd units `systemctl --user restart ecfs-research.service` (`:8005`) and `ecfs-mcp.service` (`:8006`, D90, see `docs/MCP_SERVER.md`).
- **LLM endpoints (`:8011` local default / optional OpenRouter burst):**
  - Default `LLM_MODEL` in `lib/config.py` is `nemochonk-nano-95b` on GPU host `:8011` (vLLM TP2, 1M ctx, `--max-num-seqs 48`, MTP×3, 250 W cap; override via `ECFS_LLM_URL`). `lib/llm.py` applies a startup ramp (`ECFS_LLM_RAMP_CALLS=8`, `ECFS_LLM_RAMP_INTERVAL=1.0`).
  - For high-concurrency bulk re-enrichment, `tools/reenrich_dockets.py` and `tools/heal_truncated_windows.py` default to OpenRouter `mistralai/mistral-5-nano` (key from `pass show openrouter/hermes`, scoped to child env so `.env` stays on local `:8011`; pass `--backend local` to run on `:8011`).
  - Extraction defaults: `--reasoning-effort high` and `--max-tokens 65536` (auto-escalating up to `131,072` on `finish_reason="length"`).
- **Embedding endpoint (`:8003`):** GPU host `stella_server.py` MUST keep bidirectional `Qwen2Model` attention (patched 2026-12-14). Stored `_trx` vectors live in bidirectional space — never re-index or query them with a causal-mask server. Full details in `docs/embedding.md`.
