# ECFS V3 Graph — Independent Review & Reconciliation Findings

**Mode:** read-only. No repo or `gold_v3` files were modified. All Neo4j access was `MATCH`/`RETURN`; all SQLite access was `mode=ro`; Python ran with `-B`. Historical claims were checked against the `gold_v3/backups/*/entity_registry.sqlite` snapshots (read-only), not by re-running any tool.

**Deliverable target:** `/home/eric/Desktop/ecfs-v3-review-findings.md`.

**How every measurement below was run.** Live graph via the repo helper:

```bash
cd /home/eric/_ECFS_ && export NEO4J_PASSWORD="$(pass show ecfs/neo4j_password)"
venv/bin/python -B -c 'from lib.graph import run; [print(dict(r)) for r in run("<CYPHER>")]'
```

Registry via stdlib sqlite3 (read-only URI):

```bash
venv/bin/python -B -c "import sqlite3;c=sqlite3.connect('file:/mnt/data/_ECFS_/gold_v3/entity_registry.sqlite?mode=ro',uri=True);print(c.execute('<SQL>').fetchall())"
```

Baseline graph identity (re-derived): `:FCCDocGraphV3` = **8,819 nodes / 22,502 edges including 26 v1 bridges**; internal-only edges = **22,476**; v1 `:FCCDocGraph` = **1,534 nodes**.

```cypher
MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'FDG3') RETURN count(n);           // 8819
MATCH (a)-[r]->(b) WHERE any(l IN labels(a) WHERE l STARTS WITH 'FDG3') RETURN count(r);  // 22502
MATCH (a:FCCDocGraphV3)-[r]->(b:FCCDocGraphV3) RETURN count(r);                           // 22476
MATCH (n:FCCDocGraph) RETURN count(n);                                                    // 1534
```

---

## 1. Reconciliation table — docs vs live graph

Legend: **CONFIRMED** = reproduced exactly; **CONTRADICTED** = reproduced but disagrees; **IMPRECISE** = reproduces only under a narrower/different definition than the doc states; **UNVERIFIABLE** = no artifact or snapshot permits independent re-derivation.

### 1a. QA gate (`fcc_doc_graph_triage/QA_V3_GRAPH.md`, `gold_v3/qa_v3.json`)

| Claim (source) | What the graph says | Verdict | Evidence |
|---|---|---|---|
| Orphans = 0 (QA) | 0 nodes with no relationship | CONFIRMED | `MATCH (n:FCCDocGraphV3) WHERE NOT (n)--() RETURN count(n)` → 0 |
| Mentions w/o `RESOLVES_TO` = 9 (7 unresolved + 2 rejected) (QA) | 7 `unresolved` + 2 `rejected`, all with no edge | CONFIRMED | `MATCH (m:FDG3Mention) WHERE NOT (m)-[:RESOLVES_TO]->() RETURN m.status,count(*)` → 7/2 |
| Candidate / ecfs_filer_match / asserted / needs_review = 829 / 63 / 170 / 13 (QA) | exactly these | CONFIRMED | `MATCH (e:FDG3Entity) RETURN e.review_status,count(*)` |
| Claims without ABOUT/ASSERTED_BY = 4 (QA) | 4 claims have **neither** edge; but **9** lack `ABOUT` and **6** lack `ASSERTED_BY` | IMPRECISE | Queries in §1f. The loader metric `claims_without_about` actually computes "no ABOUT AND no ASSERTED_BY". |
| Claims / positions without document = 0 / 0 (QA) | 0 / 0 | CONFIRMED | `... WHERE NOT (c)-[:ASSERTED_IN]->(:FDG3Document)`; position `NOT (:FDG3Document)-[:HAS_POSITION]->(p)` |
| Duplicate name+type+org = 0; role name+type = 5 (QA) | 0 under `name+type+org`; 5 role groups under `name+type` | CONFIRMED for the stated keys | `MATCH (e:FDG3Entity) WITH toLower(e.name) n, e.entity_type t, coalesce(e.organization_name,'') org, count(*) c WHERE c>1 ...` → 0; dropping `org` → 5 Role groups |
| Defective asks = 2 (QA) | 2 | CONFIRMED | `MATCH (a:FDG3Ask) WHERE a.defective=true RETURN count(a)` |
| `SAME_FILING` / `SAME_PROCEEDING` = 25 / 1 (QA) | 25 / 1 | CONFIRMED | `MATCH (a:FCCDocGraphV3)-[r]->(b) WHERE NOT b:FCCDocGraphV3 RETURN type(r),count(*)` |
| Entity scope global / shared / filing = 535 / 149 / 391 (QA) | 535 / 149 / 391 | CONFIRMED | `MATCH (e:FDG3Entity) RETURN e.scope,count(*)` |
| `FDG3Role` nodes = 0; 52 role entities; 6 `HOLDS_ROLE`; 6 `AT_ORGANIZATION` (QA) | 0 / 52 / 6 / 6 | CONFIRMED | `MATCH (n:FDG3Role)`, `... entity_type='Role'`, `...-[r:HOLDS_ROLE]->()`, `...-[r:AT_ORGANIZATION]->()` |

### 1b. Reconciliation ledgers (`QA_V3_GRAPH.md`, `SESSION_CHECKPOINT.md`)

| Claim | What the artifacts say | Verdict | Evidence |
|---|---|---|---|
| Canonicals 1,093 → 1,092 → 1,090 → 1,084 | backup snapshots: phase1 **1,093**, phase2 **1,092**, phase4 **1,090**, phase3 **1,090**, current **1,084** | CONFIRMED | `SELECT count(*) FROM canonical` against each `backups/phase*/entity_registry.sqlite` |
| Candidates 851 = 838 candidate + 13 needs_review; graph 829 + 13 | registry 838/13; graph 829/13 | CONFIRMED | registry `GROUP BY review_status`; graph `MATCH (e:FDG3Entity)` |
| "The 22 = 13 needs_review + 10 role candidates − 1 loader-created role node" | registry-only roles = 10, graph-only roles = 1 (`role:lora-alliance:chair-of-the-board`) | CONFIRMED | set difference of Role ids (graph 52 vs registry 61) |
| Candidates by scope: 309 global / 149 shared / 393 filing | registry global-type non-asserted = 309 (300 candidate + 9 needs_review), Document 149, other filing-types 393 | CONFIRMED (split wording caveat below) | registry `GROUP BY type,review_status`; graph scope 535/149/391 |
| "global 309 (308 review + 1 keep); the 1 keep is the 5G umbrella" | **9** global entities are `needs_review` (LegAuth 1, Band 4, Tech 4); only 1 gets the "keep" *action* because it has ≥2 mentions; the other 8 are bucketed "review" | IMPRECISE | 9 `needs_review` global ids listed in §1f; `dedupe_registry.py:156-163` assigns action by mention count, not status |
| Phase ordering 1 → 2 → 4 → 3; Phase-4 "372" predates Phase-3 scope correction | backup timestamps: phase1 11:59, phase2 12:14, phase4 12:42, phase3 13:52; the pre-Phase-3 snapshot still has scope 721/354 and `web_verified:63` | CONFIRMED | backup mtimes + status counts in §1b evidence |
| 42/50 bundle files rewritten (Phase 1); 30/50 (Phase 2) | `cleanup_report.json.sync` 50/42; `drift_reconcile_report.json.sync` 50/30 | CONFIRMED | JSON |
| 140 recurring + 6 Phase-1 promoted | `promotion_report.json.promoted` = 140; asserted-by-source: `promoted:recurring` 140, `cleanup:phase1` 5, `promoted:review` 1 | CONFIRMED | registry `source` distribution |
| Bundle canonical IDs absent from registry = 0 | independent scan of all bundle/resolution canonical-prefixed refs: **1,074 distinct ids, 0 absent** | CONFIRMED | §1e script |

### 1c. Scope semantics

| Claim | What the graph says | Verdict |
|---|---|---|
| Non-global types "stay filing-scoped"; `scope` is a promotion flag, not a partition (Checkpoint/Plan) | 42 `scope='filing'` entities appear in ≥2 filings (e.g. `topic:spectrum-sharing-and-coexistence` 9 docs, `topic:pnt-resilience` 6, `metric:base-station-loading-factor` 3). This is exactly "flag, not partition". | CONFIRMED |
| Document is `shared`; cross-filing anchors (NextNav petition 9, NOI 7, coexistence study 6) | 149 `shared` Document nodes; those three span 9/7/6 filings | CONFIRMED |

```cypher
MATCH (e:FDG3Entity {scope:'filing'}) OPTIONAL MATCH (m:FDG3Mention)-[:RESOLVES_TO]->(e)
WITH e, count(DISTINCT m.doc_id) docs WHERE docs>1
RETURN e.entity_id, e.entity_type, docs ORDER BY docs DESC;   // 42 rows
```

### 1d. Status vocabulary, coverage, per-filing table

| Claim | What the graph/artifacts say | Verdict |
|---|---|---|
| `web_verified` gone; `ecfs_filer_match` present (Checkpoint naming note) | live graph: `candidate/asserted/ecfs_filer_match/needs_review` only; no `web_verified`. But 14 stale `web_verified` references remain in code/docs, and `verify_global_candidates.py:121-126` would still write `web_verified`. | CONFIRMED (live) / IMPRECISE (docs+tools not cleaned) |
| 26 documents = NOI + 25 filings | 26 `FDG3Document`; exactly one has null `submission_id` (NOI) and 25 `SAME_FILING` bridges | CONFIRMED |
| 274 filings in WT 25-110; v1 holds all 274 filing-metadata records; v3 ~8,800 nodes | 274 `Filing` via `FILED_IN`→`Proceeding{25-110}`; v1 1,534 nodes; v3 8,819 | CONFIRMED |
| Per-filing table (mentions / claims / entities / resolved / unresolved) | The columns are mislabeled. "mentions" = mention nodes **+ claims** (100100979276: 66+7 = 73); "entities" = **mention-node count**, not distinct entities (100100979276: 66 shown, distinct resolved entities = 65). | CONTRADICTED (labels) |
| Phase 4: "63 = 54 Organizations + 5 Proceedings + 4 Persons matched in WT Docket 25-110" | Only **9 of 54** org matches have 25-110 in their recorded proceedings; **45 orgs match only in other dockets** (NASA→25-306, T-Mobile→11-42/…, Ligado→99-67/94-102, etc.). Code `strong()` docket-gates only Persons. | CONTRADICTED (see §3, code defect) |
| Phase 3: "53 role canonicals used in bundles; 29 org-qualified, 24 generic" | Bundles reference **51** role ids; graph has **52** Role entities (30 org-qualified / 22 generic); registry has 61 Role rows, 51 with zero mention rows | CONTRADICTED (counts) |
| Phase 3 `scope_correction`, `roles`, `within_filing_duplicates` (in `phase3_report.json` / `PHASE3_REPORT.md`) | `tools/phase3_filing_scoped.py:127-129` writes only `dictionary_added/promoted/pruned/scoped_files/scope_note`. The scope-correction and duplicate numbers are **not produced by the committed tool**. The final scope totals (535/149/391) are nonetheless true in the graph. | UNVERIFIABLE (report not reproducible) |

### 1e. Independent parity scan (the "0 missing" claim)

```python
# read-only; scans every canonical-prefixed id in filings/*.json + resolutions/*.json
import json,glob,sqlite3
reg={r[0] for r in sqlite3.connect('file:/mnt/data/_ECFS_/gold_v3/entity_registry.sqlite?mode=ro',uri=True)
      .execute("select id from canonical")}
PREF=('organization:','person:','technology:','topic:','metric:','method:','standard:',
'spectrumband:','legalauthority:','proceeding:','document:','product:','dataset:','quantity:',
'event:','role:','other:','program:')
refs=set()
def w(o):
    if isinstance(o,dict):
        for k,v in o.items():
            if k in ('canonical_id','node_id','source_node','target_node','asserted_by_id','filer_id',
                     'author_id','attachment_id','addressed_to_id') and isinstance(v,str) and v.startswith(PREF): refs.add(v)
            if k in ('about_ids','signatory_ids') and isinstance(v,list): refs|={x for x in v if isinstance(x,str) and x.startswith(PREF)}
            w(v)
    elif isinstance(o,list):
        for x in o: w(x)
for p in glob.glob('/mnt/data/_ECFS_/gold_v3/filings/*.filing.json')+glob.glob('/mnt/data/_ECFS_/gold_v3/resolutions/*.json'):
    w(json.load(open(p)))
print(len(refs), len(refs-reg))   # 1074 0
```

### 1f. Supporting queries for the disagreements

```cypher
// claims: "neither", no-ABOUT, no-ASSERTED_BY
MATCH (c:FDG3Claim) WHERE NOT (c)-[:ABOUT]->() AND NOT (c)-[:ASSERTED_BY]->() RETURN count(c); // 4
MATCH (c:FDG3Claim) WHERE NOT (c)-[:ABOUT]->() RETURN c.doc_id,count(*);                       // 9  (5 in 1051466194656, 4 in 1030622877502)
MATCH (c:FDG3Claim) WHERE NOT (c)-[:ASSERTED_BY]->() RETURN c.doc_id,count(*);                  // 6  (all 1030622877502)

// 9 global needs_review entities (contradicts "1 keep only")
MATCH (e:FDG3Entity) WHERE e.review_status='needs_review' AND e.scope='global'
RETURN e.entity_id,e.entity_type ORDER BY e.entity_type;

// per-filing mislabel evidence
MATCH (d:FDG3Document {submission_id:'100100979276'})
OPTIONAL MATCH (d)-[:HAS_MENTION]->(m:FDG3Mention)
OPTIONAL MATCH (c:FDG3Claim)-[:ASSERTED_IN]->(d)
RETURN count(DISTINCT m) AS mention_nodes, count(DISTINCT c) AS claims,
       count(DISTINCT m)+count(DISTINCT c) AS qa_"mentions"_(73);
MATCH (d:FDG3Document {submission_id:'100100979276'})-[:HAS_MENTION]->(m)-[:RESOLVES_TO]->(e)
RETURN count(DISTINCT e);  // 65 distinct entities (doc table says 66 "entities")
```

ECFS org check (read-only against the recorded evidence file):

```python
import json
res=json.load(open('/mnt/data/_ECFS_/gold_v3/ecfs_verification.json'))['results']
orgs=[x for x in res if x.get('type')=='Organization' and x.get('status')=='verified']
with25=[x for x in orgs if '25-110' in [str(p) for p in (x.get('proceedings') or [])]]
print(len(orgs), len(with25))   # 54 9
```

### 1g. Verdict on the prior scaling assessment (`ecfs-v3-scaling-assessment.md`)

| Claim | What the graph says | Verdict |
|---|---|---|
| 26 docs, 383 positions, 373 claims, 1,349 arguments, 840 evidence, 1,226 chunks, 1,686 mentions, 1,075 entities, 8,819 nodes | all match | CONFIRMED |
| "Total edges 22,476" | 22,476 is **internal-only** (both endpoints V3); 22,502 includes 26 v1 bridges | IMPRECISE (omits bridges) |
| "170 asserted / 63 **web_verified** / 829 candidate / 13 needs_review" | live status is `ecfs_filer_match`, not `web_verified` | CONTRADICTED (stale vocabulary; counts right) |
| Registry 1,084; candidates 851 (global 309, filing 542) | 851 = 309 global + 149 shared + 393 filing; "filing 542" collapses shared+filing | IMPRECISE (arithmetic right, labels wrong) |
| Reuse 843 single (78.4%), 121/2, 53/3, 21/4, 10/5, 18/6–9, 5/12, 3/18–24 | all match; table silently omits the 1 entity with 0 mentioning docs | CONFIRMED (minor omission) |
| Global types 373 single (69.7%), 80, 37, 45 (4+) | match | CONFIRMED |
| "Marginal rate flat ~34 new entities/filing" | the 33.7 cross-sectional figure reproduces (sum of per-filing unique = 843/25), but that is **not** an incremental rate. True chronological marginal (order filings by date, count first-seen entities) is **rising**: first-8 mean **23.4**, last-8 mean **41.5**. | CONFIRMED conclusion (accumulating); IMPRECISE metric |
| `CANDIDATE_RESPONSE` 2,266, ~90/filing, 188 largest, at confidence **0.33–0.36** | count/188/90 reproduce; confidence is **min 0.30, median 0.43, mean 0.44, max 0.78** | CONTRADICTED (confidence range wrong) |
| "538 ... excluded from global promotion" (Document 149, Topic 97, Quantity 74, Role 52, Metric 50, Method 47, Event 29, Product 29, Dataset 8, Other 5) | sum = **540** (1,075 − 535 global); the listed items sum to 540, not 538 | CONTRADICTED (arithmetic) |
| Topic+Metric+Quantity+Method = 268; ~2,900 at 275 | 97+50+74+47 = 268 | CONFIRMED |
| Docs at 275 ≈ 286 | 275 filings + NOI = 276 docs; 26×11 over-counts | IMPRECISE |
| 52 roles, 24 generic deferred, 10 dangling aliases, 5 duplicate name+type groups | 52 roles, 10 dangling alias rows, 5 groups confirmed; "24 generic" is 22 in the graph (Phase-3 tool counted 24) | CONFIRMED (generic count imprecise) |
| Reuse only ~22% here | 231/1,075 multi-filing = 21.6% | CONFIRMED |

---

## 2. Architecture findings (measurements + Cypher)

### 2.1 Converge or accumulate? — **Accumulating, and the true marginal rate rises**

Reuse distribution (how many filings mention each entity):

```cypher
MATCH (e:FDG3Entity) OPTIONAL MATCH (m:FDG3Mention)-[:RESOLVES_TO]->(e)
WITH e, count(DISTINCT m.doc_id) docs
RETURN docs, count(*) AS entities ORDER BY docs;
```

| Filings | Entities | Share |
|---:|---:|---:|
| 0 | 1 | 0.1% |
| 1 | **843** | **78.4%** |
| 2 | 121 | 11.3% |
| 3 | 53 | 4.9% |
| 4 | 21 | 2.0% |
| 5 | 10 | 0.9% |
| 6–9 | 18 | 1.7% |
| 12 | 5 | 0.5% |
| 18/19/24 | 3 | 0.3% |

Global-eligible types only (`scope='global'`): **373 / 535 single-filing (69.7%)**, 80 at 2, 37 at 3, 45 at 4+.

By type/scope (single-filing vs multi):

```cypher
MATCH (e:FDG3Entity) OPTIONAL MATCH (m:FDG3Mention)-[:RESOLVES_TO]->(e)
WITH e, count(DISTINCT m.doc_id) docs
RETURN e.entity_type type, e.scope scope,
       sum(CASE WHEN docs<=1 THEN 1 ELSE 0 END) one_filing,
       sum(CASE WHEN docs>1 THEN 1 ELSE 0 END) multi_filing, count(*) total
ORDER BY total DESC;
```

| Type | Scope | 1-filing | multi | total | 1-filing % |
|---|---|---:|---:|---:|---:|
| Organization | global | 116 | 67 | 183 | 63% |
| Document | shared | 122 | 27 | 149 | 82% |
| Person | global | 75 | 32 | 107 | 70% |
| Topic | filing | 78 | 19 | 97 | 80% |
| Technology | global | 64 | 32 | 96 | 67% |
| Quantity | filing | 71 | 3 | 74 | 96% |
| Role | filing | 45 | 7 | 52 | 87% |
| Standard | global | 43 | 7 | 50 | **86%** |
| Metric | filing | 45 | 5 | 50 | 90% |
| SpectrumBand | global | 38 | 11 | 49 | 78% |
| Method | filing | 46 | 1 | 47 | 98% |
| LegalAuthority | global | 25 | 9 | 34 | 74% |
| Event | filing | 28 | 1 | 29 | 97% |
| Product | filing | 25 | 4 | 29 | 86% |
| Proceeding | global | 12 | 4 | 16 | 75% |
| Dataset | filing | 8 | 0 | 8 | 100% |
| Other | filing | 3 | 2 | 5 | 60% |

**True chronological marginal rate.** The assessment's "unique to each filing" counts are cross-sectional, not incremental. Ordering the 25 filings by their `document.date` and counting entities seen for the first time gives:

| Segment | Mean first-seen entities / filing |
|---|---:|
| first 8 filings | **23.4** |
| last 8 filings | **41.5** |

Cumulative distinct entities reaches 1,074 by the last filing (graph 1,075 = +1 loader-only role). The slope does **not** decline; it rises. This *strengthens* the "accumulating" conclusion while *correcting* the assessment's method. Query used (read-only, from bundle `entity_map`):

```python
# order filings by document.date; per filing new = entities - seen
```

Takeaway: at 78% single-filing (70% for global-eligible) in a one-topic docket, the entity layer is accumulating. That is the hardest evidence in this review and it is reproducible.

### 2.2 Do the review queues scale? — **No, not as designed**

```cypher
MATCH (c:FDG3Claim)-[r:CANDIDATE_RESPONSE]->(:FDG3Request)
RETURN c.doc_id AS filing, count(r) AS n, min(r.confidence) mn, max(r.confidence) mx,
       avg(r.confidence) avg ORDER BY n DESC;
MATCH ()-[r:CANDIDATE_RESPONSE]->() RETURN count(r) AS total,
       min(r.confidence), percentileCont(r.confidence,0.5), avg(r.confidence), max(r.confidence);
```

- **2,266** `CANDIDATE_RESPONSE` links across **24** filings (filing `1042817716000` has none). Mean **94.4/filing**; largest **188** (`10428207122908`); confidence **min 0.30, median 0.43, mean 0.44, max 0.78**.
- Candidate entities: **851** registry / **829** graph (+13 needs_review).
- Linear projection to 274 filings (×274/25 ≈ 10.96): **≈24,800** candidate-response links and **≈9,300** candidate entities.

Conclusion: ~25k links at ~0.44 confidence is a permanent backlog, not a review queue. Exhaustive human adjudication is not viable; the queue needs a confidence threshold + stratified sampling + per-filing budget (the assessment's recommendation is sound on this point).

### 2.3 Is the scope policy sound? — **No for Topic/Metric/Method**

Non-global (canonicalization-exempt) inventory: Document 149 (shared), Topic 97, Quantity 74, Role 52, Metric 50, Method 47, Event 29, Product 29, Dataset 8, Other 5 = **540** entities (`1075 − 535`). The assessment says 538; both the total and the item sum are 540.

Growth/exemption mismatch: the exempt types are the fastest-growing and, in a single-topic technical docket, the most reusable. Evidence they already recur cross-filing despite being exempt:

```cypher
MATCH (e:FDG3Entity) WHERE e.scope='filing'
OPTIONAL MATCH (m:FDG3Mention)-[:RESOLVES_TO]->(e)
WITH e, count(DISTINCT m.doc_id) docs WHERE docs>1
RETURN e.entity_id,e.entity_type,docs ORDER BY docs DESC;
```

`topic:spectrum-sharing-and-coexistence` (9 filings), `topic:pnt-resilience` (6), `topic:public-safety` (5), `metric:base-station-loading-factor` (3), `metric:out-of-band-emissions-oobe` (3), `method:listen-before-talk-lbt` (2). Exempting these prevents promotion/dedup while they still accumulate — deliberate fragmentation. Document→`shared` was the right correction; the same logic argues for promoting recurring Topic/Metric/Method, or accepting downstream reconciliation explicitly. Standards (86% single) and SpectrumBands (78% single) — both promotable — are the clearest signs of filing-local variants of shared concepts.

### 2.4 Role layer — **least finished, most per-filing**

- 52 `Role` entities; 0 `FDG3Role`; **6** `HOLDS_ROLE`; **6** `AT_ORGANIZATION` (coverage is ~6/52).
- Duplicate name+type groups (5): `vp of regulatory affairs` ×3, `counsel to the international bridge, tunnel & turnpike association` ×2, `executive director` ×2, `general counsel, nextnav inc` ×2, `chair of the board` ×2.
- Dangling aliases: **10** alias rows pointing at 3 missing canonicals (`role:university-transportation-center` ×3, `role:founder-originator` ×4, `role:domain-owner` ×3).
- Registry has 61 Role rows, 51 with zero mention rows (role mentions live in bundles). Bundles reference 51 role ids. One loader-created role (`role:lora-alliance:chair-of-the-board`) has no mention and is not in the registry (this is the ledger's "−1 loader-created role node").
- Every filing adds 1–5 titled signers; at 274 filings this is ~250+ roles with multiplying duplicates. Finish before volume.

```cypher
MATCH (e:FDG3Entity) WHERE e.entity_type='Role'
WITH toLower(e.name) n, count(*) c WHERE c>1 RETURN n,c;
MATCH (e:FDG3Entity) WHERE e.entity_type='Role' AND e.organization_name IS NULL RETURN count(*);
```

```sql
-- dangling aliases
SELECT a.alias_norm,a.canonical_id FROM alias a LEFT JOIN canonical c ON a.canonical_id=c.id WHERE c.id IS NULL;
```

### 2.5 Loader design (`load/load_v3_graph.py`)

- **Idempotent but not convergent.** `bnode`/`bedge` (lines 54–73) are pure `MERGE ... SET n += row`; re-running adds/updates but never removes. A relation deleted from a bundle persists forever unless `--reset` (line 427, `DETACH DELETE`). So the only clean path is a full destructive reload.
- **Not atomic.** Every batch of ≤500 is its own `run_write` with autocommit (lines 55–73); there is no transaction per filing. A failure mid-filing (or between chunks) leaves a partially loaded graph. `--reset` deletes everything *before* loading, so a failure there leaves an empty graph.
- **Drift handling is external.** The loader trusts bundles as the source of truth; registry/bundle alignment depends on `cleanup_registry`, `reconcile_v3_drift`, `promote_candidates`, `apply_global_decisions`, `verify_global_candidates_ecfs` running out-of-band. Parity is 0 today (verified), but there is no in-loader or CI parity gate.
- **Entity props are last-write-wins** (lines 137–157): name/status/scope for a canonical come from each filing's `entity_map`; the last filing loaded wins. Currently all 25 bundles agree (verified: 0 status/scope/name inconsistency), but any unsynced bundle would silently regress status on reload.
- **Role nodes are hardcoded** to `review_status='candidate'`, `scope='filing'` (lines 181–190) even if the registry asserted the role — a reload would demote an asserted role.
- **`GLOBAL_TYPES` is aligned** with policy: `{Organization,Person,Technology,SpectrumBand,Standard,LegalAuthority,Proceeding}`; `SHARED_TYPES={Document}`. Matches `tools/*` definitions. Good.
- **Provenance invariants are checked, not enforced.** `bedge` uses `MATCH` and silently emits no edge if an endpoint is missing (e.g. `SAME_FILING`/`SAME_PROCEEDING` if the v1 node is absent), so `ASSERTED_IN`/`HAS_POSITION` can silently vanish; `qa()` then reports it. Current state is clean (0/0), but the guarantee is post-hoc.

### 2.6 What breaks first at 274 filings? (ranked)

1. **Human adjudication / review queue.** ~24,800 `CANDIDATE_RESPONSE` at ~0.44 confidence + ~9,300 candidate entities. This fails first and hardest.
2. **Entity fragmentation / duplicates.** 78% single-filing (70% global); Standards/Bands/Technologies worst; role layer already has 5 duplicate groups and 10 dangling aliases. This compounds per filing.
3. **Resolver throughput & cost.** `lib/entity_registry.py:203-234` scores each ambiguous mention against **all** vectors (`self._vec.items()`), with a per-mention `commit` at line 191. O(registry) per mention, no ANN index, per-mention fsync. At ~10k+ canonicals this becomes the latency wall.
4. **Registry/bundle drift & parity.** It already required a 13-ID reconciliation pass; parity holds only because tools ran. No CI gate; a single out-of-band edit silently diverges the graph.
5. **Loader partial-load / atomicity / zero v3 tests.** A half-loaded graph or destructive `--reset` failure is unguarded; there is no regression harness.
6. **Neo4j volume.** Non-issue (~97k nodes / ~250k edges at 274 is trivial).

---

## 3. Code-review findings (`file:line`, described fix — not edited)

### Loader

- **`load/load_v3_graph.py:54-73`** `bnode`/`bedge` — MERGE-only, no stale-edge deletion, one autocommit per ≤500 rows. *Fix:* wrap each filing in a single explicit transaction; on load, reconcile per-document edges (delete edges for `doc_id` not present in the new bundle) or document that only `--reset` is supported.
- **`load/load_v3_graph.py:346-377`** `qa()` — line 359-361 names `claims_without_about` but tests `NOT (c)-[:ABOUT|ASSERTED_BY]->()` (i.e. *neither*). *Fix:* split into `claims_without_about` (9) and `claims_without_asserted_by` (6) and report the union explicitly.
- **`load/load_v3_graph.py:374-376`** `duplicate_canonicals` — keys only on `name+type+org`, hiding the 5 `name+type` Role duplicates. *Fix:* run all three keys (name; name+type; name+type+org) and report each.
- **`load/load_v3_graph.py:181-197`** loader-created Role node is always `candidate`/`filing` and is not written to the registry. *Fix:* merge Role identity against the registry (or record it in `mention`), and preserve an existing asserted status rather than overwriting.
- **`load/load_v3_graph.py:427-433`** `--reset` `DETACH DELETE` precedes loading with no staging/rollback. *Fix:* load into a shadow label / transaction and swap, or at minimum refuse `--reset` without a verified backup.
- **`load/load_v3_graph.py:240-241`** defective-ask detection is a hardcoded string-prefix match (`"20230 March 4"`, `"The Honorable"`). *Fix:* data-driven rule (malformed leading date / salutation) with a recorded reason.
- **`load/load_v3_graph.py:390-397`** freewheel relations use `MATCH (a:FCCDocGraphV3) WHERE a.claim_id=row.source_node OR a.entity_id=... OR a.mention_id=...` (and same for target). *Fix:* resolve by label/indexed id first; guard that each resolves to exactly one node, else record a dangling-relation error.
- **`load/load_v3_graph.py:206-211`** `SAME_FILING`/`SAME_PROCEEDING` bridges drop silently if the v1 `Filing`/`Proceeding` is absent; coverage can degrade with no signal. *Fix:* emit a counter for bridge misses and fail QA if `SAME_FILING != filings loaded`.

### Tools

- **`tools/verify_global_candidates_ecfs.py:175-180`** `strong()` gates only `Person` to 25-110; Organizations and Proceedings become `ecfs_filer_match` on an exact match in **any** docket. This is the direct cause of the false "54 Organizations matched in WT 25-110" claim (45/54 have no 25-110 evidence). *Fix:* require `"25-110" in proceedings` for every type (or introduce `ecfs_filer_other` for orgs too) and regenerate `PHASE4_REPORT.md`/`ECFS_VERIFICATION.md`.
- **`tools/phase3_filing_scoped.py:127-129`** writes a 5-key report, but `phase3_report.json` and `PHASE3_REPORT.md` on disk contain `scope_correction`, `roles`, `within_filing_duplicates`. *Fix:* compute those in the tool (or stop publishing values the committed tool cannot produce). This is a reproducibility/self-verification defect.
- **`tools/dedupe_registry.py:24`** `RANK` still lists `web_verified`; **`tools/triage_global_candidates.py:53`** queries `web_verified`; **`tools/verify_global_candidates.py:121-126`** *writes* `web_verified`. There are two verification tools with divergent status vocabularies. *Fix:* deprecate/alias the old tool and remove `web_verified` from rank/query paths.
- **`tools/dedupe_registry.py:156-163`** action is `keep` when `mentions>=2 or docs>=2`, so 8 `needs_review` globals are bucketed "review" and only 1 is "keep"; the QA prose conflates action with status. *Fix:* report status counts and action counts separately.
- **`tools/promote_candidates.py:40`** and `dedupe_registry` count from the registry `mention` table (1,631 rows), while the graph has 1,686 mentions (role mentions live only in bundles). Promotion/review counts therefore undercount. *Fix:* derive recurrence from the loaded graph or document the divergence.

### Resolver library

- **`lib/entity_registry.py:203-234`** `resolve()` scores every ambiguous mention against all stored vectors (`self._vec.items()`), and `_record` commits per mention (line 191). *Fix:* add an ANN index / blocking key, batch commits, and cache canonical type.
- **`lib/entity_registry.py:311`** stale `verified_web → web_verified` mapping. *Fix:* align to `ecfs_filer_match`.

### Tests

- **`tests/` contains zero references to `FDG3` / `load_v3_graph` / v3 tools** (`grep -rl` returns nothing). The entire v3 path is untested. *Fix:* add tests for (a) loader idempotency (run twice → same node/edge counts), (b) QA invariants (provenance, orphan, dup keys), (c) bundle↔registry parity, (d) role canonicalization/dedupe, (e) `--reset` atomicity.

### Self-verification risk (explicit)

- `qa()` runs inside the loader and writes `qa_v3.json`, which the docs then cite as proof the load is correct. The gate only checks the invariants the loader chooses (and uses the weaker `name+type+org` duplicate key). State producer and verifier are the same code path.
- `phase3_report.json` publishes numbers the committed tool does not compute (above).
- `verify_global_candidates_ecfs.py` writes both the statuses and the success report (`ECFS_VERIFICATION.md`); the "63" is self-reported by the same pass that applies it.
- Recommendation: an independent, read-only verification script (like the parity scan in §1e) should gate CI on node/edge totals, status distribution, scope totals, parity, and the three duplicate keys.

---

## 4. What I could not verify, and why

1. **Correctness of the 373 LLM triage/adjudication decisions** (`global_candidate_decisions.json`). Only recorded outputs and reasons exist; re-running the LLM is non-deterministic and out of scope. I verified the *final bucket counts* (372 keep + 1 merge_applied), not that each `keep`/`merge` was the right call.
2. **The historical "1,115 stale manifest" canonicals.** No snapshot at 1,115 exists; the earliest backup is 1,093. Ledger from 1,093 onward is confirmed; 1,115 is UNVERIFIABLE.
3. **Phase-3 "within-filing duplicate = 0" and the 186-node scope-correction delta.** Not computed by the committed `phase3_filing_scoped.py`; only the final aggregate scope counts are independently confirmed. The per-filing duplicate claim is UNVERIFIABLE as produced.
4. **Live ECFS API reproducibility.** I used the recorded `ecfs_verification.json` evidence (read-only). Re-querying the API would need the live keys and network, and would still only re-test today's ECFS state, not the historical pass.
5. **Whether single-filing entities are genuinely distinct vs resolution misses.** This is the core precision/recall question and requires gold sampling (Phase 6). The graph alone cannot distinguish a correct one-off from a false split. My fragmentation finding is about *structure and slope*, not correctness of individual links.
6. **The 36 `ecfs_filer_other` persons.** Recorded but not validated (as the docs themselves note).
7. **Exact provenance of every "asserted" entity.** I confirmed asserted-by-source counts (140 recurring + 19 dictionary + 5 document_metadata + 5 cleanup:phase1 + 1 review), not the merits of each.
8. **The 54 vs 9 organization question's ground truth.** I can prove the *evidence* does not list 25-110 for 45 orgs; whether each org genuinely participated in 25-110 would require reading those filings — beyond a graph reconciliation.

---

## 5. Top 5 things to fix, prioritized

1. **Identity integrity of `ecfs_filer_match` (correctness bug + false doc claim).**
   `tools/verify_global_candidates_ecfs.py:175-180` must docket-gate Organizations/Proceedings to 25-110 (or classify cross-docket matches as `ecfs_filer_other`). Only 9/54 orgs have 25-110 evidence. Regenerate Phase 4 reports. This is the only finding that currently overstates verified identity.

2. **Make QA and reports reproducible, and verify independently.**
   Fix `phase3_filing_scoped.py` to emit the numbers its report contains; split the `claims_without_about` metric; add the independent parity/duplicate/scope scan (§1e) to CI. Today several headline numbers are produced by the same code they are meant to audit.

3. **Add v3 tests and make the loader atomic + convergent.**
   Zero v3 tests exist. Add idempotency (run-twice), provenance-invariant, parity, and role tests; wrap each filing load in one transaction; define stale-edge semantics; protect asserted role status on reload; make `--reset` safe.

4. **Fix entity fragmentation and finish the role layer before expansion.**
   78% single-filing (70% global) and a rising true marginal rate mean the entity layer accumulates. Reconsider promoting recurring Topic/Metric/Method (not exempt them); merge the 5 duplicate role groups; resolve the 10 dangling aliases; add `HOLDS_ROLE`/`AT_ORGANIZATION` coverage. Do this at 26, not 274.

5. **Replace exhaustive review with a sampling model, and add an ANN index.**
   ~24,800 `CANDIDATE_RESPONSE` at ~0.44 confidence is unadjudicable; adopt confidence thresholds + stratified sampling + a fixed per-filing budget. Move `resolve()` to ANN + batched commits before the registry reaches ~10k canonicals.

---

## 6. Bottom line

The QA gate and the reconciliation ledger are largely **accurate**: orphans, unresolved mentions, status counts, scope counts, the canonical ledger (verified from backups), phase ordering 1→2→4→3, promotion counts, and bundle/registry parity (0 missing) all reproduce. The genuine problems are not in the headline totals but in **what the documentation implies**: the per-filing table's column labels, the "1 keep" vs 9 `needs_review` wording, the "4 claims without ABOUT" vs 9, the "538 exempt" vs 540, the response-confidence range, the role counts, and — most importantly — the claim that **54 Organizations were matched in WT Docket 25-110** when the recorded evidence supports only 9.

The prior scaling assessment's *conclusions* survive scrutiny (accumulating entities, unscalable review queue, over-broad scope exemptions, unfinished role layer), but several of its *measurements* are wrong or mislabeled: the confidence range (0.33–0.36 vs measured 0.44 mean), the exempt-entity total (538 vs 540), the "flat marginal rate" method (cross-sectional, not incremental — the real marginal rises 23→42), and stale `web_verified` vocabulary. Its central recommendation — measure convergence, gold-sample the resolver, cap the review queue, add ANN, revisit scope — is the right agenda.
