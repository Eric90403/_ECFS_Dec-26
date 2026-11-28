# ECFS Knowledge Graph v1

Local Neo4j knowledge graph of the FCC policy universe — proceedings, filings,
filers, rulemakings, rule sections, statutes, bureaus — with a Federal
Register / eCFR truth spine, daily ETL, and a read-only research API for AI
agents. Plan: `~/.local/share/kilo/plans/1795807766453-ecfs-graph-v1-plan.md`.

Terminology: **standard** filings = parties with standing (individual Filing
nodes); **express** filings = mass comments (aggregated into `Campaign` nodes
at >= threshold, default 25). "Beard entities" (front groups) are v2 — funding
truth is NOT in FCC primary sources.

## Layout

| Path | What |
|---|---|
| `~/_ECFS_/` (this dir) | Code: `lib/` (fetch client, config, text_hash, ER), `fetch/` (API→raw-cache workers), `load/` (raw-cache→Neo4j MERGE loaders), `queries/` (saved Cypher), `NOTES.md`, `README.md` |
| `/mnt/data/_ECFS_/raw/` | Append-only raw cache: `{source}/{YYYY-MM-DD}/` JSON as returned; probe archive in `raw/probe/2026-11-28/` |
| `/mnt/data/_ECFS_/neo4j/` | Neo4j 5 Community + GDS data dir |
| `/mnt/data/_ECFS_/backups/` | `neo4j-admin database dump` outputs |
| `/mnt/data/_ECFS_/logs/` | ETL logs (systemd units write here) |

Discipline mirrors `/mnt/data/README.md`: numbered decisions in NOTES.md,
raw caches kept, loaders idempotent, failures loud (systemd unit state, never
silently swallowed). Fetch is decoupled from load — a Neo4j outage never
re-fetches; a re-run of any loader is a no-op on loaded data.

## Truth spine

RIN-keyed Rulemaking layer (FR API) resolves multi-docket/legacy-child
confusion; `(Rulemaking)-COMPRISES→(Docket)` and `(Docket)-RELATED_TO→(Docket)`
edges come ONLY from co-appearance in primary documents, with provenance.
Rule sections (eCFR) chain: R&O → FR final rule → eCFR amendment record →
current 47 CFR text. FR + eCFR are Sources of Truth; ECFS/EDOCS provide the
FCC-side document chain.

## Services

`neo4j-ecfs.service` (7474/7687, heap 3G + page cache 2G caps — coexists with
the /mnt/data RAG stack), research API `ecfs-research.service` (:8005, read
only), systemd timers for the five ETL workers (see plan table).

## Status

Task-0 probe complete — see NOTES.md D1–D13 before touching the API
(Akamai header gate, broken date filters, express text field location, EDOCS
reality). Nothing else is implemented yet; ordered tasks 1–12 in the plan.
