# Architecture — ECFS Knowledge Graph & Research Warehouse

Status: living document. Decisions live in `../NOTES.md` (D-series, append
only); this document describes the system as built and links every design
point to its decision number.

## Three-tier warehouse model (D73)

1. **Tier 1 — Warehouse (v1, Neo4j + raw cache, 100% of tracked dockets):**
   Metadata for proceedings, filings, filers, law firms, bureaus, and the
   FR/eCFR truth spine. Scales to 100k–1M+ filings; powers automated daily
   reports and the `:8005` Research API.
2. **Tier 2 — Semantic Retrieval (Qdrant, 100k+ filings):**
   Paragraph/citation-anchored filing chunks embedded on a dedicated GPU host (`*_trx`
   collections; see `docs/embedding.md`). Full text stays in Qdrant/raw cache,
   never materialized as Neo4j nodes.
3. **Tier 3 — Structured Policy Enrichment (v2, priority dockets):**
   `Issue` → `Position` → `Recommendation` / `Argument` (verbatim quotes +
   chunk provenance) attached directly to v1 `Filing`/`Filer`.
   Experimental v3 deep document-graph extraction has been removed from the
   public repo and is kept only in a private archive.

## Principles (all load-bearing, all verifiable)

1. **Raw cache is append-only truth.** (One documented exception: the
   owner-ordered D41 scope purge removed six out-of-scope docket caches —
   an explicit decision, never routine deletion.) Every API response is written to disk
   verbatim before any processing (D1 probe discipline). Loaders read only
   raw caches; no loader ever re-fetches. A Neo4j outage never loses fetched
   data; a fetch outage never corrupts loaded data.
2. **Fetch and load are decoupled processes.** Workers fetch; loaders MERGE.
   Either can crash independently; both are resumable.
3. **Every loader is idempotent.** MERGE on natural keys everywhere. Re-runs
   are no-ops on loaded data (validated by double-run during build).
4. **Every derived artifact is versioned and re-derivable.** `norm_version`
   and `TEXT_HASH_SPEC_VERSION` pin normalization; campaigns are recomputed
   from scratch (they are derived, not cached); the ER alias table is a
   git-versioned CSV.
5. **Failures are loud.** HTTP-200 text error bodies from ECFS raise
   (`lib/fetch.py`); silent-skip paths (identical-timestamp blocks,
   fallback-drain collapse) raise with record counts; systemd units go
   `failed` instead of swallowing errors.
6. **No title parsing, no inferred edges without provenance.** Docket
   membership, rulemaking grouping and document relationships come from
   primary-source fields or explicit joins, each carrying a source tag.
   Text-mined signals (chunks_meta) are used only for CITES, never as
   assignments (D27).

## Component map

```
                 fcc.gov (Akamai-fronted)         federalregister.gov
                 ┌──────────────────────┐         ecfr.gov
                 │ ecfsapi.fcc.gov      │         (open APIs)
                 │ publicapi.fcc.gov/ecfs│
                 │ api2.fcc.gov (RSS)   │
                 │ www.fcc.gov/edocs    │
                 │ docs.fcc.gov         │
                 └──────────┬───────────┘
                            │  lib/fetch.py
                            │  - pinned browser headers (D1)
                            │  - token-bucket pacing 0.5s + x-ratelimit awareness (D25/D91)
                            │  - Akamai cooldown ladder 60→900s
                            ▼
 /mnt/data/_ECFS_/raw/      APPEND-ONLY RAW CACHE
   ecfs-proceedings/{date}/proceedings.jsonl (+COMPLETE)
   ecfs-filings/{docket}/{date}.jsonl (+.state.json watermark)
   ecfs-filing-text/{date}.jsonl (+.errors.jsonl sidecar, D29)
   edocs/{rss,daily-digest,file-search,doc-search,doc-pages,attachments}/ (+SHA-256 manifests, D91)
   fr/{date}/fr-docs.jsonl (+.manifest.json per-year counts, D28)
   ecfr/{date}/sections.jsonl
   ecfr_allocations/{date}/     (Title 47 structure JSON + § 2.106 XML footnotes, D75)
   allocations/                 (FCC OET fcctable.docx, fahf.docx + parsed JSONL, D75)
   probe/2026-11-28/            (task-0 evidence)
                            │
                            ▼  load/*.py  (MERGE, idempotent) + taxonomy/*.yaml
 ┌───────────────────────────────────────────────────────────┐
 │ Neo4j 5.26 Community + GDS 2.20                           │
 │ 127.0.0.1:7474/7687 — neo4j-ecfs.service                  │
 │ heap 3g / pagecache 2g / data /mnt/data/_ECFS_/neo4j      │
 │ graph: see docs/DATA_MODEL.md                             │
 └───────────────────────────┬───────────────────────────────┘
                             │ bolt, READ-only sessions (+ Qdrant :6333 / BGE :8004)
                             ▼
 FastAPI research API :8005 — ecfs-research.service
   /health
   /rulemaking/{key}/dossier   /docket/{id}/dossier
   /filer/{name}/profile       /rule/{section}/history
   /coalition/{seed}           (GDS Louvain + PageRank, per-request UUID projection)
   /docket/{id}/positions      /filer/{name}/positions
   /issue/{issue_id}/landscape (v2 enrichment layer)
   /band/{band_id}/trajectory  /filer/{name}/trajectory  (D76/D77 longitudinal)
   /cypher/validate            /search/graphrag          (D77 OBQC & GraphRAG)
   /topic/{topic_id}/positions /spectrum/term/{id}/filings
   /docket/{id}/anchor         /docket/{id}/topic-census
   /documents/edocs            /documents/edocs/{doc_number}   (D91 docket-less EDOCS)
                             │ HTTP loopback (127.0.0.1:8005)
                             ▼
 Streamable HTTP MCP sidecar :8006 — ecfs-mcp.service (D90/D91)
   POST /mcp (19 read-only tools + 4 discovery resources; Bearer auth, rate limits, JSONL audit)
   GET  /healthz (unauthenticated liveness probe)
```

## Fetch discipline

- **Headers (D1).** All fcc.gov hosts require Chrome UA + `Accept` +
  `Accept-Language` + `Accept-Encoding` sent through curl (Python urllib is
  denied even with matching headers). `lib/fetch.py` is the only fetch path.
- **Pacing (D25).** Process-global token bucket, 0.5s between requests.
  Akamai denials are retryable with escalating 60/120/240/600/900s cooldowns.
  **One summary walker and one express worker at a time, never both at full
  tilt.** Five concurrent workers tripped sustained-denial mode on day one.
- **Degradation retries (D35).** ECFS intermittently answers valid queries
  with "Parameters incorrectly formatted" (400 or 200+text) in bursts;
  fetch() retries those on 30→300s ladders ("Failed to get filing" on a
  short 10→30s ladder — it doubles as the legit missing-id response), so a
  degraded window costs minutes, not a docket (D31 + watermark resume).
- **Watermark walk (D26).** Filings walk on `date_submission` (NOT
  `date_received`): ES enforces offset+limit ≤ 10,000, and comment-deadline
  batches share one identical `date_received` timestamp (a 10k+ block in
  16-106 is undrainable by offset). `date_submission` is distinct per filing.
  Date filters only work as `date_submission=[gte]X[lte]Y` — `[since]`/
  `[until]` return a bare "Failed to get filing" (HTTP 200!) and are banned.
- **Block drain cascade.** Tail identical-timestamp block → offset paging in
  exact `[ts,ts]` window → if the offset cap looms, drain by
  `date_disseminated` watermark → else raise loudly with the skip count.
- **Resume semantics.** `.state.json` carries (walk-field, watermark,
  record count). A `done` state still re-walks from the watermark on later
  runs — that is the daily incremental sync; a walk-field change resets the
  watermark (D26). Duplicate lines across runs/strategies are expected and
  safe (loaders MERGE by natural key).

## Services and schedules

| Unit | Kind | When | What |
|---|---|---|---|
| `neo4j-ecfs.service` | service | always | Neo4j 5.26 + GDS 2.20, bind 127.0.0.1 |
| `ecfs-research.service` | service | always | read-only Research API :8005 (18 research routes + `/health`) |
| `ecfs-mcp.service` | service | always | read-only Streamable HTTP MCP sidecar :8006 (`load/mcp_server.py`, D90/D91) |
| `ecfs-etl-daily.timer` → `.service` | oneshot | 05:30 | filings walk (resumable), FR sync, load_filings, EDOCS RSS/Daily Digest sync & load (D91), validation suite (campaign step disabled, D38) |
| `ecfs-radar-daily.timer` → `.service` | oneshot | 06:30 | daily regulatory-radar digest (`tools/radar_daily.sh`, Priority Docket Watch `26-263` + `25-168` [D81] & Docket-Less EDOCS Bureau Actions Section 6 [D91]) |
| `ecfs-etl-weekly.timer` → `.service` | oneshot | Mon 04:30 | proceedings refresh, eCFR section sync, truth-spine reload |
| `ecfs-backup.timer` → `.service` | oneshot | 03:30 | stop neo4j → `neo4j-admin dump` → start; keep 14 |

Scripts: `fetch/etl_daily.sh`, `fetch/etl_weekly.sh`, `load/backup_db.sh`
(logs → `/mnt/data/_ECFS_/logs/etl-*.log`, run log `etl-run.log`). ETL logging
is unbuffered (D44) — the fetch log always shows the current docket; a
per-docket ladder failure (rc 2) logs WARN and the run continues (one bad
docket never skips the load+validate of the rest).

## Query-layer rules

- **Express exclusion (D36, D38, D74 — owner directive):** Express mass
  comments are excluded end-to-end across fetch (`express_comment=0`), load
  (`load_filings.py` skips `express_comment == 1`), and Neo4j (`W13` asserts
  `0` express `Filing` nodes). Every `:Filing` in the warehouse is a
  `kind='standard'` filing by a party with standing.
- **Docket priority (D37) & declarative registry (D80):** `tools/priority_dockets.py`
  derives the MB/broadcast/cable docket ranking from the truth spine (47 CFR
  parts 73/74/76/78/79); `dockets.yaml` enrolls V2/active-radar dockets into
  `fetch_filings_docket.py --starter` without editing Python lists.

## End-to-End V2 Docket Orchestration (D80)

`tools/run_docket_pipeline.py <docket>` (`lib/pipeline_state.py`) drives any
docket through 9 resumable stages (`preflight` → `v1_ingest` → `entity_hygiene`
→ `fetch_and_salvage` → `chunk_and_index` → `issue_spine` → `pilot_extract` →
`full_extract` → `load_and_verify`):

- **Composite anchor discovery (`lib/anchor_docs.py`):** auto-detects both
  traditional `NOI`/`NPRM` proceedings (`fcc_rulemaking`) and **Petition +
  Public Notice** proceedings (`petition_public_notice`, e.g., `MB 26-263`),
  running text salvage (`tools/docx_salvage.py` + `tools/ocr_salvage.py`)
  *before* issue extraction so salvaged Petition text is paired cleanly with the
  downloaded Public Notice (`source_doc` + `anchor_ref` on `:Issue`).
- **Commission-document hygiene (`lib/normalize.py:is_commission_document`):**
  catches EDOCS-injected FCC/Bureau releases arriving with `is_staff_upload=0`
  so bureaus never materialize as party `:Filer` nodes (`W2`).
- **Lossless deferred ER (`load/apply_aliases.py`):** `entity_hygiene` verifies
  docket filers/law firms via Brave Search + zero-credit Wikipedia API and
  defers merges by default; `move_member_edges()` migrates `TAKES_POSITION`,
  `JOINT_MEMBER`, `SUCCEEDED_BY`, and `FORMERLY_KNOWN_AS` alongside `FILED_BY` /
  `REPRESENTED_BY` so post-enrichment merges are order-independent.
- **Human onboarding, `--auto` unattended onboarding & `--incremental` monitor mode:**
  default onboarding exits `10` (`EXIT_WAITING_GATE`) at `issue_spine`
  (required) and `pilot_eval` (skippable via `--skip-pilot`). Passing `--auto`
  auto-approves `issue_spine` and skips `pilot_extract` to run Stages 0–8 in a
  single zero-pause invocation (while keeping all quality, backup, `24/24`
  graph-invariant, and `:8005` checks active, passing `--pending-v2-enriched`
  during W20 validation, restoring curated `MAPS_TO_TOPIC` edges via
  `load/load_topics.py` after `--replace-docket`, and marking `v2_enriched: true`
  in `dockets.yaml` only after all checks pass). If issue-spine extraction was
  truncated or covered <100% of the anchor (`issues_meta.json`), `--auto`
  approval is revoked and the stage pauses at the `issue_spine` gate. Once
  onboarded, `--incremental` re-runs delta ingestion, `--reuse-vectors` Qdrant
  indexing, dynamic-queue extraction (`--workers`, `--max-inflight`),
  canonicalization, and Neo4j MERGE with zero human blocking and without
  stopping `neo4j-ecfs.service`.
- **Issue-spine extraction (`tools/extract_issues.py`):** anchors larger than
  `--max-source-chars` (default `180,000`) automatically use full-coverage
  structural-boundary map-reduce (`--chunk-chars` `120,000`, `--overlap-chars`
  `2,000`, `--workers` `4`) then a stanceability-based reduce synthesis; no
  issue-count target. `--no-chunk` refuses silent truncation unless
  `--allow-truncation` is passed. Audits land in `issues_meta.json` and
  `issue_candidates_map.json`.
- **Truncation hardening & window-level audits (`lib/llm.py`, `tools/extract_positions.py`, `tools/extract_issues.py`, `tools/run_docket_pipeline.py`):**
  `chat()` returns `finish_reason`; `parse_json()` refuses to descend inside
  unclosed/truncated outer JSON objects so length-truncated arrays can never
  silently degrade to a single inner position. Both extractors reject
  `finish_reason="length"` and auto-escalate token budgets up to `131,072`
  (defaults `--max-tokens 65536`, `--reasoning-effort high` for positions)
  before stepping down reasoning effort on fallback. `audit_extractions()`
  inspects window subfiles (`*/w*.json`) as well as top-level `<sid>.json`,
  failing the quality gate if `window_parse_errors > 0`.
- **Bulk re-enrichment & surgical healing (`tools/reenrich_dockets.py`, `tools/heal_truncated_windows.py`):**
  resumable tools supporting OpenRouter (`mistralai/mistral-5-nano`, key read
  at runtime from `pass show openrouter/hermes`, scoped to child processes so
  `.env` stays on local `:8011`) or `--backend local`. Both archive prior
  extractions before re-running, retry parse errors at filing/window granularity,
  canonicalize with `--fresh`, restore `MAPS_TO_TOPIC`, and run `validate_graph.py`.
- **LLM client (`lib/llm.py`):** default `LLM_MODEL` is
  `nemochonk-nano-95b` on GPU host `:8011` (vLLM TP2, 1M ctx, `--max-num-seqs 48`,
  MTP×3; Mistral tokenizer rejects `chat_template_kwargs`; `reasoning_effort`
  supports `low`/`high`/`max`); a process-wide startup ramp staggers the first
  `ECFS_LLM_RAMP_CALLS=8` calls by `ECFS_LLM_RAMP_INTERVAL=1.0` seconds to warm
  vLLM prefix cache.
- **Embeddings (`:8003`):** GPU host `stella_server.py` requires bidirectional
  `Qwen2Model` attention (patched 2026-12-14; `docs/embedding.md` §3B). All
  `*_trx` collections are built in that bidirectional vector space.

## Test + validation gates (D48, D53, D73–D91)

- `venv/bin/python -m pytest -q --ignore=tests/test_loaders.py --ignore=tests/test_service.py --ignore=tests/test_mcp_service.py` —
  362 offline unit/regression tests (normalization v2 + `is_junk_lawfirm` +
  `is_commission_document`, `identity_key`, EDOCS RSS/Daily Digest/search/full-page
  parsing, dedupe & path-guarded excerpting, Research API Cypher/GDS contracts,
  MCP sidecar auth/rate-limit/truncation/CLI tests, OBQC validator, taxonomy & § 2.106 parsers, Brave/Wikipedia/Firecrawl
  guardrails, lossless ER merge, multi-attachment salvage, composite anchor
  discovery, stratified pilot sampling, map-reduce issue extraction, LLM startup
  ramp & truncation guards, and pipeline orchestrator). Fast (~4s).
- `venv/bin/python -m pytest tests/test_service.py tests/test_mcp_service.py -q` — 11 live Research API
  smoke tests against `:8005` + 2 live Streamable HTTP MCP smoke tests against `:8006` (13 total).
- `venv/bin/python tools/validate_graph.py` — 24 graph invariants (W1–W3,
  schema, raw-subset reconciliation, hash determinism, W9–W11 v2 provenance,
  W12 empty/junk filer+lawfirm hygiene, W13 zero express filings, W14–W16
  certified taxonomy/§ 2.106/W6 crosswalk, W17–W19 W5 trust metadata, temporal
  corporate lineage, agency-signal provenance, W20–W22 registry/topic/spectrum
  mention provenance, W23 EDOCS document integrity & zero-duplicate dedup).
- `validate_graph.py` runs nightly at the end of `etl_daily.sh` (blocking) — a
  red gate means the run's loads are NOT to be trusted.

## Validation gates (run before trusting any load)

1. Per-docket count == ECFS `aggregations.express_comment` sum, split by
   express/standard (this caught the block-drain drop: 03-185 was 580 vs 627).
2. Loader double-run: node counts unchanged.
3. Hash determinism: re-hash N raw text rows, compare to graph.
4. Truth-spine spot checks: 73.3572 chain includes 82 FR 18240; QRR
   dockets resolve to `22-459` via FR doc `2025-20001`.
5. ER precision: top-30 REVIEW_PAIR sample, obvious-same rate (D24 baseline).

## Recovery

- Graph lost → latest `backups/neo4j-*.dump` restore, replay loaders
  (idempotent) against raw caches.
- Raw cache intact is the invariant; caches live on `/mnt/data` (separate
  volume from code at `~/_ECFS_`).
