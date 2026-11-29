# Architecture — ECFS Knowledge Graph v1

Status: living document. Decisions live in `../NOTES.md` (D-series, append
only); this document describes the system as built and links every design
point to its decision number.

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
                 │ docs.fcc.gov         │
                 └──────────┬───────────┘
                            │  lib/fetch.py
                            │  - pinned browser headers (D1)
                            │  - token-bucket pacing 0.5s (D25)
                            │  - Akamai cooldown ladder 60→900s
                            ▼
 /mnt/data/_ECFS_/raw/      APPEND-ONLY RAW CACHE
   ecfs-proceedings/{date}/proceedings.jsonl (+COMPLETE)
   ecfs-filings/{docket}/{date}.jsonl (+.state.json watermark)
   ecfs-filing-text/{date}.jsonl (+.errors.jsonl sidecar, D29)
   fr/{date}/fr-docs.jsonl (+.manifest.json per-year counts, D28)
   ecfr/{date}/sections.jsonl
   probe/2026-11-28/            (task-0 evidence)
                            │
                            ▼  load/*.py  (MERGE, idempotent)
 ┌───────────────────────────────────────────────────────────┐
 │ Neo4j 5.26 Community + GDS 2.20                           │
 │ 127.0.0.1:7474/7687 — neo4j-ecfs.service                  │
 │ heap 3g / pagecache 2g / data /mnt/data/_ECFS_/neo4j      │
 │ graph: see docs/DATA_MODEL.md                             │
 └───────────────────────────┬───────────────────────────────┘
                             │ bolt, READ-only sessions
                             ▼
 FastAPI research API :8005 — ecfs-research.service
   /rulemaking/{key}/dossier   /docket/{id}/dossier
   /filer/{name}/profile       /rule/{section}/history
   /coalition/{seed}  (GDS Louvain + PageRank, on-demand projection)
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
| `ecfs-research.service` | service | always | read-only API :8005 |
| `ecfs-etl-daily.timer` → `.service` | oneshot | 05:30 | filings walk (resumable), FR sync, load_filings, validation suite (campaign step disabled, D38) |
| `ecfs-etl-weekly.timer` → `.service` | oneshot | Mon 04:30 | proceedings refresh, eCFR section sync, truth-spine reload |
| `ecfs-backup.timer` → `.service` | oneshot | 03:30 | stop neo4j → `neo4j-admin dump` → start; keep 14 |

Scripts: `fetch/etl_daily.sh`, `fetch/etl_weekly.sh`, `load/backup_db.sh`
(logs → `/mnt/data/_ECFS_/logs/etl-*.log`, run log `etl-run.log`). ETL logging
is unbuffered (D44) — the fetch log always shows the current docket; a
per-docket ladder failure (rc 2) logs WARN and the run continues (one bad
docket never skips the load+validate of the rest).

## Query-layer rules

- **Express omission (D36, owner directive):** every analytical path —
  research API endpoints, `queries/*.cypher` — filters `kind='standard'`;
  express data surfaces only via Campaign aggregates. Verified in code.
- **Express detail fetches retired (D38, owner scope correction):** nothing
  fetches express `text_data` — the fetchers were deleted and the campaign
  step disabled in the daily ETL; `compute_campaigns.py` is an on-demand
  tool for the 14,332 cached texts. Express metadata (summary records +
  `kind='express'` Filing nodes) stays in scope.
- **Docket priority (D37):** `tools/priority_dockets.py` derives the
  MB/broadcast/cable docket ranking from the truth spine (47 CFR parts
  73/74/76/78/79); re-run as the FR spine grows.

## Test + validation gates (D48)

- `venv/bin/python -m pytest tests/ -q` — 18 tests: unit (normalization
  specs), service (all API endpoints + 404s), loaders (idempotency no-op,
  staff-FILED_BY zero, hash re-derivation). Must pass clean.
- `venv/bin/python tools/validate_graph.py` — 8 graph invariants (below).
- Both run nightly at the end of `etl_daily.sh` (blocking) — a red gate
  means the run's loads are NOT to be trusted.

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
