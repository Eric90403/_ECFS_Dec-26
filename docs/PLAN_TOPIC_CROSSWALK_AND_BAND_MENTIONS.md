# Plan — Curated Topic Crosswalk (Issue #1) & Spectrum Band/Block Mention Evidence

**Status:** Locked design (2026-12-19). Phase 0 shipped in PR #3; **Phase 1
implemented (D86)**; **Phase 2 implemented (D87)**; **Phase 3 implemented
(D88)**; **Phase 4 implemented (D89)** — plan complete.

**Related:** GitHub Issue
[#1 — Design: curated cross-docket Topic crosswalk for Issue nodes](https://github.com/Eric90403/_ECFS_Dec-26/issues/1)

## Decisions locked

- **Two distinct axes:**
  - `Topic` = curated policy-question concept over docket-local `Issue` nodes
    (priority/enriched dockets only).
  - `SpectrumBand` = certified band/block/channel-subrange terms with
    deterministic filing-mention evidence (all processed dockets).
- **Bands and blocks are one taxonomic layer.** Block and sub-band definitions
  live as inline child entries in `taxonomy/spectrum_bands.yaml`; there is no
  separate band-plan layer.
- **No ULS.** No licenses, call signs, auctions, ownership, lease, or
  block-holder data; no ULS fetch or licensing datasets.
- **U.S. Table = 47 CFR § 2.106 U.S. Table of Frequency Allocations.** Use cached
  eCFR/fcctable artifacts already on disk (`us_allocations_2_106.jsonl`, eCFR
  footnotes/rule parts). No new fetch path.
- **Spectrum term matching is deterministic**, not LLM extraction. One shared
  helper is used by both extraction and the API.
- **Evidence is one edge type** from `Filing` to the matched taxonomy term with
  method, quote/span, and provenance/confidence.
- **API:** single term-generic deterministic path
  `GET /spectrum/term/{term_id}/filings`; no separate `/band/{band_id}/filings`
  endpoint and no cross-table relative findings / narrative tooling.
- **Do not add:** new fetch paths, SQL semantic-layer migration, ULS-shaped
  properties, or band-plan authority.
- **Postgres or SQLite** (not DuckDB) if a SQL read-model is ever revived.
- **Deferred:** Phase 5 SQL/Auto-Ontology work; unmapped non-priority dockets
  for the Topic crosswalk.

## Phase 0 — Integrity and registry parity (in this PR)

- Fix `dockets.yaml` registry flags to match live `Issue` spines
  (`25-306: v2_enriched: true`; include current live registry additions already
  present in the working tree: `16-142`, `26-54`, `22-459`).
- New `lib/registry.py` helpers and `tools/validate_graph.py` invariant
  **W20 `v2-enrichment-registry-parity`**: `v2_enriched: true` iff the docket
  has `Issue` nodes; fail loud on both directions of drift.
- Offline unit tests in `tests/test_registry_parity.py`.
- Refresh stale documentation snapshots from the live graph (9 enriched
  dockets, 252 Issues, 42,373 Positions, 83,233 Arguments, 9,777
  Recommendations) and record the decision in `NOTES.md`.

## Phase 1 — Issue #1 Topic crosswalk (priority dockets only) — IMPLEMENTED D86

### Artifacts
- `taxonomy/policy_topics.yaml` — certified controlled vocabulary with the
  existing governance contract (`id`, `preferred_label`, `parent`, `synonyms`,
  `scope_note`, `does_not_include`, `status`, max depth ≤ 3) plus revision /
  certification metadata.
- `taxonomy/issue_topic_map.yaml` — owner-certified mappings from real local
  issue IDs to topics (`issue_id`, `topic_id`, `match`: `exact|narrower|broader|related`,
  `primary`, `confidence`, `rationale`, `status`, `reviewed_by`, `reviewed_at`,
  `taxonomy_version`). No fuzzy auto-assignment.

### Graph
- `(:Topic {topic_id})`; uniqueness constraint on `topic_id`.
- `(:Topic parent)-[:BROADER_THAN]->(:Topic child)` — same direction as
  existing taxonomy hierarchies.
- `(:Issue)-[:MAPS_TO_TOPIC {match, primary, confidence, rationale,
  method:'curated', review_status:'certified', taxonomy_version, reviewed_by,
  reviewed_at}]->(:Topic)`.
- Local `Issue` nodes, quotes, docket-scoped IDs, and `Position` links are
  never modified or deleted.
- Loader refuses uncertified terms/mappings unless `--allow-draft`; fails loud
  on unknown `issue_id`; idempotent `MERGE`; reconciler retires/deletes curated
  edges absent from certified YAML.

### Validation & API
- Validate: duplicate `(issue_id, topic_id)`, ≤1 `primary` per issue, fixed
  `match` enum, acyclic depth ≤ 3, certified-only mappings, valid targets,
  coverage report (explicit unmapped issues within priority dockets; non-priority
  dockets deferred).
- `GET /topic/{topic_id}/positions`: issues grouped by docket with quotes,
  positions, filings, filers, and mapping rationale/confidence.
- Saved Cypher template + OBQC allowlist entry + tests + docs
  (`DATA_MODEL.md`, `HERMES_AGENT_CONTRACT.md`).

## Phase 2 — Spectrum band/block taxonomy (bands + blocks inline) — IMPLEMENTED D87

- **Single file / single validated load path:** extend
  `taxonomy/spectrum_bands.yaml` with inline child entries for bands, blocks,
  and channel sub-ranges. Fields: `id`, `preferred_label`, `parent`,
  `min_mhz`/`max_mhz` or `sub_ranges`, `synonyms`, `scope_note`,
  `does_not_include`, `status`, revision/certification metadata, and source
  references to § 2.106 slices/footnotes/rule parts.
- Update `lib/taxonomy.py` + `load/load_taxonomy.py` to support depth ≤ 3 child
  entries and block metadata on the existing taxonomy node layer (no new
  node/edge universe; no new source).
- Definitions grounded in cached § 2.106 U.S. Table artifacts; no ULS or
  holder data.
- **470–608 MHz terms:**
  - Parent `uhf-tv-470-608` (existing).
  - Child/block `uhf-tv-tband-470-512` T-Band 470–512 MHz; channel aliases
    folded into certified synonyms after verification against 47 CFR § 73.603.
  - Child/block `uhf-tv-broadcast-512-608` 512–608 MHz; channel aliases folded
    into certified synonyms after verification.
  - Explicit exclusions stay outside the parent: `ch37-608-614` (608–614 /
    Ch 37) and `band-600mhz` (614–698 / 600 MHz).
- **Docket 26-54 example terms:**
  - `band-sdars-2320-2345` (SDARS 2320–2345 MHz).
  - `band-wcs-2305-2360` parent + `wcs-a-block-2305-2310-2350-2355`,
    `wcs-b-block-2310-2315-2355-2360`, `wcs-c-block-2315-2320`,
    `wcs-d-block-2345-2350` as certified blocks grounded in § 2.106 / Part 27
    definitions. Exact paired ranges verified against **47 CFR § 27.5(a)**:
    Block A `2305–2310 / 2350–2355 MHz`, Block B `2310–2315 / 2355–2360 MHz`,
    Block C `2315–2320 MHz`, Block D `2345–2350 MHz`.
- Channel references (`Ch 14–20`, `Ch 21–36`) are certified aliases only — no
  separate band-plan layer; TV channel boundaries verified against **47 CFR
  § 73.603**.

## Phase 3 — Shared deterministic matcher + one evidence edge — IMPLEMENTED D88

- Shared helper (e.g. `lib/spectrum_match.py`):
  - Loads certified taxonomy terms; builds deterministic matchers for certified
    aliases/synonyms, numeric MHz/GHz ranges (en dash, hyphen, ranges),
    channel aliases, and context guards for ambiguous terms (`UHF`, `S-band`,
    `2.3 GHz`).
  - Returns canonical `term_id`(s), matched alias/span, method, confidence.
  - Used by both extraction and API; unit-tested for positives and adjacent
    false positives (608–614/Ch 37, 614–698/600 MHz, and overlapping larger
    ranges).
- Extraction tool `tools/extract_band_mentions.py` (backfill + incremental hook
  in the docket pipeline / daily ETL after chunk/load):
  - Deterministic only; runs over processed dockets' chunks/text (all processed
    dockets with text, staff/FCC releases included, express excluded).
  - Metadata mentions (title/description) are a separate togglable channel
    (`method='metadata_mention'`), default off.
- **One new evidence edge type:**
  `(:Filing)-[:MENTIONS_SPECTRUM_TERM {mention_id, docket, method, matched_text,
  evidence_span, chunk_id, page, confidence, review_status, extractor_version}]->(:SpectrumBand)`.
  - All taxonomy terms (band, block, sub-range) are `SpectrumBand` nodes, so
    one edge type covers every match.
  - `mention_id` is a stable hash; MERGE is idempotent; exact quote/span from
    chunk.
  - No ULS/license/holder/lease properties.
- Validation invariants: mention edges carry evidence/method/confidence/trust
  metadata; endpoints exist; terms certified; express excluded.

## Phase 4 — Deterministic API query path — IMPLEMENTED D89

- Single term-generic route:
  `GET /spectrum/term/{term_id}/filings?since=YYYY-MM-DD&until=YYYY-MM-DD&include_metadata=false`.
  - `term_id` = canonical certified taxonomy ID (lowercase kebab-case, stable
    once certified). Unknown IDs return `404`.
  - Querying a parent expands descendants deterministically (e.g.
    `uhf-tv-470-608` includes `uhf-tv-tband-470-512` and
    `uhf-tv-broadcast-512-608`), dedupes filings/evidence.
  - Filters `Filing.date_received`; `include_metadata=false` by default.
  - Returns filing metadata, docket, date, evidence quote/span, matched text,
    chunk/page, method, confidence, extractor version, grouped by docket, plus
    coverage notes (processed dockets only, express excluded, full-text vs
    metadata mix).
  - No cross-table relative findings; no separate `/band/{band_id}/filings`.
- Example calls:
  - `/spectrum/term/uhf-tv-470-608/filings?since=2025-12-19`
  - `/spectrum/term/uhf-tv-tband-470-512/filings?since=2025-12-19`
  - `/spectrum/term/wcs-c-block-2315-2320/filings?since=2025-12-19&until=2026-12-19`
  - `/spectrum/term/wcs-a-block-2305-2310-2350-2355/filings?since=2025-12-19`
  - `/spectrum/term/band-sdars-2320-2345/filings?since=2025-12-19`
  - `/spectrum/term/uhf-tv-470-608/filings?since=2025-12-19&include_metadata=true`
- Saved Cypher template + OBQC allowlist + tests + docs.

## Phase 5 — Deferred

- SQL read-model / semantic-layer experiment (PostgreSQL or SQLite only if
  revived; no DuckDB). No Auto-Ontology / SQL migration now.

## Guardrails / out of scope

- No ULS data, licenses, call signs, auctions, ownership/lease/block-holder
  data, or band-plan layer sourced outside the U.S. Table / certified taxonomy.
- Verify TV channel names/numbers from a public authoritative source before
  locking tests.
- No new fetch paths; use cached eCFR/fcctable artifacts.
- Shared matching helper only — no duplicated matching logic.
- Revision/certification fields on new taxonomy artifacts.
- Tests: offline unit tests for taxonomy validation, matching, parity, extraction
  and API query logic; live graph invariants for new edges and endpoints.
