# ECFS Document Graph — Next Steps Plan

**Date:** 2026-12-10  
**Baseline (after Phase 3):** 25 filings resolved/deduped/loaded in
`:FCCDocGraphV3` (NOI + 25 filings). v1 `:FCCDocGraph` untouched.

**Baseline numbers**

- 170 asserted / 63 ecfs_filer_match / 829 candidate / 13 needs-review entities
- 0 orphans; 0 claims/positions without document; 0 duplicate canonicals
- 25 `SAME_FILING`; 1 `SAME_PROCEEDING`; 7 unresolved mentions preserved
- Role layer: `FDG3Role` 0; 52 role entities; 6 `HOLDS_ROLE`; 6
  `AT_ORGANIZATION`
- Registry: 1,084 canonicals (old 1,115 was stale); 22 deterministic merges;
  140 recurring + 6 Phase 1 + 6 Phase 3 promoted
- Candidate queue: **851** — 309 global (308 single-mention review + 1 keep),
  149 shared (Document), 393 filing-scoped; graph scope 535/149/391
- Registry/bundle parity: 0 bundle-only canonical IDs (Phase 2)
- Verification: 63 `ecfs_filer_match` via the ECFS API; 36 persons
  `ecfs_filer_other`, 164 `text_hit`, 108 `none`, 1 `error`

---

## Phase 1 — Cleanup and checkpoint (0.5–1 day) — DONE 2026-12-10

**Result:** 5 recurring type-suffix canonicals renamed to clean IDs and promoted
(GPS, RFID, Mintz, Russell Fox, Iridium STL); PNT-services merged into the
asserted PNT node; WT Docket 25-110 promoted; the nationwide 5G umbrella kept as
a distinct `Technology` (`subtype='Network'`, `needs_review`) and **not** merged
into NextNav's service; 42/50 bundles/resolutions re-pointed; registry 1,093 ->
1,092; reloaded with 0 orphans / 0 duplicates. Report:
`gold_v3/CLEANUP_REPORT.md`, tool: `tools/cleanup_registry.py`.

**Scope:** the 5 type-suffix artifacts + the 8 remaining `keep` candidates.

**Tasks**

1. Strip/repair type-suffix names and merge with the matching canonical:
   - `Global Positioning System (GPS) (Technology)`
   - `Radio Frequency Identification (RFID) (Technology)`
   - `Iridium Satellite Time and Location (Technology)`
   - `Mintz (Organization)`
   - `Russell Fox (Person)`
2. Decide the 8 `keep` candidates (5 suffix + 3 needs-review repeats):
   promote / merge / reject.
3. Sync bundle canonical IDs/statuses, reload all 25, QA.
4. Refresh QA, promotion, candidate, manifest, and design docs.

**Deliverables**

- Cleanup report with each old → kept ID and reason.
- Updated graph; QA gate still 0 orphans / 0 duplicates.
- Updated docs on Desktop.

**Acceptance**

- 0 type-suffix artifacts; 0 duplicate canonicals; 0 orphans.
- 25 filing bridges; role layer unchanged.

---

## Phase 2 — Review the 374 single-mention global candidates (0.5–2 days) — DONE 2026-12-10

**Scope:** global types only: Organization, Person, Technology, SpectrumBand,
Standard, LegalAuthority, Proceeding.

**Result:** 13 drift IDs reconciled (parity 0 missing), 2 orphans deleted;
373 candidates triaged (embeddings + LLM on 84 plausible pairs) -> 370 keep,
2 merge, 1 reject; applied 1 merge (`cellular-based-positioning` ->
`cellular-pnt`), kept the TBN R&D lab distinct, deferred the generic UTC reject.
All 372 current global candidates recorded `keep`; no auto-assert. Report:
`gold_v3/PHASE2_REPORT.md`.

**Approach**

1. Batch by type; for each candidate compute mentions, filings, aliases,
   evidence, and nearest asserted entities.
2. LLM/embedding triage into four buckets:
   - **promote** — official/recurring entity (agency, bureau, standards body).
   - **merge** — alias/near-duplicate of an asserted entity.
   - **keep-candidate** — plausible but uncertain.
   - **reject** — extraction noise or filing-specific.
3. Human review of `promote` and `merge` proposals; no auto-assert for
   uncertain/web-only.
4. Reconcile the 13 bundle-only canonical IDs (clean-ID/suffix-ID splits) found
   in Phase 1, and re-resolve the 2 NextNav-specific mentions attached to the
   nationwide-5G umbrella. Do not silently alias `GPS resiliency and
   redundancy` to `GNSS jamming and spoofing` (dubious alias).
5. Apply decisions, sync bundles, reload, QA.

**Deliverables**

- Decision table: candidate, bucket, evidence, target/keep/reject.
- Updated graph and candidate counts.
- Review queue for any unresolved decisions.

**Acceptance**

- 100% of the 374 have a recorded decision.
- No auto-assert without evidence; graph QA stable.
- Promoted/merged count and residual review queue reported.

---

## Phase 3 — Filing-scoped candidates (554) (0.5–1 day) — DONE 2026-12-10

**Scope:** Document, Topic, Metric, Quantity, Method, Product, Event, Dataset,
Role.

**Document scope:** set to `shared` (cross-filing anchor, not promotable).

**Result:** kept filing-scoped; **0** promoted to global. Added 6 dictionary
entries and promoted only their canonicals (asserted, scope filing); pruned 6
unreferenced zero-mention non-role rows; within-filing duplicates 0. Corrected
the loader's `GLOBAL_TYPES`: Document (149) -> `shared`; Product (29) +
Dataset (8) -> filing. 186 nodes: global 721 -> 535, shared 0 -> 149, filing
354 -> 391. Report: `gold_v3/PHASE3_REPORT.md`.

**Policy**

- Keep these filing-scoped by default; do not promote globally without a
  dictionary/review decision.
- Promote only dictionary-known topics/metrics (e.g., building entry loss,
  AWGN, site density) after review.
- Dedupe within a filing; preserve the `organization`/`filing` qualifier for
  roles.
- Add explicit `scope='filing'` and a review note in the graph.

**Deliverables**

- Scope decision report; dictionary additions; updated graph.
- No global pollution from filing-specific metrics/quotes.

**Acceptance**

- 0 filing-scoped entities promoted without dictionary approval.
- `scope` present on every entity; within-filing duplicates 0.

---

## Phase 4 — Web verification (2–4 hours + provider) — ECFS PASS DONE 2026-12-10

**Scope:** 371 review + 1 keep + 10 needs-review; global types only.

**Result (ECFS API source):** verified 372 candidates against the official FCC
ECFS API (3 keys, 1.1s pacing). 99 exact filer/docket matches, 164 text hits,
108 none, 1 error. Conservative identity rule -> **63 ecfs_filer_match** (54
Organizations, 5 Proceedings, 4 Persons in WT 25-110); 36 persons matched only
in other dockets stay candidates. General official-URL/search verification
remains gated. Phase 4 ran before Phase 3; its 372-candidate denominator
predates Phase 3's scope correction, but all 63 matches are global types. Report:
`gold_v3/PHASE4_REPORT.md`.

**Remaining Phase 4 work:** validate the 36 `ecfs_filer_other` persons, retry
the 1 error, and run official-URL verification if a trusted source is supplied.

**Decision gate:** run only if a **trusted search adapter** is configured
(`ECFS_SEARCH_URL`) or an official URL list is supplied. Do not bulk-crawl.

**Approach**

1. Configure the search provider/allowlist (`lib/web_verify.py`).
2. Verify name/type against allowlisted domains; capture URL + evidence snippet.
3. Buckets for future official-URL verification: `web_verified`,
   `needs_review`, `rejected`.
4. Promote only `web_verified` with evidence; never auto-assert web-only.

**Deliverables**

- Verification report (URL, evidence, status).
- Updated graph; residual `needs_review` list.

**Acceptance**

- Every promoted entity has an official URL + evidence.
- No network calls outside the allowlist.
- If no provider: skip and document the decision.

---

## Phase 5 — Loader/ontology hardening (2–3 days)

**Scope:** make v3 the graph path and freeze the contract.

**Tasks**

1. Freeze `FDG3*` labels/edges/properties (`scope`, `scope_note`,
   `verification_status/source/ref`, `review_status`, `basis`, `confidence`).
2. Add `SAME_ORGANIZATION` bridges to the main `Filer` registry; keep
   `SAME_FILING`/`SAME_PROCEEDING`.
3. Make the loader idempotent + batched; add CI tests for dedupe, role
   canonicalization, mention-preservation, and loader QA.
4. Candidate review CLI/UI: batch by type, apply decisions, sync bundles.
5. Reconcile `DATA_MODEL`, plan, and scope edge names (`HAS_ARGUMENT` vs
   `SUPPORTED_BY`, `PROPOSES` vs `RECOMMENDS`, `TAKES_POSITION` vs
   `HAS_POSITION`).

**Deliverables**

- Loader v3 + QA gate + review CLI/tests.
- One authoritative edge/property contract.

**Acceptance**

- 25-filing load: 0 orphans/duplicates; rerun graph-only audit on Wi-Fi and
  NTIA; no v1 regression.

---

## Phase 6 — Evaluation and scale test (1–2 days)

**Scope:** measure whether the pipeline generalizes.

**Tasks**

1. Graph-only audits: Wi-Fi, NTIA, oneNav, NextNav reply, CARMEN+.
2. Random 100-filing batch outside the pilot.
3. Metrics: resolution rate, candidate rate, unresolved rate, duplicate rate,
   orphan rate, promotion precision, web coverage, per-filing tokens/latency.

**Acceptance targets (proposed)**

- 0 orphans; <5% unresolved; <10% duplicate; all entity edges carry
  `review_status`.
- Candidate review SLA defined; web verification only on the shortlist.
- Per-filing cost/latency reported for the 100-filing batch.

**Deliverables**

- Evaluation report; go/no-go for corpus expansion; tuning list.

---

## Phase 7 — Corpus roadmap (post-pilot)

**Scope:** 25 → thousands of filings.

- Batch resolver + registry review; entity dedupe; web agent.
- Per-Bureau dockets/document types; section/paragraph-aware extraction.
- Qdrant for passages; Neo4j for structure; GraphRAG for answers.
- Out of scope now: full corpus, production UI, automated web scraping
  without a provider, auto-asserting uncertain entities.

---

## Sequencing and effort

| Phase | Effort | Dependency |
|---|---|---|
| 1 cleanup (done) | 0.5–1 day | none |
| 2 global review (done) | 0.5–2 days | Phase 1 |
| 3 filing-scoped (done) | 0.5–1 day | Phase 1 |
| 4 web verify (ECFS done) | 2–4 h | Phase 2 + provider |
| 5 loader hardening | 2–3 days | Phases 1–3 |
| 6 eval/scale | 1–2 days | Phases 4–5 |
| 7 corpus roadmap | later | Phase 6 |

**Coverage:** 25 of 274 filings in WT 25-110 (~9%); 829/1,075 entities are
candidate (77%). Phase 6 is the next measurement gate.

**Recommended order:** 1 → 2 → 4 (ECFS) → 3 → validate → 5 → 6. Phases 1–4 are
done; next is Phase 5 (loader/ontology hardening) and Phase 6 (evaluation). Do
not start corpus expansion before Phase 6.

---

## Risks / open decisions

- **Web provider:** trusted search vs manual official URLs. No provider = no
  bulk web step.
- **Promotion standard:** recurrence vs official/review. Do not auto-assert
  single-mention entities.
- **Filing-scoped promotion:** only dictionary-known topics/metrics.
- **Role scope:** org-qualified/filing-scoped; do not merge roles across
  organizations.
- **Review ownership:** who signs off on 308 global review candidates? Time is
  the real cost, not compute.
- **Scale:** registry growth/candidate review is the bottleneck; measure in
  Phase 6.
- **Registry/bundle parity:** resolved in Phase 2 (0 missing). Keep the parity
  check in Phase 5 CI so drift cannot return.

---

## Out of scope (this plan)

- Full FCC corpus ingestion.
- Production review UI (a CLI/report is enough for the pilot).
- Automated web scraping without a trusted provider.
- Auto-asserting uncertain or web-only entities.
- Rewriting the v1 ECFS graph.
