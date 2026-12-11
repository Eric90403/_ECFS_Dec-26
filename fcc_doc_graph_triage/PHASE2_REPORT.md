# Phase 2 — Global candidate review & drift reconciliation

**Date:** 2026-12-10  
**Scope:** 374 single-mention global candidates + the 13 bundle-only canonical
IDs found after Phase 1. No auto-assert of single-mention entities.

## Step 0 — bundle/registry drift (resolved)

All 13 canonical IDs referenced by bundles but absent from the registry were
reconciled:

- **11 re-pointed** to their existing registry targets (the mention table already
  proved the target): WT Docket 24-240 → `proceeding:rm-11989…`, VINS, CARMEN+ →
  `carmen-utc`, Two-Line Element set, NRG Energy, CBRS band, NextNav petition
  document, Xona, Part 27 rules, and multilateration → NextNav M-LMS.
- **2 suffix topic IDs renamed** to clean IDs (reference-station networks,
  light-touch regulatory regime).
- **1 topic created**: `topic:gps-resiliency-and-redundancy` — it had been
  mis-aliased to `topic:gnss-jamming-and-spoofing`; the bogus alias was removed
  from both the alias table and the target's alias list.
- **2 zero-mention orphans deleted**: `technology:multilateration-pnt-technique`,
  `technology:nuclear-detonation-detection-system-nds`.
- 30/50 bundle/resolution files re-pointed. **Bundle IDs absent from the
  registry: 0.**

## Step 1 — 373 global candidates

- Embedded all 373 against 164 asserted entities of the same type.
- 84 pairs above cosine 0.80 were LLM-adjudicated (Ergo) with hard rules against
  merging different subsections, EO/ITU numbers, frequencies, organizations, or
  person names.
- LLM result: **370 keep, 2 merge, 1 reject.**
- Final decisions after human review:
  - **Applied 1 merge:** `technology:cellular-based-positioning` → asserted
    `technology:cellular-pnt` (same concept).
  - **Kept distinct:** `organization:trinity-broadcasting-network-r-d-lab` — an
    internal unit of TBN, not an alias; merging would lose the lab concept.
  - **Kept (reject deferred):** `organization:university-transportation-center`
    — generic program category, but rejecting needs a clean path that removes
    role/relation edges; left as a candidate.
- The remaining 372 are recorded `keep` (single-mention, real entities; no
  evidence for assert/merge). Full table: `GLOBAL_CANDIDATE_DECISIONS.md`.

## Final state

| Metric | Value |
|---|---:|
| Registry canonicals | 1,090 |
| Candidates | 926 (global 372 = 371 review + 1 keep; filing 554) |
| Graph entities (asserted / candidate / needs-review) | 164 / 897 / 14 |
| Entity scope (global / filing) | 721 / 354 |
| Orphans / duplicate canonicals | 0 / 0 |
| Unresolved mentions | 7 |
| Bundle IDs missing from registry | 0 |

Residual: 10 dangling role aliases (`role:founder-originator`,
`role:domain-owner`, `role:university-transportation-center`) are pre-existing
and belong to the role layer (Phase 5).

## Artifacts

- `tools/reconcile_v3_drift.py`, `tools/triage_global_candidates.py`,
  `tools/adjudicate_global_candidates.py`, `tools/apply_global_decisions.py`
- `DRIFT_RECONCILE_REPORT.md`, `GLOBAL_CANDIDATE_TRIAGE.md`,
  `GLOBAL_CANDIDATE_DECISIONS.md` (+ JSON variants)
- `global_decisions_apply_report.json`

## Next

- Phase 3: keep the 554 filing-scoped candidates scoped; dictionary-only
  promotion of topics/metrics.
- Phase 4: web verification of the 372 keep + 10 needs-review, only with a
  trusted provider/official URLs.
- Phase 5: add a registry/bundle parity check to CI; decide role-alias cleanup
  and whether to promote official single-mention entities.
