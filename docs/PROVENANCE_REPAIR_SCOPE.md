# Provenance repair scope — NULL `filer_name_raw` on FILED_BY / REPRESENTED_BY

**Status: EXECUTED 2026-12-04 ~15:38 PST (owner approval; ran per this scope).**

## Result (executed 2026-12-04)

- Pre-run backup: `neo4j-20261204-153711.dump`.
- Raw map: 391,556 ids, 0 conflicts (assertion passed).
- FILED_BY: **3,711/3,711 repaired**, 0 skipped. REPRESENTED_BY: **573/573 repaired**, 0 skipped.
- NULL-raw edges remaining: **0 / 0**. Spot-check 10/10 match raw records.
- `validate_graph.py` 8/8; `pytest tests/` 38/38 (loader idempotent — repairs persist across re-runs).
- Note: first attempt failed on a payload-type bug (tuples vs maps) — atomic, no writes; fixed and rerun.

---

## Problem

- 3,711 `FILED_BY` edges (0.96% of 386,112) and 573 `REPRESENTED_BY` edges
  (0.15% of 375,362) carry `filer_name_raw = NULL`.
- DATA_MODEL.md: both edge types keep `filer_name_raw` — the raw ECFS filer
  string. NULL = lost provenance.

## Cause (assessed)

- **Confirmed:** pre-D51 `apply_aliases.py` moved edges with
  `DELETE fb CREATE (fl)-[:FILED_BY]->(c)` — no property copy. Every edge
  redirected during today's three apply runs lost its raw name. Evidence:
  ANTENNA MAN submission 1060663787156 (the 'Antenna Man LCC' edge is now
  NULL); all 573 NULL REPRESENTED_BY edges are exactly the kept edges of the
  573 deduped parallel pairs (every one a redirect loss).
- The D51 rewrite preserves `filer_name_raw` on moves — no future loss from
  this path.
- Some FILED_BY NULLs may predate today (legacy paths); the repair is
  cause-agnostic.

## Source of truth (scanned read-only 2026-12-04)

- `/mnt/data/_ECFS_/raw/ecfs-filings/**/*.jsonl` — 91 files, 1,286,116
  records, **391,556 distinct submission ids**, **0 name conflicts** across
  snapshots (~3.3 snapshots per id from cross-filing/refetches; identical
  names everywhere). 391,553 ids have non-empty `filers[0].name`.
- Loader semantics: one `FILED_BY` edge per filing, for `filers[0]`
  (`load_filings.py`: `filer_raw = filers[0].name`). Graph confirms the
  single-filer model: all 386,112 filings have exactly 1 distinct filer.

## Repair yield (measured, not estimated)

| edge type | NULL-raw | repairable | missing from raw | empty filers |
|---|---|---|---|---|
| FILED_BY | 3,711 | **3,711 (100%)** | 0 | 0 |
| REPRESENTED_BY | 573 | **573 (100%)** | 0 | — |

## Algorithm

1. One pass over raw jsonl → map `sid -> (filers[0].name, lawfirms[0].name)`;
   first-wins with a **loud conflict assertion** (measured: 0 conflicts; a
   future refetch introducing one must fail, not guess).
2. Batched property SETs (UNWIND, ~1,000/batch), edges only — no topology:
   - `FILED_BY` where raw IS NULL ← `map[sid][0]`
   - `REPRESENTED_BY` where raw IS NULL ← `map[sid][1]`
3. Ids absent from raw / empty names: leave NULL, report counts (measured 0).

## Verification

- NULL-raw counts → 0 (or the reported remainder)
- `validate_graph.py` 8/8; `pytest tests/` 38/38
- Loader idempotency unaffected: `ON CREATE SET` does not fire on existing
  edges → repaired raws **persist across ETL re-runs**
- Spot-check 10 repaired edges against their raw records
- Pre-run backup: `load/backup_db.sh` (readiness poll, ~12s)

## Rollback

Pre-repair dump in `/mnt/data/_ECFS_/backups/` (nightly, keep-14).

## Risk / effort

- **Risk: low** — property-only updates; no node/edge creation or deletion;
  no key changes; no alias-table interaction.
- **Effort:** scan ~2–4 min + SETs ~1 min + verification ~5 min ≈ **15 min**.
- **Open questions: none** — coverage 100%, conflicts 0. Execute on approval.

## Notes

- The 3 raw ids with empty `filers[0].name` are not in the current NULL-raw
  set; they would be skipped-and-counted if they ever appear.
- Truncated display names (faithful to truncated keys) are a separate,
  owner-decision item — see `docs/DISPLAY_NAME_CANDIDATES.csv` and the D51
  addendum 2 in NOTES.md.
