# Entity Resolution & v3 Loading at Scale

**Status:** prototype + scale test  
**Date:** 2026-12-09  
**Scope:** v3 review bundles → canonical entities → `:FCCDocGraphV3`  
**Modules:**

| Module | Role |
|---|---|
| `lib/entity_registry.py` | SQLite canonical registry + resolution agent (exact/alias → embedding → LLM) |
| `lib/web_verify.py` | opt-in, allowlisted web confirmation tool for new entities |
| `tools/resolve_v3_entities.py` | per-filing mention build, resolution, bundle update, namespacing |
| `load/load_v3_graph.py` | `FDG3*` loader: mentions, entities, claims, positions, proposed rules, bridges, QA |
| `tools/run_enrichment_loop.py` | freewheel enrichment across filings |
| `tools/enrich_review_bundles_v3.py` | enrichment links, challenge directions, response candidates |

Artifacts: `/mnt/data/_ECFS_/gold_v3/` (`entity_registry.sqlite`,
`resolutions/`, `qa_v3.json`, `QA_V3_GRAPH.md`).

---

## 1. The problem at scale

Two hand-inspected filings is not a sample of thousands. At scale:

- documents are heterogeneous (structured comments, letters, replies, one-pagers,
  slide decks, empty filings);
- the same entity appears under aliases, acronyms, and casing;
- claim IDs collide across filings (`E70` is a different object in every filing);
- labels collide with the v1 graph if reused (`FDGDocument` already exists);
- many extracted mentions are **filing-scoped** (a specific DOT analysis, a
  one-off metric) and should not become global canonical entities;
- LLM/web failures must not fail a filing or silently drop a mention.

The design goal is therefore: **canonicalize the stable entities, preserve every
mention, keep filing-scoped things filing-scoped, and make review the bottleneck
rather than repair.**

---

## 2. Modular pipeline

```
v3 bundle + freewheel normalized graph
  → mention builder (entities + document metadata)
  → registry resolver (exact/alias → embedding → LLM adjudication)
      → optional web verifier (allowlisted URL + evidence)
  → resolved bundle (entity_map, relations, about/asserted IDs, document IDs)
  → FDG3 loader (mentions preserved, canonical entities, relations, bridges)
  → QA gate (orphans, unresolved, candidates, attribution, duplicates)
```

### 2.1 Registry and resolution agent

`lib/entity_registry.py` is the shared memory:

- SQLite tables: `canonical`, `alias`, `mention`.
- Resolution order: exact normalized alias → embedding nearest neighbor of the
  same type (≥0.88) → LLM adjudication for ambiguous/new → optional web verify.
- Canonical IDs are typed slugs (`organization:...`, `person:...`,
  `technology:...`, `band:...`).
- Status is first-class: `asserted` (dictionary/document seed), `ecfs_filer_match`
  (exact ECFS filer/docket match), `candidate` (LLM/new), `needs_review`
  (guarded/unconfirmed), `web_verified` (reserved for official-URL confirmation).
- Claims/assumptions/recommendations are **not** canonical entities; they are
  filing-scoped and namespaced `claim:{sid}:{local_id}`.
- Unknown mentions are recorded, not dropped.

### 2.2 Web verification agent

`lib/web_verify.py` is the tool the resolution agent can call:

- only allowlisted government/industry domains;
- fetches the URL and checks the canonical name tokens;
- returns `verified_web` with evidence, or `needs_review`;
- never auto-asserts a web-only identity;
- optional trusted search adapter via `ECFS_SEARCH_URL`; no general web search is
  performed by default.

The LLM prompt is explicitly told not to invent source URLs. Web verification is
opt-in (`--web`); without a URL/allowlist it returns `needs_review`.

### 2.3 Loader

`load/load_v3_graph.py` uses **`FDG3*` labels** under `:FCCDocGraphV3`:

- namespaces filing-scoped IDs (`claim:{sid}:*`, `{sid}:P00`, `{sid}:{chunk}`);
- creates `FDGMention` for every mention and `RESOLVES_TO` where canonical;
- preserves unresolved mentions (they still have `HAS_MENTION`);
- creates canonical `FDG3Entity` nodes with `review_status`/`scope`;
- loads document attribution: `SUBMITTED_BY`, `AUTHORED_BY`,
  `HAS_ATTACHMENT`, `SIGNED_BY`, `HOLDS_ROLE`, `ADDRESSED_TO`;
- ties claims to the document with `ASSERTED_IN` and positions with
  `HAS_POSITION`;
- loads selected `RESPONDS_TO` and separate `CANDIDATE_RESPONSE`;
- loads the freewheel relation whitelist (`USES_BAND`, `CITES`, `ASSUMES`,
  `INTERFERES_WITH`, `HAS_ROLE`, `AUTHORED`, `PART_OF`, etc.);
- bridges to the main graph: `SAME_FILING` and `SAME_PROCEEDING`;
- marks defective header asks (`defective=true`), not asserted.

### 2.4 QA gate

Checks: orphans, unresolved mentions, candidate entities, claims without
ABOUT/ASSERTED_BY, claims without document, positions without document,
duplicate canonical names/types, defective asks, bridges.

---

## 3. NTIA result

NTIA resolved to **82 entity mentions** (18 claims kept filing-scoped), then
loaded into 662 nodes:

| Check | Result |
|---|---:|
| Orphans | **0** |
| Unresolved mentions | **0** |
| Candidate entities | 72 |
| Asserted entities | 6 |
| Claims without ABOUT/ASSERTED_BY | 4 (the four un-attributed assumptions) |
| Claims without document | 0 |
| Positions without document | 0 |
| Defective asks (P02/P09 letter headers) | 2 |
| Duplicate canonical names/types | 0 |
| SAME_FILING / SAME_PROCEEDING | 1 / 1 |

The 4 claims without entity attribution are the NTIA assumptions with no
`about`/`asserted_by`; they are still connected by `ASSERTED_IN` and responses,
so they are not orphans.

---

## 4. Scale sample (NTIA + 4 filings)

Sample: oneNav NOTICE, CARMEN+ one-pager, NextNav REPLY, Donald Paul Smith empty
comment.

| Resolution | Mentions | Claims | Entities | Resolved | Unresolved | New candidates |
|---|---:|---:|---:|---:|---:|---:|
| NTIA | 100 | 18 | 82 | 82 | 0 | 72 |
| oneNav NOTICE | 73 | 7 | 66 | 65 | 1 | 61 |
| CARMEN+ one-pager | 48 | 8 | 40 | 40 | 0 | 36 |
| NextNav REPLY | 166 | 23 | 143 | 142 | 1 | 122 |
| Donald Paul Smith | 49 | 7 | 42 | 40 | 2 | 39 |
| **total** | **436** | **63** | **373** | **369** | **4** | **330** |

Loaded graph: 6 documents, 56 positions, 413 arguments, 63 claims, 341 entities,
373 mentions, 330 chunks, 634 evidence, 37 asks, 193 requests, 38 issues, 14
sub-issues.

| QA check | Result |
|---|---:|
| Orphans | **0** |
| Unresolved mentions (preserved) | **4** |
| Candidate / asserted entities | **327 / 14** |
| Claims without ABOUT/ASSERTED_BY | 4 |
| Claims without document | **0** |
| Positions without document | **0** |
| Duplicate canonical names/types | **0** |
| Defective asks | 2 |
| SAME_FILING / SAME_PROCEEDING | 5 / 1 |

**Structural orphan/inconsistency risk is closed.** The remaining problem is
**candidate review cost**: 327 of 341 loaded entities are candidates, and the
registry grew from 19 seed canonicals to 348 in five filings.

---

## 5. Inconsistencies found and fixed

1. **Label collision.** v3 initially reused `FDGDocument`; the v1 graph already
   had a `doc_id` uniqueness constraint on that label, causing a constraint
   violation. Fix: `FDG3*` labels + `:FCCDocGraphV3`. Namespace labels, not just a
   common label.
2. **Claim ID collision.** `E70` is a different claim in every filing. Fix:
   `claim:{sid}:{local_id}`.
3. **Names instead of IDs.** `about`, `asserted_by`, author, attachment,
   signatory, addressee were strings. Fix: registry-resolved entity IDs, plus
   document attribution edges.
4. **Missing document attribution.** Claims/positions were loaded without
   `ASSERTED_IN`/`HAS_POSITION`; the QA gate now requires 0 missing.
5. **Candidates treated as asserted.** Candidate requests must not be
   `RESPONDS_TO`. Fix: separate `CANDIDATE_RESPONSE` (382) vs selected
   `RESPONDS_TO` (218).
6. **Header asks.** NTIA P02/P09 were letter headers; loaded with
   `defective=true`, not asserted.
7. **Unresolved mentions.** Preserved as `FDGMention`; 4 in the sample, not
   dropped.

---

## 6. What scales and what does not

**Scales well**

- per-filing resolution with an incremental SQLite registry;
- exact/alias resolution after the first filings;
- batched LLM adjudication; extraction already uses 8 workers;
- namespaced IDs and labels;
- mention-preserving load with no hard failure;
- QA gate per batch.

**The bottleneck**

- **Candidate review/dedupe**, not orphan repair. Five filings produced 330 new
  candidates. At 2,000 filings this is the critical path.
- Filing-scoped types (Topic/Metric/Quantity/Method) are currently promoted to
  global candidates too often. Recommendation: keep them filing-scoped by
  default; promote only global types (Organization/Person/Technology/Band/
  Standard/LegalAuthority/Proceeding/Document) after review.
- Web verification is a tool, not a crawler; a trusted search adapter is needed
  for broad coverage.

---

## 7. Next steps

1. **Review/promote candidates** in `entity_registry.sqlite`; merge aliases and
   reject filing-scoped false canonicals.
2. **Scope policy:** global types only for canonical promotion; Topic/Metric/
   Quantity/Method stay as mentions unless dictionary/known.
3. **Web verification:** add a trusted search provider; verify only new global
   entities with allowlisted URLs.
4. **Run all 25** v3 filings through resolve → load → QA; then a random sample
   outside the pilot.
5. **Review UI:** candidate queue by type/filing with approve/merge/reject and
   web evidence.
6. **Load v3 as the graph path** for new filings; keep v1 for the existing Wi-Fi
   subtree until reloaded.
7. **Re-run the graph-only audit** against `:FCCDocGraphV3` for NTIA and Wi-Fi.

---

## 8. Reproduce

```bash
cd /home/eric/_ECFS_
# 1. resolve one filing (or a comma-separated set)
venv/bin/python -m tools.resolve_v3_entities --sids 1030622877502
# 2. load + QA
venv/bin/python -m load.load_v3_graph --sids 1030622877502 --reset
# 3. inspect
cat /mnt/data/_ECFS_/gold_v3/QA_V3_GRAPH.md
```

Registry: `/mnt/data/_ECFS_/gold_v3/entity_registry.sqlite`.  
QA: `/mnt/data/_ECFS_/gold_v3/qa_v3.json`, `QA_V3_GRAPH.md`.  
Resolutions: `/mnt/data/_ECFS_/gold_v3/resolutions/<sid>.json`.
---

## 9. Addendum — Wi-Fi Alliance in V3 (2026-12-09)

The initial 5-filing sample omitted Wi-Fi. It is now loaded as a distinct
`:FDG3Document {submission_id:'1042817716000'}` (`doc_id='filing-1042817716000'`,
graph id `wifi-1042817716000`, author Plum Consulting, attachment Plum Report),
with 15 positions / 34 claims and a `SAME_FILING` bridge to the main
`Filing{1042817716000}`. The v1 Wi-Fi `FDGDocument` remains separate.

**Coalition is traversable:** five `SIGNED_BY` persons with `REPRESENTS` to
Wi-Fi Alliance, RAIN Alliance, Wi-SUN Alliance, Z-Wave Alliance, and LoRa
Alliance.

**Identity bug found and fixed:** the LLM matched the signatory `Phil Beecher`
to `person:david-hu`, and the loader then overwrote the canonical name with the
mention name. Fixes:
- a name-token overlap guard on LLM `match` decisions (rejected matches retry
  exact alias, then become `needs_review` new candidates);
- the loader now takes `canonical_name`/`canonical_type`/`canonical_status` from
  the registry, not from the mention alias.
Result: `Phil Beecher` → `person:phil-beecher`; `David Hu` stays distinct;
duplicate canonical names/types = 0.

**Re-resolve effect:** with the larger registry, a full re-resolve reduced new
candidates from 330 to 7. Candidate review, not orphan repair, is the scale
cost.

**Final 6-filing QA:** 0 orphans, 3 unresolved mentions preserved, 385 candidate
+ 18 asserted + 3 needs-review entities, 4 claims without ABOUT/ASSERTED_BY,
0 claims/positions without document, 0 duplicate canonicals, 2 defective asks,
6 `SAME_FILING`, 1 `SAME_PROCEEDING`.

**Open scope question:** generic `Role` names can collide across organizations
(e.g. "Vice President of Regulatory Affairs"). Qualify roles by organization or
keep them filing-scoped.

---

## 10. Role layer — one home (2026-12-09)

Roles now have a single home: **`FDG3Entity` with `entity_type='Role'`**. The
separate `FDG3Role` label is gone (0 nodes).

- Signatory/contextual roles are **organization-qualified**:
  `role:wi-fi-alliance:vp-of-regulatory-affairs`,
  `role:wi-sun-alliance:president-and-ceo`, `role:z-wave-alliance:chair-of-the-board`,
  `role:lora-alliance:chair-of-the-board`,
  `role:rain-alliance:president`,
  `role:ntia:assistant-secretary-for-communications-and-information`.
- Title synonyms are normalized (President and CEO = President and Chief
  Executive Officer; Chair of the Board = Chairman of the Board; Assistant
  Secretary… vs …(NTIA)).
- `HOLDS_ROLE` goes Person → Role entity; `AT_ORGANIZATION` goes Role → Org.
- Noise is removed: `Founder / Originator` is rejected; `University
  Transportation Center` is reclassified as an Organization.
- Exact alias matches are type-aware, so an Organization with the same name as a
  Role no longer resolves to the Role canonical.
- Result: `FDG3Role` = 0, 12 role entities, 6 `HOLDS_ROLE`, 6
  `AT_ORGANIZATION`, duplicate role titles = 0.

---

## 11. Full 25-filing load + candidate review (2026-12-09)

All 25 filings are now resolved, deduped, and loaded into `:FCCDocGraphV3`
(26 documents: NOI + 25 filings). The v1 graph is untouched.

- 383 positions, 1,349 arguments, 840 evidence spans, 373 enrichment claims.
- 1,115 canonical registry entries after 22 deterministic merges.
- 0 orphans, 0 claims/positions without a document, 0 duplicate canonicals,
  25 `SAME_FILING` bridges, 1 `SAME_PROCEEDING`.
- 7 unresolved mentions preserved as `FDGMention` review items.
- Role layer: `FDG3Role` 0; role entities only; 6 `HOLDS_ROLE`, 6
  `AT_ORGANIZATION`; org-qualified coalition roles.
- Candidate review: 1,075 candidates — **522 global** (148 recurring `keep`,
  374 single `review`) and **553 filing-scoped**. Deterministic dedupe merged 22
  groups. The review queue is `gold_v3/CANDIDATE_REVIEW.md`.
- Candidate policy: global types = Organization/Person/Technology/SpectrumBand/
  Standard/LegalAuthority/Proceeding. Document/Topic/Metric/Quantity/Method/
  Product/Event/Dataset/Role stay filing-scoped by default.
- Web verification: not run in bulk. No trusted search adapter and no source
  URLs; it would mostly return `needs_review`. Use `lib/web_verify.py` on the
  148 `keep` global candidates with a configured `ECFS_SEARCH_URL`, or on a
  manual shortlist of organizations/persons.

Scale conclusion: orphan repair is closed; the remaining cost is candidate
promotion/review (522 global; 148 high-priority) and filing-scoped scoping, not
graph structure.

---

## 12. Promotion pass (2026-12-10)

Promoted **140 recurring global candidates** to `asserted` (60 Organization,
29 Person, 24 Technology, 10 SpectrumBand, 9 LegalAuthority, 5 Standard,
3 Proceeding). Status sync only; no canonical IDs changed; 25 bundles updated.

Five type-suffix artifacts were held for cleanup rather than promoted:
`Global Positioning System (GPS) (Technology)`, `Radio Frequency Identification
(RFID) (Technology)`, `Iridium Satellite Time and Location (Technology)`,
`Mintz (Organization)`, `Russell Fox (Person)`.

After reload: 158 asserted / 914 candidate / 16 needs-review entities; 0
orphans; 0 claims/positions without document; 0 duplicate canonicals; 25
SAME_FILING. Candidate queue: 382 global (374 review + 8 cleanup) and 553
filing-scoped. Web verification still deferred until a trusted search adapter or
official URLs are available.
