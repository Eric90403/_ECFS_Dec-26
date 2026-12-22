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

## P2 — V2 Structured Policy Enrichment (`16-142`, `22-459`, `25-110`, `25-168`, `25-306`, `25-322`, `25-331`, `26-263`, `26-54` & Orchestrator): 9 ENRICHED DOCKETS LIVE + ORCHESTRATOR DONE

- Fixed `extract-v4` span-dict support in `tools/canonicalize_recommendations.py`
  and `load/load_enrichment.py`, fixed `chunk_numbered()` 1-indexed `\f` page
  tracking (`151 → 0` null-page chunks), and added `--workers` + `--max-inflight`
  continuous-batching concurrency to `tools/extract_positions.py`.
- Synced the 2 Dec 10 standard filings (`26110086963` LoRa Alliance,
  `26110086964` One Ministries → `7,901` chunks / `7,875` Qdrant points across
  `269` party filings) and extracted all **269/269** standard party filings
  (incl. targeted 42-filing retry recovering `+488` valid positions).
- Loaded full `25-110-paragraph` into Neo4j: **38 Issues, 3,825 Positions,
  9,077 Arguments, 1,698 Recommendations** (`265/269` party filings with ≥1
  Position; `94.5%` valid-position rate); `validate_graph.py` `20/20` green
  (incl. `W9–W11`); `:8005` v2 & trajectory endpoints live (`NextNav` 347
  positions / 8 stance shifts; `GPSIA` 86 positions / 11 stance shifts).
- **End-to-End Docket Orchestrator & `MB 26-263` Full Docket Live (`D80`, `tools/run_docket_pipeline.py`):**
  built 9-stage resumable orchestrator + `--incremental` autonomous monitor
  runner (`lib/pipeline_state.py`, `dockets.yaml`), `is_commission_document()`
  for `is_staff_upload=0` FCC releases, multi-attachment `docx_salvage.py` /
  `ocr_salvage.py`, `lib/manifest.py` deduplication, bureau-aware chunk
  citations, composite Petition+PN `lib/anchor_docs.py` + `:Issue`
  `source_doc`/`anchor_ref`, `tools/select_pilot_sids.py`, anti-bailout repair
  preservation (`_merge_repaired_positions()`), and lossless post-enrichment
  `TAKES_POSITION` alias merges (`load/apply_aliases.py`).
- **Completed full `MB 26-263` (*5G Broadcast TV*) & `MB 25-168` (*HC2 5G Broadcast LPTV*) onboarding:**
  - **`26-263` (`29/29` party filings):** **23** Issues · **325** Positions
    (`99.4%` valid) · **608** Arguments · **132** Recommendations
    (`fcc_26_263_trx` = `473` Qdrant points).
  - **`25-168` (`50/50` party filings, `3` OCR + `2` DOCX salvaged):** **24**
    Issues · **365** Positions (`99.2%` valid) · **685** Arguments · **126**
    Recommendations (`fcc_25_168_trx` = `713` Qdrant points).
  - Cross-docket `/filer/{name}/trajectory` rollups now span `25-110`, `25-168`,
    and `26-263` (`HC2` `113` pos; `XGN GLOBAL` `112` pos; `NAB` `110` pos;
    `Sinclair` `49` pos; `LPTVBA` `48` pos; `One Ministries` `42` pos; `5GBC`
    `38` pos).
- **Map-reduce issue extraction, truncation guard, LLM startup ramp & `SB 25-306` (`D82`, 2026-12-14):**
  `tools/extract_issues.py` now automatically chunks oversized anchors
  (`> 180k` chars) along structural boundaries (`--chunk-chars` default
  `120,000`, `--overlap-chars` `2,000`, `--workers` `4`) and runs a
  stanceability-based reduce synthesis (no arbitrary issue-count target) that
  emits `issues_meta.json` + `issue_candidates_map.json`; `--no-chunk`
  refuses silent truncation unless `--allow-truncation` is explicit, and
  `tools/run_docket_pipeline.py` revokes `--auto` issue_spine approval if
  coverage is incomplete (`< 100%`, truncated, or failed chunks). `lib/llm.py`
  adds a process-wide startup ramp (`ECFS_LLM_RAMP_CALLS=8`,
  `ECFS_LLM_RAMP_INTERVAL=1.0`) and default `LLM_MODEL` is
  `qwen4-35b-a3b-fp8-abliterated`. Onboarded `SB 25-306` (Space Modernization,
  210-page `FCC-25-69` NPRM = `870,896` chars → `35` Issues, `252/252` party
  filings): `1,894` Positions, `5,753` Arguments, `1,463` Recommendations,
  `8,437` Qdrant points (`fcc_25_306_trx`).
- **`MB 25-322` onboarding + Stella bidirectional-attention fix (`D83`, 2026-12-14/15):**
  fixed GPU host `stella_server.py` to run bidirectional `Qwen2Model` attention
  (`is_causal=False` + `create_bidirectional_mask`), re-embedded all 6 `_trx`
  collections (`21,700` points) + all 5 `issue_vectors.json` caches, and
  onboarded `MB 25-322` (`DA-25-961` public notice → `23` Issues, `42/42`
  filings, `471` Positions, `1,226` Arguments, `296` Recommendations, `972`
  Qdrant points). See `docs/embedding.md` §3B.
- Next: locked plan `docs/PLAN_TOPIC_CROSSWALK_AND_BAND_MENTIONS.md` (D85–D89) **COMPLETE** — Phase 0–4 done (registry parity, Topic crosswalk, certified Level-3 spectrum sub-bands/blocks, deterministic `MENTIONS_SPECTRUM_TERM` evidence, term-generic `GET /spectrum/term/{term_id}/filings`). Live graph has Issue spines for 9 enriched dockets (`16-142`, `22-459`, `25-110`, `25-168`, `25-306`, `25-322`, `25-331`, `26-263`, `26-54`; 252 Issues, 42,373 Positions). Future optional work: Issue #5 advisory candidate-generation helper.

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
     and JSON regulatory-radar digests (focus/NTIA band policy drift, new
     standard filings, multi-filing stance shifts, coalition activity, `:8005`
     health, and `validate_graph.py` status).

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
