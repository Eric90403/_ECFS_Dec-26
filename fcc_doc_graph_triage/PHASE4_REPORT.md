# Phase 4 — ECFS API verification (official source)

**Date:** 2026-12-10  
**Source:** FCC ECFS public API (`publicapi.fcc.gov/ecfs`), three registered
keys (`ecfs/key1..3`) round-robin, paced at 1.1s; no general web search, no
crawling, no invented URLs.

## Method

- Organization/Person: exact `filings?filers.name=<name>`; on a miss, a
  free-text `q="<name>"` fallback.
- Proceeding: `proceedings?name=<docket>`; text fallback.
- Technology/Standard/Band/LegalAuthority: free-text `q="<name>"` (weak).

Strong evidence = exact ECFS filer match or docket match. Weak = the term appears
in ECFS text. No entity was auto-asserted.

## Raw results (372 candidates)

| Result | Count |
|---|---:|
| Exact filer / docket match | 99 (54 Organization, 40 Person, 5 Proceeding) |
| Text hit in ECFS | 164 |
| No ECFS hit | 108 |
| Error (retry later) | 1 (`FCC Knowledge Database (KDB) guidance`) |

## Identity policy (conservative)

Exact name matches in other dockets do not prove the corpus individual is the
same, so:

- **ecfs_filer_match (63):** 54 Organizations + 5 Proceedings + 4 Persons whose
  matched filing lists WT Docket 25-110 (Donald Paul Smith, Dennis Akos, John
  Raquet, William Burruss).
- **ecfs_filer_other (36 persons):** exact ECFS filer match in a different
  docket; kept as candidates with the evidence recorded for validation.
- **text_hit (164) / none (108) / error (1):** kept as candidates with
  `verification_status` recorded; no status promotion.

## Graph enrichment

Every candidate in a bundle now carries `verification_status`,
`verification_source='fcc_ecfs_api'`, and `verification_ref` (e.g.
`filing:26110085368` or `proceeding:25-110`). 63 entities are `ecfs_filer_match`.
Reloaded all 25 filings; QA: 0 orphans, 0 duplicates, 7 unresolved.

## Final state

| Metric | Value |
|---|---:|
| Registry canonicals | 1,090 |
| Candidates | 863 (global 309 = 308 review + 1 keep; filing 554) |
| Graph entities | 164 asserted / 63 ecfs_filer_match / 835 candidate / 13 needs-review |
| Verification status (registry) | verified 63, ecfs_filer_other 36, text_hit 164, none 108, error 1 |
| Entity scope (global / filing) | 721 / 354 (pre-Phase-3) |

## Caveats

- Snapshot note: Phase 3 later set Document to `shared` and moved Product/
  Dataset to filing; current scope is 535 global / 149 shared / 391 filing and
  candidates are 851. See `PHASE3_REPORT.md`.

- ECFS presence is official filing evidence, not an entity's own website URL.
  General web verification (official URLs) remains deferred/gated.
- 36 persons matched in other dockets; validate before relying on them.
- The one error is a Standards text query; retry with a simpler query later.

## Artifacts

- `tools/verify_global_candidates_ecfs.py` (`--chunk`, resumable,
  `--apply-only`)
- `ECFS_VERIFICATION.md` / `ecfs_verification.json` (per-candidate evidence)
- Backups: `backups/phase4-<ts>/`
