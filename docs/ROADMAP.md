# Roadmap — ECFS Knowledge Graph & Research Warehouse

**Target consumer:** Purpose-built **Hermes research agent** + **automated daily
cron policy reports** for the owner.
**Architectural direction (D73/D74):** Three-tier standard-only warehouse —
**v1 Neo4j metadata + Qdrant semantic retrieval + v2 structured policy
enrichment** — with Express mass comments excluded end-to-end and v3 deep
document-graph extraction archived in `archive/v3/` for surgical revival later.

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
3. **P1.3 — Standard-filing `:Filer` deduplication: IN PROGRESS (`16e8746`)**
   - Express filings purged end-to-end (D74/W13: 317,273 express Filings +
     165,432 express-only Filers removed; 32,430 standard non-law-firm Filers
     remain).
   - `tools/verify_filers.py` running in background across Tier 1 (3,312
     org-like, search 100% done, scraping in progress) → Tier 2 (11,069
     multi-filing), with Tier 3 (18,049 single-filing) optional before the
     **2026-12-20** Firecrawl credit reset.
   - Next: synthesize captured `:Filer` evidence + deterministic v2/`identity_key`
     clusters into `aliases.csv`, resolve `docs/DISPLAY_NAME_CANDIDATES.csv`,
     and apply via `load/apply_aliases.py`.

## P2 — V2 Structured Policy Enrichment (`25-110` & Priority Dockets): PILOT DONE (`5f8081c`)

- Fixed `extract-v4` span-dict support in `tools/canonicalize_recommendations.py`
  and `load/load_enrichment.py`.
- Loaded `25-110-paragraph` into Neo4j: **38 Issues, 355 Positions, 1,130
  Arguments, 182 Recommendations**; `validate_graph.py` W9–W11 pass against
  real nodes; `:8005` v2 endpoints live.
- Future: expand full 272-filing `25-110` extraction or add next priority
  docket (e.g. `22-459` QRR) using the same pipeline.

## P3 — Hermes Research Agent Contract & Automated Daily Reports

1. **P3.1 — Read-only consumption contract: DONE (`5f8081c`)**
   - Active contract at `docs/HERMES_AGENT_CONTRACT.md` covering `:8005`
     Research API routing, Qdrant `*_trx`, read-only Cypher, guardrails, and
     citation rules.
2. **P3.2 — Automated daily cron report generator: NEXT**
   - Build daily policy digest on top of Tier 1 v1 deltas (new standard filings
     in priority dockets, notable filers/counsel, FR/eCFR rule changes) +
     `:8005` health / `validate_graph.py` status.

## P4 — Surgical Revival of v3 Deep Document Graph (Later)

When returning to `archive/v3/` for nuanced technical-docket extraction with
local LLMs:
- Fix the 5 recorded defects in `archive/v3/README.md` (uppercase `identity_key`
  mismatch in `entity_registry.py`, constraint-dropping & import-time I/O in
  `load_v3_graph.py`, `strong()` org docket-gate, stale `web_verified` strings,
  and ANN/batched resolver).
- Scope extraction surgically: target high-signal technical claims/entities
  rather than materializing every chunk, paragraph, and one-off quantity as a
  Neo4j node, and bridge directly to v1 `:Filer`.
