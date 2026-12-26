# Roadmap — ECFS Knowledge Graph & Research Warehouse

**Target consumer:** Purpose-built **Hermes research agent** + **automated daily
cron policy reports** for the owner.
**North Star (D75, `docs/NORTH_STAR.md`):** Build an **active regulatory radar**
detecting longitudinal FCC licensing-philosophy shifts (exclusive vs. shared,
Primary vs. Secondary, federal-to-commercial migration, LEO/MSS/NTN evolution)
and strategic Filer stance flips / coalition realignments—anchored in primary
sources including the U.S. Table of Frequency Allocations (`47 CFR § 2.106`).
**Architectural direction (D73/D74):** Three-tier standard-only warehouse —
**v1 Neo4j metadata + Qdrant semantic retrieval + v2 structured policy
enrichment** — with Express mass comments excluded end-to-end and v3 deep
document-graph extraction removed from the public repo and kept in a private archive.

---

## P1 — `Filing` / `Filer` & Law-Firm Identity Quality (v1 Foundation)

1. **P1.1 — Loader hygiene & blank-node cleanup (W12): DONE (`ac183e6`)**
   - Promoted `is_junk_lawfirm()` into `lib/normalize.py`, guarded
     `load/load_filings.py`, purged 365,956 junk `REPRESENTED_BY` edges (incl.
     363,515 to `''`) + 20 orphan nodes, pinned with `validate_graph.py` W12.
2. **P1.2 — Law-firm identity synthesis & merges: DONE (`8fab3ff`)**
   - Added `PLLC` + dotted legal suffix folding (`NORM_VERSION="2"`).
   - Built `tools/synthesize_lawfirms.py`, reviewed 797 Firecrawl pages, and
     applied 73 verified merges (1,127 edges moved; modern successors preserved
     e.g. Dow Lohnes → Cooley LLP).
3. **P1.3 — Standard-filing `:Filer` deduplication: TIER 1+2 DONE (`c241029`)**
   - Express filings purged end-to-end (D74/W13: 317,273 express Filings +
     165,432 express-only Filers removed).
   - `tools/verify_filers.py` searched **100% of Tier 1 orgs (3,312) and
     Tier 2 multi-filing filers (11,069)** and scraped **9,280** pages (416 MB)
     before exhausting the monthly 100k Firecrawl quota.
   - `tools/synthesize_filers.py` + `aliases.csv` + `load/apply_aliases.py`
     applied **112** curated merges (403 edges moved; 0 orphans).
   - **Rescoped (D78):** Tier 2 bulk scraping and Tier 3 single-filing
     individual filers (18,049) are **cancelled** — the Dec 12 audit found
     94.9% of Tier 2 were private citizens and `synthesize_filers.py` uses
     search URLs only (0 scraped pages consumed). Any future identity top-off
     uses **Brave Search (`pass brave_api`)** scoped strictly to represented
     or org-like filers (`REPRESENTED_BY` / `ORG_RE` / high-filing non-person
     entities) plus resolving `docs/DISPLAY_NAME_CANDIDATES.csv`; Firecrawl
     is reserved for interactive Hermes research and guarded on-demand scrapes.

## P2 — V2 Structured Policy Enrichment (13 ENRICHED DOCKETS LIVE + HARDENED ORCHESTRATOR DONE)

- **13 V2-enriched dockets live (100% Mistral 5 Nano, verified 2026-12-25):**
  `16-142`, `17-200`, `22-459`, `24-99`, `24-240`, `25-110`, `25-168`, `25-240`,
  `25-306`, `25-322`, `25-331`, `26-54`, `26-263` — **455** Issues, **17,446**
  Positions, **37,458** Arguments, **11,338** Recommendations (`64,240`
  `MENTIONS_SPECTRUM_TERM` edges across `2,249` filings in `12` dockets). See
  `docs/CHECKPOINT.md` and `docs/HERMES_AGENT_CONTRACT.md` for per-docket counts.
- **Core orchestrator & salvage foundation (`D79`–`D83`):** built 9-stage
  resumable `tools/run_docket_pipeline.py` (`--auto`, `--incremental`, human
  gates, `lib/pipeline_state.py`, `dockets.yaml`), `is_commission_document()`,
  multi-attachment `docx_salvage.py` / `ocr_salvage.py`, `lib/manifest.py`,
  composite `Petition + Public Notice` `lib/anchor_docs.py`,
  `_merge_repaired_positions()` anti-bailout fix, lossless post-enrichment
  `TAKES_POSITION` alias merges, structural-boundary map-reduce in
  `tools/extract_issues.py`, LLM startup ramp in `lib/llm.py`, and GPU host
  bidirectional `Qwen2Model` attention fix in `stella_server.py` (`docs/embedding.md` §3B).
- **Topic crosswalk & spectrum mention evidence (`D85`–`D89`, `docs/PLAN_TOPIC_CROSSWALK_AND_BAND_MENTIONS.md`):**
  COMPLETE — Phases 0–4 shipped (`W20` registry parity, curated `Topic`
  crosswalk `W21`, certified Level-3 spectrum sub-bands/blocks, deterministic
  `MENTIONS_SPECTRUM_TERM` evidence `W22`, term-generic
  `GET /spectrum/term/{term_id}/filings`).
- **Truncation hardening, Mistral 5 Nano migration & surgical heal (2026-12-25, PR #14–#15):**
  - Default LLM is local `:8011` `nemochonk-nano-95b` (Mistral 5 Nano, 1M ctx,
    `--max-num-seqs 48`, MTP×3); high-concurrency bulk re-enrichment supported
    via `tools/reenrich_dockets.py` (OpenRouter `mistralai/mistral-5-nano` or
    `--backend local`, keeping `.env` untouched) and `tools/heal_truncated_windows.py`.
  - Fixed silent `finish_reason="length"` truncation (`lib/llm.py:parse_json()`
    refuses descending inside truncated outer JSON; `extract_positions.py` and
    `extract_issues.py` reject `finish_reason="length"`, escalate budgets up to
    `131,072`, default `--max-tokens 65536` / `--reasoning-effort high`).
  - Added window-level `*/w*.json` parse-error auditing, `--pending-v2-enriched`
    W20 parity during onboarding (Issue #13), and automatic `load/load_topics.py`
    restore after `--replace-docket`.
  - Re-enriched all 9 prior Qwen4 dockets + onboarded `24-240`, `24-99`,
    `17-200`, `25-240`, and ran surgical truncation healing (`+750` valid
    positions recovered; `16-142` purged ~27.4k hallucinated Qwen4 EMF spam
    positions).
- **Open follow-ups:** Issue #12 (tighten `channel_alias` matcher), Issue #11
  (backfill local Commission anchor text files), Issue #5 (advisory Topic
  candidate-generation helper), Issue #2 (review 4 deferred `22-459` law-firm
  merges).

## P3 — North Star Active Regulatory Radar (Axes 1–3) & Daily Reports

See `docs/NORTH_STAR.md` for full rationale and competency questions.

1. **P3.1 — Read-only consumption contract: DONE (`5f8081c`)**
   - Active contract at `docs/HERMES_AGENT_CONTRACT.md` covering `:8005`
     Research API routing, Qdrant `*_trx`, read-only Cypher, guardrails, and
     citation rules.
2. **P3.A — Axis 1: Cross-Docket Taxonomy & U.S. Table of Frequency Allocations (`47 CFR § 2.106`): DONE (D75)**
   - Fetched/parsed eCFR Title 47 structure JSON (`77` parts) + § 2.106 XML
     footnotes (`946`: `5.###`, `US###`, `NG###`, `G###`) via
     `fetch/fetch_ecfr_allocations.py`.
   - Parsed FCC OET `fcctable.docx` (`1,039` US Federal/Non-Federal band slices,
     `29` canonical § 2.106 services) and `fahf.docx` (`214` longitudinal
     Allocation History File amendments) via `tools/parse_allocation_docs.py`.
   - Owner + Hermes certified all four `taxonomy/*.yaml` v1.0 facets (`80`
     terms, `0` Level-2 MHz overlaps, `W6` FR crosswalk `0` unmapped across
     `21,101` FR docs), loaded into Neo4j via `load/load_taxonomy.py`, and
     pinned with `tools/validate_graph.py` W14–W16 (`17/17` invariants green).
3. **P3.B — Axis 2: Temporal & Trust-Aware Ontology: DONE (D76)**
   - Closed `W5`: tagged all `438` `AMENDED_BY` edges with `confidence`,
     `method`, and `review_status` in `load/load_truth_spine.py` and recorded
     all `109` ambiguous date+part joins explicitly on
     `RuleSection.ambiguous_amendments_json`.
   - Loaded dated corporate lineage (`taxonomy/corporate_lineage.yaml` →
     `load/load_lineage.py`: `11` certified `SUCCEEDED_BY` M&A/spin-off edges,
     `3` rebrand annotations, `40` `JOINT_MEMBER` edges stamped with trust
     metadata; zero W2 orphan Filers).
   - Loaded provenance-backed FCC Agency Policy & Allocation Signals
     (`load/load_agency_signals.py`: `125` `fahf.docx` FR matches, `446`
     `AMENDS_ALLOCATION_FOOTNOTE`, `1,318` `TOUCHES_BAND` [incl. footnote→slice
     bridge surfacing 2024 SCS/D2D R&O on `sub-1ghz`], and `733`
     `SIGNALS_PHILOSOPHY` edges across all `11/11` pillars), added longitudinal
     Cypher templates (`queries/12-*.cypher`, `queries/13-*.cypher`), and
     pinned **W17–W19** (`20/20` invariants green).
4. **P3.C / P3.2 — Axis 3: GraphRAG Endpoint, OBQC Cypher Validator & Automated Radar Digests: DONE (D77)**
   - Built `lib/obqc.py` + `POST /cypher/validate` on `:8005` validating
     read-only Cypher labels, relationship types/directions, archived
     namespaces, and property names with concrete repair hints.
   - Added `GET /band/{band_id}/trajectory`, `GET /filer/{name}/trajectory`
     (lineage + coalition + multi-filing stance-shift detection), and
     `POST /search/graphrag` (one-step Qdrant semantic search + BGE rerank +
     Neo4j canonical Filer/Proceeding/Band/Position hydration) to `:8005`.
   - Built `tools/radar_digest.py` (`P3.2`) generating deterministic Markdown
     and JSON regulatory-radar digests (focus/NTIA band policy drift, priority
     docket watch, new standard filings, multi-filing stance shifts, coalition
     activity, docket-less EDOCS Bureau actions, `:8005` health, and
     `validate_graph.py` status).
5. **P3.3 — Docket-Less FCC Bureau/EDOCS Ingestion & `:8006` MCP Sidecar: DONE (D90, D91 / PR #9–#10, #17)**
   - Shipped read-only Streamable HTTP MCP sidecar (`load/mcp_server.py`,
     `ecfs-mcp.service` on `:8006`) exposing 19 read-only tools + 4 discovery
     resources with hashed per-user Bearer auth, rate limits, heavy semaphore,
     proportional truncation, and JSONL audit logging (`docs/MCP_SERVER.md`).
   - Closed the docket-less Bureau blind spot (Issue #16, `9f32e43`): added
     `lib/edocs.py`, rate-limit/curl-rc-guarded `lib/fetch.py:fetch_with_headers()`,
     append-only `fetch/fetch_edocs.py` (`api2.fcc.gov` Bureau RSS + Daily Digest
     with 3-business-day Addenda lookback + ULS `fileNumber` / `doc-number` lookup
     under `/mnt/data/_ECFS_/raw/edocs/`), offline-replayable `load/load_edocs.py`
     (`(:Document)-[:ISSUED_BY]->(:Bureau)`, non-destructive dedup coexisting with
     `load_truth_spine.py` and `load_agency_signals.py`), read-only
     `:8005/documents/edocs{,/{doc_number}}` + MCP tools (`search_edocs_documents`,
     `get_edocs_document`), `etl_daily.sh` + `radar_digest.py` Section 6, and Gate
     **`W23`** (`24/24` invariants green; `1,325` total `TOUCHES_BAND`).

## P4 — Surgical Revival of v3 Deep Document Graph (Later)

When returning to the privately archived v3 deep document graph for nuanced technical-docket extraction with
local LLMs:
- Fix the 5 recorded defects in the v3 archive README (uppercase `identity_key`
  mismatch in `entity_registry.py`, constraint-dropping & import-time I/O in
  `load_v3_graph.py`, `strong()` org docket-gate, stale `web_verified` strings,
  and ANN/batched resolver).
- Scope extraction surgically: target high-signal technical claims/entities
  rather than materializing every chunk, paragraph, and one-off quantity as a
  Neo4j node, and bridge directly to v1 `:Filer`.
