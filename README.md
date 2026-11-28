# ECFS Knowledge Graph v1

Local Neo4j knowledge graph of the FCC policy universe — proceedings, filings,
filers, rulemakings, rule sections, statutes, bureaus — with a Federal
Register / eCFR truth spine, daily ETL, and a read-only research API for AI
agents. Plan: `~/.local/share/kilo/plans/1795807766453-ecfs-graph-v1-plan.md`.

Terminology: **standard** filings = parties with standing (individual Filing
nodes); **express** filings = mass comments (aggregated into `Campaign` nodes
at ≥ threshold, default 25). "Beard entities" (front groups) are v2 — funding
truth is NOT in FCC primary sources.

## Documentation index

| Doc | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | system map, principles, fetch discipline, services/schedules, validation gates, recovery |
| [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) | full node/edge catalog, keying rules, normalization specs, provenance rules, known-wrong table (W1–W8) |
| [`docs/PROGRESS.md`](docs/PROGRESS.md) | task ledger 0–12 with evidence, deferred list, open owner decisions, session log |
| [`NOTES.md`](NOTES.md) | decision log D1–D29 (append-only) + task-0 probe record |
| [`queries/`](queries/) | 10 saved Cypher queries (analysis starter kit) |

## Layout

| Path | What |
|---|---|
| `~/_ECFS_/` (this dir) | Code + docs: `lib/` (fetch client, config, text_hash, normalize, ER), `fetch/` (workers), `load/` (loaders, research API, backup), `queries/`, `docs/` |
| `/mnt/data/_ECFS_/raw/` | Append-only raw cache: `{source}/{YYYY-MM-DD}/`; probe archive `raw/probe/2026-11-28/` |
| `/mnt/data/_ECFS_/neo4j/` | Neo4j 5.26 data dir |
| `/mnt/data/_ECFS_/opt/` | neo4j-5.26 + GDS 2.20 jar + Temurin 21 |
| `/mnt/data/_ECFS_/backups/` | `neo4j-admin database dump` outputs (keep 14) |
| `/mnt/data/_ECFS_/logs/` | ETL + service logs (incl. neo4j logs) |

Discipline mirrors `/mnt/data/README.md`: numbered decisions in NOTES.md,
raw caches kept verbatim, loaders idempotent, failures loud. Fetch is
decoupled from load — a Neo4j outage never re-fetches; a fetch outage never
corrupts loaded data.

## Truth spine

RIN-keyed Rulemaking layer (FR API) groups multi-docket/legacy-child filings;
no-RIN FCC docs stay per-doc (`fronly:`) until an owner-approved clustering
derivation (D15/D28). `(Rulemaking)-COMPRISES→(Docket)` and
`(Document)-IN_PROCEEDING→(Docket)` come only from primary-source fields or
header-derived curated mappings, with provenance tags. Rule sections chain:
R&O → FR final rule → eCFR amendment record → current 47 CFR text.
**FR + eCFR are Sources of Truth; the sausage is made at the FCC.**

## Services

| Unit | Port / schedule | Role |
|---|---|---|
| `neo4j-ecfs.service` | 7474/7687 (127.0.0.1) | graph, heap 3g + pagecache 2g |
| `ecfs-research.service` | :8005 | read-only research API |
| `ecfs-etl-daily.timer` | 05:30 | filings walk + FR sync + loads + campaigns |
| `ecfs-etl-weekly.timer` | Mon 04:30 | proceedings + eCFR + spine reload |
| `ecfs-backup.timer` | 03:30 | Neo4j dump (stop/dump/start), keep 14 |

## Status snapshot (2026-11-28, mid-grind)

Tasks 0–4, 7–11 done; task 5 grind running (11/18 dockets complete and
reconciled exactly; 18-152/16-106/16-42 in flight; 17-108/14-28 deferred by
plan); campaigns activate when the express grind reaches deadline waves.
Full ledger: `docs/PROGRESS.md`. Before touching the API read NOTES.md D1,
D5, D25, D26 — the Akamai gate, date-filter syntax, pacing rules and walk
key are all empirical findings, not guesses.
