# v3 Graph QA — all 25 filings

Namespace: `:FCCDocGraphV3` / `FDG3*`; v1 `:FCCDocGraph` untouched.

## QA gate

| Check | Result |
|---|---:|
| Orphans | 0 |
| Mentions without RESOLVES_TO | 9 (7 unresolved + 2 rejected roles) |
| Candidate / ecfs_filer_match / asserted / needs-review entities | 829 / 63 / 170 / 13 |
| Claims without ABOUT/ASSERTED_BY | 4 |
| Claims / positions without document | 0 / 0 |
| Duplicate name+type+org / role name+type groups | 0 / 5 (Phase 5) |
| Defective asks | 2 |
| SAME_FILING / SAME_PROCEEDING | 25 / 1 |
| Entity scope global / shared / filing | 535 / 149 / 391 |

## Phase 1 cleanup (2026-12-10)

- 5 recurring type-suffix canonicals renamed to clean IDs and promoted to
  `asserted`: Global Positioning System (GPS), Radio Frequency Identification
  (RFID), Mintz, Russell Fox, Iridium Satellite Time and Location.
- `technology:positioning-navigation-and-timing-services` merged into the
  asserted `technology:positioning-navigation-and-timing-pnt`; bundle-only
  `...positioning-navigation-and-timing` and `...iridium-satellite-time-and-location-stl`
  variants reconciled to their kept IDs.
- `proceeding:wt-docket-no-25-110` promoted to `asserted`.
- `technology:nationwide-full-power-5g-wireless-broadband-network` retained as a
  distinct `Technology` (`subtype='Network'`, `needs_review`), **not** merged
  into NextNav's proposed `technology:nextnav-5g-nr-based-3d-pnt-service`
  (umbrella nationwide 5G class vs. NextNav's instance).
- 0 stale suffix IDs remain for the Phase 1 set; 42/50 bundle/resolution files
  rewritten to the kept canonical IDs; registry canonicals 1,093 -> 1,092.
- Full report: `gold_v3/CLEANUP_REPORT.md`.

## Phase 2 — global candidate review (2026-12-10)

- Reconciled all 13 bundle-only canonical IDs: 11 re-pointed to existing registry
  targets, 2 suffix topic IDs renamed, 1 topic created
  (`topic:gps-resiliency-and-redundancy`, correcting a bad GNSS-jamming alias),
  2 zero-mention orphans deleted. **Bundle IDs absent from the registry: 0.**
- Embedded 373 global candidates against 164 asserted entities; LLM-adjudicated
  the 84 plausible pairs. Result: 370 keep, 2 merge, 1 reject. Applied 1 merge
  (`cellular-based-positioning` -> asserted `cellular-pnt`); kept the TBN R&D lab
  distinct; deferred the generic UTC reject.
- All 372 current global candidates have a recorded `keep` decision. No
  single-mention entity was auto-asserted.
- Reports: `DRIFT_RECONCILE_REPORT.md`, `GLOBAL_CANDIDATE_TRIAGE.md`,
  `GLOBAL_CANDIDATE_DECISIONS.md`.

## Phase 4 — ECFS API verification (2026-12-10)

- Verified 372 global candidates against the official FCC ECFS API (three
  round-robin keys, 1.1s pacing; no crawling or invented URLs).
- Raw: 99 exact filer/docket matches (54 Organization, 40 Person, 5 Proceeding),
  164 text hits, 108 none, 1 error.
- Conservative identity rule: **63 ecfs_filer_match** = 54 Organizations + 5
  Proceedings + 4 Persons matched in WT Docket 25-110. 36 persons matched only in
  other dockets stay candidates (`ecfs_filer_other`); text/none/error stay
  candidates with evidence. No auto-assert.
- Bundles now carry `verification_status/source/ref`; report:
  `PHASE4_REPORT.md`, `ECFS_VERIFICATION.md`.

## Phase 3 — filing-scoped candidates (2026-12-10)

- Added 6 dictionary entries and promoted only their canonicals (asserted, scope
  stays filing): base-station loading factor, spectrum sharing and coexistence,
  adjacent-channel interference, Monte Carlo simulation, ACLR, coverage radius.
- Pruned 6 unreferenced zero-mention non-role rows. 51 zero-mention roles are by
  design (role mentions live in bundles) and were kept.
- **Scope correction:** loader `GLOBAL_TYPES` wrongly included Document/Product/
  Dataset. Document now has its own **`shared`** scope (149 cross-filing anchor
  nodes); Product (29) + Dataset (8) are filing. 186 nodes corrected:
  global 721 -> 535, shared 0 -> 149, filing 354 -> 391.
- Within-filing duplicate name/type groups: 0. Roles not merged (29/53
  org-qualified; 24 generic deferred to Phase 5). No global promotion.
- Report: `PHASE3_REPORT.md`.

## Promotion pass

- **140** recurring global candidates promoted in the prior pass.
- Phase 1 added **6** asserted entities (5 renames + WT Docket) and merged 1
  duplicate; no uncertain entity was auto-asserted.

## Candidate review

- Registry candidates: **851** — global **309** (308 review + 1 keep), shared
  **149** (Document), and filing-scoped **393**.
- Actions: {'filing': 393, 'shared': 149, 'review': 308, 'keep': 1}. The 1
  `keep` is the nationwide 5G umbrella (needs_review, subtype `Network`).
- Full queue: `gold_v3/CANDIDATE_REVIEW.md`; promotion list:
  `gold_v3/PROMOTION_REPORT.md`.

## Parity

- Bundle canonical IDs absent from the registry: **0** (13 resolved in Phase 2).
- Residual: 10 dangling role aliases (`role:founder-originator`,
  `role:domain-owner`, `role:university-transportation-center`) are pre-existing
  and belong to the role layer (Phase 5).

## Role layer

- `FDG3Role` nodes: **0** (one home = `FDG3Entity` Role); 52 role entities; 6
  `HOLDS_ROLE`.

## Unresolved mentions (review items)

| Name | Type | Document |
|---|---|---|
| Automotive OEMs and Tier-1 suppliers | Organization | `filing-10428285655685` |
| FCC's rules | LegalAuthority | `filing-1031499117451` |
| Lantz–Dortch ex parte letter | Document | `filing-1042865931387` |
| Mobile Network Operators | Organization | `filing-10428207122908` |
| Mobile Network Operators (MNOs) | Organization | `filing-1051466194656` |
| Povlitz | Person | `filing-104222904619114` |
| Public Utilities Commissions | Organization | `filing-10513939818758` |

## Per-filing resolution

| sid | mentions | claims | entities | resolved | unresolved | new candidates |
|---|---:|---:|---:|---:|---:|---:|
| `100100979276` | 73 | 7 | 66 | 66 | 0 | 0 |
| `1030622877502` | 101 | 18 | 83 | 83 | 0 | 0 |
| `10312206807488` | 42 | 7 | 35 | 35 | 0 | 0 |
| `103123003512418` | 37 | 13 | 24 | 24 | 0 | 0 |
| `1031499117451` | 28 | 2 | 26 | 25 | 1 | 0 |
| `10320039621286` | 27 | 2 | 25 | 25 | 0 | 0 |
| `10320658521049` | 40 | 7 | 33 | 33 | 0 | 1 |
| `104222904619114` | 45 | 17 | 28 | 27 | 1 | 0 |
| `104242439328735` | 51 | 10 | 41 | 41 | 0 | 2 |
| `10425287673958` | 48 | 8 | 40 | 40 | 0 | 2 |
| `10428017002957` | 72 | 11 | 61 | 61 | 0 | 4 |
| `1042804249261` | 80 | 13 | 67 | 67 | 0 | 2 |
| `104280476117508` | 80 | 11 | 69 | 69 | 0 | 1 |
| `1042817716000` | 138 | 34 | 104 | 104 | 0 | 2 |
| `10428207122908` | 112 | 24 | 88 | 87 | 1 | 5 |
| `10428285655685` | 141 | 24 | 117 | 116 | 1 | 12 |
| `1042846153376` | 118 | 22 | 96 | 96 | 0 | 6 |
| `1042865931387` | 80 | 19 | 61 | 60 | 1 | 1 |
| `10513939818758` | 164 | 27 | 137 | 136 | 1 | 7 |
| `1051466194656` | 166 | 23 | 143 | 142 | 1 | 0 |
| `1071448718592` | 106 | 20 | 86 | 86 | 0 | 11 |
| `10725042061572` | 107 | 22 | 85 | 85 | 0 | 4 |
| `10814107640735` | 39 | 3 | 36 | 36 | 0 | 0 |
| `10912223201884` | 115 | 22 | 93 | 93 | 0 | 0 |
| `1225049815559` | 49 | 7 | 42 | 40 | 2 | 2 |

## Scale read

- Structural orphan risk is closed: 0 orphans, 25 filing bridges, 0
  claims/positions without document, and 0 duplicate canonicals under
  name+type+org (5 role name+type groups pending Phase 5).
- 170 asserted + 63 ecfs_filer_match entities; 309 global candidates remain
  (308 review + 1 keep); 149 shared (Document) and 393 filing-scoped candidates
  stay out of global promotion.
- ECFS API verification ran on the pre-Phase-3 372 global candidates: **63
  `ecfs_filer_match`** (54 Org, 5 Proceeding, 4 Person), 36 persons
  `ecfs_filer_other`, 164 text hits, 108 none, 1 error. General official-URL web
  verification remains gated; 309 global candidates remain (308 review + 1 keep).
- 7 `status='unresolved'` mentions are preserved; 2 more role mentions are
  `status='rejected'` with no `RESOLVES_TO` edge (9 total without a resolution).
- Registry/bundle parity is now 0 missing IDs; a CI parity check is a Phase 5
  item.

## Reconciliation ledger

- **Canonicals:** 1,093 pre-Phase-1 -> 1,092 (P1 merge) -> 1,090 (P2: +1 GPS
  topic, -2 orphans, -1 cellular merge) -> 1,084 (P3: -6 prune).
- **Candidates 851 vs graph 829:** registry = 838 candidate + 13 needs_review;
  graph = 829 candidate + 13 needs_review. The 22 = 13 needs_review (excluded
  from the 829 figure) + 10 role candidates not materialized in bundles - 1
  loader-created role node.
- **Scope counts:** graph 535 global / 149 shared / 391 filing; candidates
  309 global / 149 shared / 393 filing.
- **Phase ordering:** Phases ran 1 -> 2 -> 4 -> 3. Phase 4's 372-candidate
  denominator predates Phase 3's Document/Product/Dataset scope correction; all
  63 matches are global types, so no contamination.

## Coverage & evaluation status

- Corpus: **25 of 274** filings in WT Docket 25-110 (~9%); the v1 graph holds all
  274 filing metadata records, the v3 document graph holds the NOI + 25 filings.
- **829 of 1,075** graph entities are `candidate` (77%); there is no precision or
  recall number yet. Phase 6 (graph-only audits + 100 random filings) is the next
  measurement gate.

