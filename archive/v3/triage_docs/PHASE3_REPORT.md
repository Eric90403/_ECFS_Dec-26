# Phase 3 — filing-scoped candidates

**Date:** 2026-12-10  
**Policy:** keep filing-scoped by default; no global promotion; only
dictionary-known terms are asserted, and their scope stays `filing`.

## Scope correction (important)

The loader's fallback `GLOBAL_TYPES` wrongly included **Document, Product,
Dataset**, so 186 nodes were being treated as global against the agreed policy.
Phase 3 wrote explicit `scope` into every bundle and aligned the loader fallback.
Result: **Document (149)** moves to a new **`shared`** scope (cross-filing
anchors); **Product (29) + Dataset (8) = 37** move to filing. Total 186 nodes
corrected: global 721 -> **535**, shared 0 -> **149**, filing 354 -> **391**.
(Organizations, Persons, Technologies, Bands, Standards, Legal Authorities,
Proceedings stay global.)

## Dictionary additions (6)

- Base station loading factor (Metric)
- Spectrum sharing and coexistence (Topic)
- Adjacent channel interference (Topic)
- Monte Carlo simulation (Method)
- Adjacent Channel Leakage Ratio (ACLR) (Metric)
- Coverage radius (Metric)

Added to `sandbox/dictionary.json` `known_entities`.

## Promoted (dictionary-known; scope stays filing)

| type | name | id |
|---|---|---|
| Metric | Base station loading factor | `metric:base-station-loading-factor` |
| Topic | Spectrum sharing and coexistence | `topic:spectrum-sharing-and-coexistence` |
| Topic | Adjacent channel interference | `topic:adjacent-channel-interference` |
| Method | Monte Carlo simulation | `method:monte-carlo-simulation` |
| Metric | Adjacent Channel Leakage Ratio (ACLR) | `metric:adjacent-channel-leakage-ratio-aclr` |
| Metric | Coverage radius | `metric:coverage-radius` |

Each is `asserted`, `scope='filing'`, with
`scope_note='filing-scoped; not eligible for global promotion (Phase 3)'`.
No filing-scoped entity was promoted to global.

## Pruned (unreferenced, zero-mention, non-role)

- `document:onenav-inc-notice-of-oral-ex-parte-communication-october-1-2025`
- `document:comments-of-neology-inc-rm-11989-september-2024`
- `method:niell-mapping-functions-vmf1-gmf`
- `topic:spectrum-access-for-pnt-services-topic`
- `document:reply-comments-of-the-connected-devices-for-america-coalition-wt-docket-no-25-11`
- `program:fcc-broadband-data-collection-bdc`

(51 zero-mention **roles** are by design — role mentions are stored in bundles,
not the registry mention table — and were not pruned.)

## Checks

- Within-filing duplicate name/type groups: **0**.
- Roles: 53 role canonicals used in bundles; 29 org-qualified, 24 generic. Not
  merged across organizations; generic roles deferred to Phase 5.
- `Building entry loss` already had an asserted Metric; its Topic duplicate was
  left as a candidate (not promoted) to avoid a cross-type duplicate.
- Scope present on every entity (`scope` + `scope_note` in bundles, loader reads
  them; fallback aligned). Document = `shared`; Product/Dataset = `filing`.

## Final state

| Metric | Value |
|---|---:|
| Registry canonicals | 1,084 |
| Candidates | 851 (global 309 = 308 review + 1 keep; shared 149; filing 393) |
| Graph entities | 170 asserted / 63 ecfs_filer_match / 829 candidate / 13 needs-review |
| Entity scope (global / shared / filing) | 535 / 149 / 391 |
| Within-filing duplicates | 0 |
| Orphans / duplicate canonicals | 0 / 0 |

## Artifacts

- `tools/phase3_filing_scoped.py`
- `phase3_report.json`, `PHASE3_REPORT.md`
- Backups: `backups/phase3-<ts>/`
