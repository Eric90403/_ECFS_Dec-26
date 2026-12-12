# Roadmap — ECFS Knowledge Graph & Research Warehouse

**Target consumer:** Purpose-built **Hermes research agent** + **automated daily
cron policy reports** for the owner.
**Architectural direction (D73):** Three-tier warehouse — **v1 Neo4j metadata +
Qdrant semantic retrieval + v2 structured policy enrichment** — with v3 deep
document-graph extraction archived in `archive/v3/` for surgical revival later.

---

## P1 — `Filing` / `Filer` & Law-Firm Identity Quality (v1 Foundation)

Goal: bring `:Filer` (both parties and `kind='law_firm'`) to gold-standard
identity hygiene so every dossier, coalition, and daily report is trustworthy.

1. **Loader hygiene & blank-node cleanup (W12):**
   - Guard `load/load_filings.py` against empty/whitespace strings and ECFS
     junk/address fragments (`is_junk()` from `tools/verify_lawfirms.py`) on
     both `filers[]` and `lawfirms[]`.
   - Prune the existing blank `Filer {norm_key: '', kind: 'law_firm'}` node
     (608 NAB filings currently linked to `''`) and add a `validate_graph.py`
     invariant asserting zero empty-key Filers.
   - Adopt `identity_key()` (trailing-acronym strip for party types, Move 2)
     consistently in v1 normalization once `NORM_VERSION` is bumped.
2. **Law-firm identity synthesis (from Move 1 evidence):**
   - Synthesize the **797 captured law-firm web pages**
     (`/mnt/data/_ECFS_/identity/lawfirms/`) into structured identity decisions:
     canonical name, aliases, renames (e.g. Wiley Rein & Fielding → Wiley Rein),
     and mergers/dissolutions (e.g. Dow Lohnes → Cooley, 2014).
   - Feed approved mappings into `aliases.csv` and apply via `load/apply_aliases.py`.
3. **Cross-docket `:Filer` deduplication (same quality bar as law firms):**
   - Run the Firecrawl search-then-batch-scrape harness on the **4,926
     near-duplicate filer clusters** before the **2026-12-20** monthly credit
     reset (94,072 credits remaining).
   - Resolve `docs/DISPLAY_NAME_CANDIDATES.csv` (392 display/raw mismatches) and
     apply verified aliases + coalition `JOINT_MEMBER` edges cleanly.

## P2 — V2 Structured Policy Enrichment (`25-110` & Priority Dockets)

1. Decide which `25-110` extraction batch (`enrichment/25-110/` vs
   `25-110-xhigh/` vs `25-110-paragraph/`) is the canonical pilot set.
2. Run `tools/canonicalize_recommendations.py --docket 25-110` and
   `load/load_enrichment.py --docket 25-110` so `Issue`, `Position`,
   `Recommendation`, and `Argument` go live in Neo4j and `validate_graph.py`
   W9–W11 execute against real nodes.
3. Verify `/docket/25-110/positions`, `/filer/{name}/positions`, and
   `/issue/{id}/landscape` on `:8005`.

## P3 — Hermes Research Agent Contract & Automated Daily Reports

1. Define a clean, stable read-only tool contract for Hermes combining:
   - `:8005` Research API (dossiers, profiles, coalitions, rule history, positions)
   - Qdrant semantic search (`*_trx` collections) with reranking
   - Curated Cypher templates (`queries/*.cypher`)
2. Build the automated daily cron report generator on top of Tier 1 v1 deltas
   (new filings by priority docket, notable filers/counsel, FR/eCFR rule changes).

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
