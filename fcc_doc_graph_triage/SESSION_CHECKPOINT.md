# ECFS Document Graph — Session Checkpoint (compressed context)

**Date:** 2026-12-10  
**Purpose:** compact handoff for the document-graph/ontology work. Use with
`NEXT_STEPS_PLAN.md`.

## Objective

Turn FCC NOIs/NPRMs, comments/replies/letters/ex parte filings into a
provenance-first graph that an agent can traverse: **Document → Paragraph →
Request → Issue → Sub-issue** on the Commission side; **Filing → Position →
Claim/Assumption → Evidence → Response** on the filing side; plus canonical
entities (Organization, Person, Technology, Band, Standard), proposed rules, and
stance.

## Current state (baseline after Phase 3)

- 25 filings resolved, deduped, and loaded into **`:FCCDocGraphV3`**
  (`FDG3*` labels); v1 `:FCCDocGraph` untouched.
- 26 documents = NOI + 25 filings. 383 positions, 1,349 arguments, 840 evidence,
  373 enrichment claims.
- **170 asserted / 63 ecfs_filer_match / 829 candidate / 13 needs-review** entities;
  0 orphans; 0
  claims/positions without document; 0 duplicate canonicals; 25 `SAME_FILING`;
  1 `SAME_PROCEEDING`.
- 7 unresolved mentions preserved as `FDGMention` review items.
- Role layer: `FDG3Role` **0** (one home = `FDG3Entity` Role); 52 role entities;
  6 `HOLDS_ROLE`; 6 `AT_ORGANIZATION`; org-qualified coalition roles.
- Registry: **1,084 canonicals** (the old 1,115 was stale manifest drift);
  22 deterministic merges; **140 recurring + 6 Phase 1** asserted promotions.
- Candidate queue: **851** — **309 global** (308 review + 1 keep), **149 shared**
  (Document anchors), **393 filing-scoped**. Scope in graph: **535 global /
  149 shared / 391 filing**. Parity: **0 missing IDs**.
- Verification (ECFS API): **63 ecfs_filer_match**; 36 persons `ecfs_filer_other`;
  164 `text_hit`; 108 `none`; 1 `error`. Bundles carry verification evidence.

## Phase 1 — cleanup complete (2026-12-10)

Decisions applied (full report: `gold_v3/CLEANUP_REPORT.md`):

- Renamed 5 recurring type-suffix canonicals to clean IDs and promoted to
  `asserted`:
  - `technology:global-positioning-system-gps` — GPS
  - `technology:radio-frequency-identification-rfid` — RFID
  - `organization:mintz` — Mintz
  - `person:russell-fox` — Russell Fox
  - `technology:iridium-satellite-time-and-location` — Iridium STL
- Merged `technology:positioning-navigation-and-timing-services` into the
  asserted `technology:positioning-navigation-and-timing-pnt`.
- Reconciled bundle-only drift variants that pointed at the same entities
  (`...positioning-navigation-and-timing`, `...iridium-satellite-time-and-location-stl`).
- Promoted `proceeding:wt-docket-no-25-110` to `asserted`.
- Kept `technology:nationwide-full-power-5g-wireless-broadband-network` as a
  distinct `Technology` with `subtype='Network'`, still `needs_review`. Rationale:
  it is the umbrella nationwide 5G class (AT&T, T-Mobile, Verizon), distinct
  from `technology:nextnav-5g-nr-based-3d-pnt-service`; its two current mentions
  are NextNav-specific and should be re-resolved in Phase 2. Do **not** add a
  top-level `Network` type (loader scope keys off `GLOBAL_TYPES`).
- 42/50 bundle/resolution files rewritten to the kept IDs; 0 stale IDs for the
  Phase 1 set; registry 1,093 -> 1,092; graph reloaded and QA green.

## Phase 2 — review complete (2026-12-10)

- Reconciled all 13 bundle-only canonical IDs: 11 re-pointed to existing registry
  targets, 2 suffix topic IDs renamed, 1 topic created
  (`topic:gps-resiliency-and-redundancy`, correcting a bad GNSS-jamming alias),
  2 zero-mention orphans deleted; 30/50 bundles/resolutions re-pointed.
- Triaged 373 global candidates (embeddings + LLM on 84 plausible pairs):
  370 keep, 2 merge, 1 reject. Applied 1 merge
  (`cellular-based-positioning` -> asserted `cellular-pnt`); kept the TBN R&D lab
  distinct; deferred the generic University Transportation Center reject.
- All 372 current global candidates have a recorded `keep` decision; no
  single-mention entity was auto-asserted. Report: `PHASE2_REPORT.md`; table:
  `GLOBAL_CANDIDATE_DECISIONS.md`; drift: `DRIFT_RECONCILE_REPORT.md`.

## Phase 4 — ECFS API verification complete (2026-12-10)

- Verified 372 global candidates against the official FCC ECFS API (three
  round-robin keys, 1.1s pacing; no crawling/invented URLs).
- Raw: 99 exact filer/docket matches, 164 text hits, 108 none, 1 error.
- Conservative rule: **63 ecfs_filer_match** (54 Organizations, 5 Proceedings, 4
  Persons in WT 25-110). 36 persons matched only in other dockets stay
  candidates (`ecfs_filer_other`); text/none/error stay candidates with evidence.
- Graph entities now carry `verification_status/source/ref`. Reports:
  `PHASE4_REPORT.md`, `ECFS_VERIFICATION.md`; tool:
  `tools/verify_global_candidates_ecfs.py`.

## Phase 3 — filing-scoped candidates complete (2026-12-10)

- Kept filing-scoped by default; **0** filing-scoped entities promoted to global.
- Added 6 dictionary entries and promoted only their canonicals (asserted, scope
  stays filing): base-station loading factor, spectrum sharing and coexistence,
  adjacent-channel interference, Monte Carlo simulation, ACLR, coverage radius.
- Pruned 6 unreferenced zero-mention non-role rows; kept 51 zero-mention roles
  (role mentions live in bundles, not the registry mention table).
- **Scope correction:** loader `GLOBAL_TYPES` wrongly included Document/Product/
  Dataset. Document now has its own **`shared`** scope (149 cross-filing anchors);
  Product (29) + Dataset (8) are filing. 186 nodes corrected: global 721 -> 535,
  shared 0 -> 149, filing 354 -> 391.
- Within-filing duplicate name/type groups: **0**. Roles not merged (29/53
  org-qualified; 24 generic deferred to Phase 5). Report: `PHASE3_REPORT.md`.

## Parity

- Bundle canonical IDs absent from the registry: **0** (13 resolved in Phase 2).
- Residual: 10 dangling role aliases (`role:founder-originator`,
  `role:domain-owner`, `role:university-transportation-center`) are pre-existing
  and belong to the role layer (Phase 5).

## Key ontology decisions

- **Roles:** one home, `FDG3Entity` with `entity_type='Role'`; no `FDG3Role`
  nodes. Signatory roles org-qualified; title synonyms normalized; role noise
  rejected/reclassified; exact alias matching is type-aware.
- **Scope policy:** `scope` is a **global-promotion eligibility flag**, not a
  per-filing partition — one node can carry `scope='filing'` and appear in many
  filings (NextNav petition 9, NOI 7, coexistence study 6). Global-eligible types
  = Organization, Person, Technology, SpectrumBand, Standard, LegalAuthority,
  Proceeding. **Document = `shared`** (cross-filing anchor, not a promotable
  entity type). Topic, Metric, Quantity, Method, Product, Event, Dataset, Role are
  `filing`. Subtype is the place for concept shape (e.g. 5G `Network`).
- **Status:** `asserted` (reviewed/seed), `ecfs_filer_match` (exact ECFS
  filer/docket match), `candidate` (unreviewed), `needs_review` (guarded),
  `web_verified` (reserved for official-URL confirmation), `rejected`.
- **Provenance:** every entity/claim/evidence carries document/chunk/page/quote;
  every claim has `ASSERTED_IN`; every position has `HAS_POSITION`; unresolved
  mentions are `FDGMention` nodes, never dropped.
- **No auto-assert** for uncertain or web-only entities; recurring global
  candidates were promoted; the rest are review items.
- **Verification:** ECFS API pass done (63 `ecfs_filer_match` = 54 Org, 5
  Proceeding, 4 Person; 36 persons `ecfs_filer_other`; 164 text hits; 108 none;
  1 error). General official-URL web verification remains gated
  (`ECFS_SEARCH_URL`/allowlist); `web_verified` is reserved for that path.

## Key artifacts

### Code

| Path | Role |
|---|---|
| `sandbox/` | freewheel extraction, triage, HTML dashboards |
| `lib/entity_registry.py` | SQLite canonical registry + exact/alias/embedding/LLM resolver |
| `lib/web_verify.py` | allowlisted web confirmation tool (opt-in) |
| `lib/roles.py` | role normalization (one home, org-qualified, noise filter) |
| `tools/run_enrichment_loop.py` | freewheel enrichment across filings |
| `tools/enrich_review_bundles_v3.py` | enrichment links, challenge direction, response candidates |
| `tools/resolve_v3_entities.py` | per-filing mention/claim resolution, namespacing, bundle update |
| `tools/cleanup_registry.py` | Phase 1 cleanup: rename/merge/promote + bundle ID sync (`--dry-run`, `--sweep-suffix`) |
| `tools/verify_global_candidates_ecfs.py` | Phase 4 ECFS verification (round-robin keys, resumable, `--chunk`, `--apply-only`) |
| `tools/phase3_filing_scoped.py` | Phase 3 scope metadata, dictionary promotions, orphan prune |
| `tools/dedupe_registry.py` | deterministic dedupe + candidate review report |
| `tools/promote_candidates.py` | promote recurring global candidates; sync bundles |
| `load/load_v3_graph.py` | `FDG3*` loader, mentions, roles, bridges, QA |
| `load/load_doc_graph.py` | earlier v1 loader (Wi-Fi/FDG graph) |

### Data

- `/mnt/data/_ECFS_/gold_v3/filings/<sid>.filing.json` (25)
- `/mnt/data/_ECFS_/gold_v3/document/noi-25-110.document.json`
- `/mnt/data/_ECFS_/gold_v3/enrichment/<sid>/{freewheel,normalized}.json`
- `/mnt/data/_ECFS_/gold_v3/entity_registry.sqlite`
- `/mnt/data/_ECFS_/gold_v3/{manifest,qa_v3,dedupe_report,promotion_report,cleanup_report}.json`
- `/mnt/data/_ECFS_/gold_v3/{QA_V3_GRAPH,CANDIDATE_REVIEW,PROMOTION_REPORT,CLEANUP_REPORT}.md`
- Backup before Phase 1: `/mnt/data/_ECFS_/gold_v3/backups/phase1-<ts>/`

### Docs on Desktop

- `ecfs-next-steps-plan.md` (this plan)
- `ecfs-session-checkpoint.md`
- `ecfs-phase1-cleanup-report.md`, `ecfs-phase2-report.md`, `ecfs-phase3-report.md`, `ecfs-phase4-report.md`
- `ecfs-drift-reconcile-report.md`, `ecfs-global-candidate-{triage,decisions}.md`
- `ecfs-ecfs-verification.md`
- `ecfs-v3-graph-qa.md`
- `ecfs-candidate-review.md`
- `ecfs-promotion-report.md`
- `ecfs-entity-resolution-at-scale.md`
- earlier: `ecfs-noi-request-triage.html`, `ecfs-uwb-request-triage.html`,
  `ecfs-au-request-triage.html`, `ecfs-qrr-request-triage.html`,
  `ecfs-freewheel-*`, `ecfs-doc-graph-queries.md`

## Next steps (scope)

1. ~~**Cleanup:** 5 type-suffix names + 8 keep candidates; sync/reload; QA.~~
   **DONE 2026-12-10.**
2. ~~**Review 374 single-mention global entities + 13 drift IDs.**~~ **DONE
   2026-12-10** (372 keep recorded, 1 merge applied, parity 0). Still open: the
   2 NextNav-specific mentions on the 5G umbrella need re-resolution.
3. ~~**Filing-scoped 554:** keep scoped; dictionary-only promotion; add `scope`.**~~
   **DONE 2026-12-10** (6 promoted, 6 pruned, 186 scope nodes corrected).
4. **Web verification — ECFS pass DONE 2026-12-10** (63 ecfs_filer_match). Still
   gated: general official-URL/search verification; validate the 36 persons and
   retry the 1 error.
5. **Loader/ontology hardening:** freeze `FDG3*` contract, add
   `SAME_ORGANIZATION`, loader QA/tests, review CLI, reconcile doc drift,
   add the (now clean) registry/bundle parity check to CI, clean 10 role aliases.
6. **Evaluation:** graph-only audits (Wi-Fi/NTIA/oneNav/NextNav/CARMEN+) +
   100 random filings; metrics and go/no-go.
7. **Corpus roadmap:** only after Phase 6.

## Numbers to remember

- 25 filings; 383 positions; 1,349 arguments; 840 evidence; 373 claims.
- 170 asserted / 63 ecfs_filer_match / 829 candidate / 13 needs-review; 0 orphans;
  0 duplicate.
- 1,084 registry canonicals; 851 candidates (309 global / 149 shared / 393 filing).
- ECFS verification: 63 verified / 36 filer-other / 164 text / 108 none / 1 error.
- 140 + 6 promoted; 22 + 1 merges; 7 unresolved; 2 defective asks (NTIA header
  asks); 4 claims without about (NTIA assumptions); 0 bundle-only drift IDs.

## How to resume

```bash
cd /home/eric/_ECFS_
# QA snapshot
cat /mnt/data/_ECFS_/gold_v3/QA_V3_GRAPH.md
# candidate queue
cat /mnt/data/_ECFS_/gold_v3/CANDIDATE_REVIEW.md
# phase 1 report
cat /mnt/data/_ECFS_/gold_v3/CLEANUP_REPORT.md
# re-apply Phase 1/2 steps idempotently (no-ops after completion)
venv/bin/python tools/cleanup_registry.py
venv/bin/python tools/reconcile_v3_drift.py
# Phase 2 triage (writes reports only; LLM adjudication costs a call)
venv/bin/python tools/triage_global_candidates.py
# Phase 4 ECFS verification (resumable; apply from checkpoint)
venv/bin/python tools/verify_global_candidates_ecfs.py --chunk 100
venv/bin/python tools/verify_global_candidates_ecfs.py --apply-only
# Phase 3 scope/dictionary pass (idempotent)
venv/bin/python tools/phase3_filing_scoped.py
# reload all 25 (idempotent)
SIDS=$(ls /mnt/data/_ECFS_/gold_v3/filings/*.filing.json | xargs -n1 basename | sed 's/.filing.json//' | paste -sd, -)
venv/bin/python -m load.load_v3_graph --sids "$SIDS" --reset
```

View: `http://localhost:7474/browser/` (user `neo4j`; password
`pass show ecfs/neo4j_password`). Query `:FDG3*`.

## Reconciliation ledger

- **Canonicals:** 1,093 pre-P1 -> 1,092 (P1) -> 1,090 (P2: +1 GPS topic, -2
  orphans, -1 cellular merge) -> 1,084 (P3: -6 prune).
- **Candidates 851 vs graph 829:** registry = 838 candidate + 13 needs_review;
  graph = 829 candidate + 13 needs_review. The 22 = 13 needs_review + 10 role
  candidates not materialized - 1 loader-created role node.
- **Phase ordering:** 1 -> 2 -> 4 -> 3. Phase 4's 372 denominator predates
  Phase 3's Document/Product/Dataset scope correction; all 63 matches are global.

## Coverage & evaluation status

- 25 of 274 filings in WT 25-110 (~9%) are in v3; the v1 graph has all 274
  filing metadata. **829 of 1,075** entities are candidate (77%); no
  precision/recall yet. Phase 6 is the next measurement gate.

## Open decisions

- Web provider: trusted search vs manual official URLs.
- Promotion standard for single-mention globals.
- Filing-scoped promotion only for dictionary-known topics/metrics.
- Role scope: org-qualified/filing-scoped (do not merge across orgs).
- Review ownership for 308 global review candidates.
- Bundle/registry parity is clean; keep it enforced in Phase 5 CI.
- 5G umbrella: re-resolve its 2 NextNav-specific mentions (deferred).
- Whether to promote official single-mention entities (Phase 4 ECFS pass done;
  general URL verification still gated).
- **Document scope:** resolved — Document is `shared` (149 anchor nodes).
- Naming: `web_verified` renamed to `ecfs_filer_match`; `web_verified` reserved.
- Corpus expansion only after the 100-filing evaluation.
