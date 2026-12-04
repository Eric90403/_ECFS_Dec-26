# V2 text-enrichment scope — pilot: WT Docket 25-110 (PNT / GPS alternatives)

**Status: SCOPED, NOT EXECUTED — awaiting owner approval (2026-12-04).**

## 1. Pilot docket decision

**Selected: WT Docket No. 25-110 — "Promoting the Development of
Positioning, Navigation, and Timing Technologies and Solutions"**
(Wireless Telecommunications Bureau; established by Public Notice issued
2025-03-06; "Exploring Alternatives to GPS"; ANPRM comment period closed
2025-05-13; proposed-rule stage per reginfo RIN 3060-AM01, NPRM July 2026;
contact: Melissa Conway, Mobility Division).

Owner also weighed 16-142 (ATSC 3.0 — deepest familiarity). Rejected as
*pilot*, retained as the *scale target*:

- **Size**: 25-110 ≈ 400+ standard filings (owner estimate) vs 16-142 =
  2,296 standard + 5,815 express (5.7×). A pilot must be human-evaluable.
- **Topical coherence**: PNT is one technology domain → bounded entity
  vocabulary (GPS, Galileo, GLONASS, augmentation systems, timing,
  direct-to-device, RTCA, associations, SpaceX/Starlink) → extraction
  precision is measurable against owner ground truth. 16-142 spans a decade
  of heterogeneous ATSC 3.0 eras.
- **Modernity**: 2025-26 filings = consistent ECFS structure; D50
  attachment route reliable.
- **Exercises the whole chain**: 25-110 was never walked. The graph holds
  only **8 incidental cross-filed filings** (all cross-listed with 16-142,
  two of them Dec-2026) and **zero FR-spine links** (opening PN = FR ID
  286620, 2025-03-26). The pilot must prove docket ingestion (scope add →
  walk → load → reconcile) — v2 repeats this for every new docket.
- **Bridge bonus**: the existing 16-142 cross-filing gives a ready-made
  multi-docket test case.

## 2. LLM endpoint (migrated 2026-12-04)

- **Model**: `qwen4-35b-a3b-fp8` (Qwen4-35B-MoE, FP8), vLLM TP2 at
  `http://100.80.65.112:8009/v1` (TRX50 via Tailscale), OpenAI-compatible,
  **max_model_len 1,048,576**.
- **Smoke test (2026-12-04)**: `GET /v1/models` ✓; chat completion ✓ —
  `content` clean; **thinking ON by default**, reasoning returned in a
  separate `reasoning` field (34 reasoning tokens on a trivial prompt).
  The old qwen38 pitfall (content=null unless `enable_thinking=false`) is
  **obsolete**.
- **Reasoning policy (owner directive 2026-12-04): xhigh reasoning for any
  call that requires reasoning** — extraction judgment, entity-link
  adjudication, QA, summarization run with thinking on; budget `max_tokens`
  generously (reasoning tokens count against completion; 16k+ for
  reasoning-heavy calls). Bulk classification calls may use
  `chat_template_kwargs: {"enable_thinking": false}` if throughput demands
  (verify `content` non-null first).
- 1M context changes extraction granularity: whole-document extraction in
  single calls becomes viable (fewer calls, better cross-section
  coherence); chunk-level calls remain necessary for citation grounding.
- Pipeline scaffolding points here, not cloud APIs (standing preference).
- Docs updated 2026-12-04: `local-vector-db` skill (TRX50 section), agent
  memory, user profile (xhigh directive). Repo had no stale endpoint refs.

## 3. Corpus sizing (pilot)

| Material | Count | Source | Notes |
|---|---|---|---|
| Standard filings | ~400+ (owner est.; measure via filingstatus agg at walk) | ECFS API walk | graph holds 8 incidental today |
| Express filings | unknown (ANPRM wave expected) | ECFS API | open Q2: include vs standard-first |
| Attachment PDFs | ~1/standard filing | D50 plural route (pinned UA) | `pdftotext -layout`; cache empty since D38 purge |
| Express text | inline | `/filing/{sid}` `text_data` (D6) | fetches retired — re-fetch if included |
| FR context | opening PN (FR 286620) + NPRM-era docs | FR spine / edocs | 0 links today; ingestion phase adds them |
| Vector chunks | est. 4-8k (400 docs × 10-20) | Stella-1024 :8003 | new Qdrant collection (open Q3) |

## 4. Pipeline architecture (phases)

**Phase 0 — Ingestion** (~1-2h): add 25-110 to the scope list in
`fetch/fetch_filings_docket.py`; walk + load via existing machinery;
reconcile against `filingstatus` aggregations (W7); reconcile the 8
incidental filings as a subset; pull FR opening PN + linked documents.
Backup first.

**Phase 1 — Text fetch** (~2-6h unattended): standard attachments via the
D50 route (paced single worker, D25 Akamai discipline); express inline text
if included; store under `raw/ecfs-filing-text/` (empty since D38);
`pdftotext -layout`; quarantine error rows (D29 pattern).

**Phase 2 — Chunk + embed** (~1h): FR/eCFR chunker precedent (chunks_meta)
→ Qdrant collection (Q3); Stella-1024 embeddings; chunk payload carries
`(submission_id, page/section)` pointers. **Graph holds pointers only —
text never enters Neo4j properties.**

**Phase 3 — Extraction** (~0.5-1 day, mostly unattended): vLLM :8009 per
document (1M ctx → whole-document calls; chunk-level for citation
grounding). Schema sketch (refine after first sample):

- Entities: Organization/Person (→ **link to existing Filer nodes** via
  norm_key where possible — extraction enriches the 198k-Filer corpus, not
  duplicates it), Technology, Experiment/Study, Exhibit, Issue/Concept
  (OOBE, interference, funding…).
- Typed edges, **every one carrying provenance**
  `{source_document, extractor: model+version, method, confidence}`:
  - `MENTIONS` (Document/Filing → Entity)
  - `POSITIONS` (Filer → Technology/Issue: supports / opposes / raises /
    questions)
  - `CITES` (extends the existing text-mined CITES pattern, D27)
  - `EXPERIMENT_ON` (Org/Person → Technology/Experiment)
  - `DISCUSSES` (Filing → Issue) — low-confidence default, REVIEW-gated
- xhigh-reasoning calls: entity disambiguation, position extraction, QA
  pass over extraction output.

**Phase 4 — Entity link + write** (~0.5-1 day): extracted names →
`lib/normalize` + alias table (the D51 machinery: `alias_target`,
`plan_merges`); known parties → existing Filer nodes; unknown → candidate
nodes + REVIEW queue (ER v1 pattern: blocking + corroboration, D24
precision bar; **fuzzy never auto-merged**). Write typed edges; extend
`validate_graph.py`:

- **W9**: every MENTIONS/POSITIONS/EXPERIMENT_ON edge carries the
  provenance triple.
- **W10**: no text-mined edge re-assigns a structural fact (D27 extended —
  structural edges stay primary-source-only).

**Phase 5 — Query surface + evaluation** (~1 day): research API (:8005)
hybrid endpoints — Qdrant semantic recall → graph traversal (structural
filters: `kind`, `type`, docket, dates) → reranker; GDS discovery on the
enriched subgraph (Louvain/PageRank — already wired for coalitions).
Evaluate against owner ground truth (Eric knows 25-110): sample extraction
precision/recall on N=50 docs **before** any scale-up.

## 5. Query patterns to prove (owner's examples)

1. **"Who has run experiments on BPS"** —
   `(o)-[:EXPERIMENT_ON|MENTIONS]->(t:Technology)` traversal with
   doc-type filters; vector-recall fallback for synonyms.
2. **"OOBE issues in Comment & Ex Parte filings re: radio astronomy"** —
   structural filters (`kind='standard'`, `type IN ['COMMENT','EX PARTE']`)
   + vector recall on "out-of-band emissions"/"radio astronomy" + grouping
   by filer/docket.
3. **Discovery — "get acquainted with 25-110 / PNT / SpaceX"** — dossier
   endpoints + community detection + technology clusters + timeline
   generation. (SpaceX/PNT alignment is real: direct-to-device timing is a
   live PNT topic — discovery mode should surface it.)

## 6. Growth management (the "blow-up" analysis)

- **Typed, provenance-tagged edges are linear in mentions**: pilot ≈ 400
  docs × 5-50 mentions = 2k-20k edges — trivial vs the current 1.23M.
- **Never materialize untyped co-mention pairs** (N² per doc → 10M-1B at
  corpus scale — *the* real exponential). Co-mention is computed at query
  time over MENTIONS within a document.
- **Entity convergence**: extracted orgs/people resolve onto existing Filer
  nodes via norm_key/alias machinery — D51's hardening is exactly the v2
  entity-resolution backbone. New nodes only for genuinely new entity
  classes (Technology, Experiment, Exhibit).
- **Hub discipline**: traversals typed + directional + LIMIT; hub-heavy
  discovery via GDS, not raw Cypher.
- **Text lives in Qdrant + raw disk**; Neo4j holds pointers (no property
  bloat).
- **Extraction compute is the real bottleneck** (not storage): at corpus
  scale (391k docs) this is a multi-day vLLM campaign — resumable
  watermarks, single worker (repo pattern). The 400-doc pilot fits in
  hours.

## 7. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Extraction precision on technical-legal text (PNT jargon) | Owner ground-truth eval (N=50) before scale; confidence thresholds; REVIEW gates |
| Entity-link errors compound at scale | D24 precision bar; fuzzy never auto-merged; REVIEW queue |
| TRX50 availability (Tailscale single box) | Resumable/watermarked pipeline; retryable-error discipline |
| Akamai rate limits on attachment fetch | D25 pacing (single worker, backoff) — proven |
| Reasoning-token cost (thinking on by default) | `max_tokens` budgeting; verified thinking-off option for bulk calls |
| Scope creep to 16-142 before pilot proven | Explicit phase gate: owner sign-off on eval samples → scale |

## 8. Rollback & discipline

- Backup before every phase (`load/backup_db.sh`, readiness poll).
- Graph writes are additive (new labels/edges); extracted edges are
  deletable by provenance tag; pre-pilot graph untouched except ingestion
  (standard ETL path).
- `validate_graph.py` after every phase (+ new W9/W10 in pilot).
- NOTES.md decision entry at each phase gate.

## 9. Open questions (owner)

1. **Confirm 25-110 as pilot** (recommended) vs 16-142?
2. **Express wave**: standard-only first (recommended — denser signal,
   cleaner eval) vs include from the start?
3. **Qdrant layout**: new collection per docket (recommended:
   `fcc_dockets_25_110`, clean rebuilds) vs metadata-tagged `fcc_docs`?
4. **Schema sketch** (Technology/Experiment/Exhibit nodes; MENTIONS /
   POSITIONS / EXPERIMENT_ON edges) — OK as a starting point, refined after
   the first extraction sample?
5. **Phase-gate authority**: does pilot eval require your sign-off before
   the scale phase, or auto-advance on a precision threshold?

## 10. Effort summary

| Phase | Agent time | Unattended |
|---|---|---|
| 0 Ingestion | 1-2h | walk ~1h |
| 1 Text fetch | 1h setup | 2-6h |
| 2 Chunk + embed | 1h | ~1h |
| 3 Extraction | 0.5-1 day | inference hours |
| 4 Link + write | 0.5-1 day | REVIEW queue |
| 5 Query surface + eval | ~1 day | — |
| **Total** | **~3-5 days** | mostly unattended |
