# Plan & Implementation Progress

Source of truth: the approved plan
(`~/.local/share/kilo/plans/1795807765453-ecfs-graph-v1-plan.md`, task IDs
0–12). This ledger maps each task to its implementation state with evidence.
Decision log: `../NOTES.md` (D1–D53). Architecture: `ARCHITECTURE.md`.
Data model: `DATA_MODEL.md`. Last updated: 2026-12-05.

## Task ledger

| Task | State | Evidence / artifacts |
|---|---|---|
| 0 — empirical probe | **done** | NOTES.md D1–D13; probe archive `/mnt/data/_ECFS_/raw/probe/2026-11-28/`; findings: Akamai header gate, `[gte]/[lte]`-only date syntax, `text_data` detail-only, `/v2` routes dead, DEMO_KEY works, EDOCS degraded (fallbacks), FR/eCFR verified live |
| 1 — scaffold | **done** | `~/_ECFS_` git repo (3+ commits), `.env` (NEO4J_PASSWORD set, ECFS_API_KEY pending Eric), venv (python 3.14, no-pip bootstrap + get-pip), `lib/{fetch,graph,config,normalize,text_hash,er}.py` |
| 2 — ontology/schema | **done; W1–W3 fixed** | 9 constraints + 17 indexes; node/edge catalog in `DATA_MODEL.md`; audit wrongs W1 (Bureau absent), W2 (staff pseudo-Filers), W3 (RuleSection truncation) all resolved (D32/D33) and pinned by `tools/validate_graph.py` (D34, nightly in ETL) |
| 3 — Neo4j provisioning | **done** | Neo4j 5.26.0 + GDS 2.20.0 + Temurin 21 under `/mnt/data/_ECFS_/opt/`; `neo4j-ecfs.service` enabled; D14 gotchas (G1+ZGC clash, set-initial-password ordering) |
| 4 — Tier 1 proceedings | **done** | 20,283 rows fetched, 20,279 unique → 20,480 nodes (FR/ECFS added); loader idempotent (double-run verified) |
| 5 — Tier 2 filings | **in progress** | 11 of 18 starter dockets COMPLETE and reconciled EXACTLY against `aggregations.filingstatus_description` (D30): 03-185, 12-268, 12-269, 14-252, 02-278, 15-137, 15-78, 14-191, 24-626, 17-314, 15-1183=0 (document, not docket — D27). **ER review COMPLETE (D46/D47; graph-side application corrected by D51 — see task 7): rounds 1+2/3 fully applied — 2,444+ pair decisions, queue empty, 43 JOINT_MEMBER edges / 22 coalitions, 598→614 alias rows. Validation 8/8.**
**COMPLETE (2026-11-29, confirmed 07:20 PST): all 31 in-scope dockets fetched, loaded, and reconciled exactly vs filingstatus aggregations** (D44: daily ETL observability hardened — unbuffered logs, per-docket start lines, exit-2 = warn+continue; daily sync scope = all 31 via --starter+priority since D39) (walks self-verify since D43; 92-264 closed via tools/drain_gap.py). Final graph: 20,490 Proceedings (all ECFS) / 391,551 Filings (74,288 standard + 317,263 express metadata) / 199,140 party Filers / 21,101 FR Documents / 7,807 Rulemakings / 183 RuleSections with full eCFR text / 438 AMENDED_BY. Remaining owner TODO: the ER review worksheet (807 pairs) + Dec 17 Open Meeting watch (22-459 R&O). Daily ETL carries incremental syncs from here. **D41 + addendum purges executed**: 18-152, 16-106, 96-45, 02-278, 14-57, 15-149 + 16-42 + 26-131 removed from queue + raw cache (~1.17 GB) + graph (818k filings deleted total, 548k orphan Filers pruned); scope now 9 corpus + 22 MB dockets; graph at 37,477 filings / 13,498 Filers; VALIDATION PASSED 8/8 |
| 6 — campaigns + config | **built; activation pending** | `lib/text_hash.py` (pinned spec), `load/compute_campaigns.py` (recompute-from-scratch), per-docket threshold map; 0 campaigns yet — chronological grind hasn't reached 2014-2015 deadline waves; 14,332 express rows hashed |
| 7 — entity resolution | **COMPLETE — owner-adjudicated (D47), graph application corrected (D51)** | round-1 (807 pairs) + round-2/3 (2,098 pairs, rules-assisted: D46/D47) fully labeled by Eric: 580+1,864 rejected, 677 same→598 alias rows, 238 coalition→43 JOINT_MEMBER across 22 coalitions. Queue EMPTY. NAB aggregated 950 filings; Microsoft asymmetry verified. Post-apply shells pruned; VALIDATION 8/8 — **D51 (2026-12-04)**: D47 had committed the alias table but not the graph (571 alias nodes still live); cycle-safe `apply_aliases` + `alias_side` fix + loader `alias_target` durability landed; 496 round-3 `same` decisions fully applied; 4,361 duplicate parallel edges swept; display hygiene (15 typo fixes + 645 artifact cleanups; `docs/DISPLAY_NAME_CANDIDATES.csv` for the rest); 4,284 NULL-raw provenance edges repaired (100%, `docs/PROVENANCE_REPAIR_SCOPE.md`); tests 38/38 |
| 8 — truth spine | **done (v1 depth)** | FR: 21,101 docs (full history via year windows, D28) → 7,807 Rulemakings, 8,356 COMPRISES; eCFR: 183 RuleSections w/ history+text, 438 AMENDED_BY (heuristic, W5); chunks_meta CITES 241; staff-doc Documents 539; doc-vs-docket category fix applied (D27) |
| 9 — research API | **done (v1 endpoints)** | :8005 systemd service, read-only; `/health`, `/rulemaking/{key}/dossier` (+sibling_rulemakings), `/docket/{id}/dossier`, `/filer/{name}/profile`, `/rule/{section}/history`, `/coalition/{seed}` (GDS Louvain+PageRank) — all smoke-tested |
| 10 — analysis starter kit | **done (10 queries)** | `queries/01..10*.cypher` — top filers, coalitions, bureau workload, type timeline, cross-docket participation, campaign-vs-standard, rulemaking dossier, rule history, ER queue, shared counsel |
| 11 — incremental sync | **done** | `ecfs-etl-daily.timer` (05:30), `ecfs-etl-weekly.timer` (Mon 04:30), resumable watermarks; done-state re-walk semantics (D26) |
| 12 — validation & ops | **gate complete (D48)** | backup verified (11.5 MB dump, keep-14); `tools/validate_graph.py` (D34) — 8 invariant checks, all passing, wired into daily ETL as a blocking step; D30 `filingstatus` reconciliation in the grind cycle; pending: ER 30-pair final review (02-278 campaign spot-check retired with D38/D41) |
| V2 text + graph enrichment (25-110) | **in progress (D52-D55)** | V2 text: 270/270 standard filings, 293 attachments, 8,905 chunks. Active GPU collection `fcc_25_110_trx` = 8,879 points green (CPU baseline `fcc_25_110` purged, D56). `fcc_docs_trx` = 3,230 GPU points. V2 graph: 38-question NOI spine; extraction/canonicalization/loader/evaluation; W9-W11; query/API surfaces. Pilot + gold gate precedes full 267-filing load. |

## Deferred (planned, not failures)

- **Owner review (D51)**: `docs/DISPLAY_NAME_CANDIDATES.csv` (392 display/raw mismatches); `CHELSEY BROADCASTING` / `SHERJAN BROADCASTING C0` spellings unresolved (Eric, 2026-12-04) — remind when relevant.

- 17-108 / 14-28 mega-dockets (plan task 5: exclude >~1M until campaign
  structure proven; D22).
- `ADDRESSES` Filing→RuleSection edges — no `rule_parts[]`/contact/address
  fields in today's ECFS API (D6, D19); v2 via PDF OCR.
- Exact FR→eCFR changed-text mapping (v2; FR amendment XML).
- No-RIN Rulemaking clustering (v2 derivation; W4).
- Beard-entity/front-group layer (v2; funding truth not in FCC sources).
- **Express detail fetches + scheduled Campaign aggregation (D38, owner scope correction; on-demand tooling kept).**
- ~~Headless-Chrome express attachments~~ **CLOSED 2026-12-04 (empirical):**
  25/25 recent express filings sampled (Oct–Dec 2026, multiple dockets) carry
  zero attachments — the express portal is text-only, and express text is
  inline `text_data` on the single-record endpoint (D6), already retrievable
  with the pinned client. Standard-filing binaries resolved by D50 (plural
  `/ecfs/documents/{sid}/{n}` route, pinned-UA curl); FCC-issued docs remain
  on docs.fcc.gov (D11). No Chrome dependency remains for filing texts.

## Retrieval-failure ledger (all resolved or in flight — 2026-11-28)

Resolved: 15-1183 doc-vs-docket (D27) · walk offset-cap stalls (D26) ·
`[since]` filter banned (D5) · Akamai burst + pacing (D25) · 3,433 express
error rows quarantined (D29) · FR 10k cap → year windows (D28) · FR fields
dict-overwrite + page-loop 400 · 03-185 block drain · FILED_BY loader gap ·
closed-session flush crash · sequential worker fail-fast (D31) · 02-278
one-record delta (D30, express bucket itself drops it).

In flight: 18-152 grind (block drain), then 16-106/16-42/96-45/06-121/15-149/
26-131/14-57; express 02-278 detail grind queued behind summaries.

## Open owner decisions (blocking nothing, gating refinements)

1. FILED_IN semantics: keep ECFS proceedings-array semantics (current,
   verified) or split primary vs cross-listed.
2. Staff/bureau pseudo-Filers: Bureau nodes + exclusion from Filer space?
   (W1/W2)
3. FR doc_type ↔ FCC vocabulary: map or dual-property? (W6)

## Session log (high-level)

- **2026-11-28 morning**: task-0 probe (D1–D13); scaffold; Neo4j+GDS up;
  Tier 1 loaded; docket walk v1 built and corrected twice (block drain D16,
  UTC normalization); starter docket summaries for corpus dockets + 02-278
  reconciled exactly; ER v1; FR/eCFR spine loaded and validated.
- **2026-11-28 midday**: Akamai rate-limit burst → backoff, pacing, single
  worker (D25); walk rekeyed to date_submission (D26); express text grind
  designed (D20); research API + queries + timers + backups shipped.
- **2026-11-28 afternoon**: retrieval-failure sweep — doc-vs-docket
  fix (D27), FR full history (D28), express error-row quarantine (D29);
  ontology audit delivered (audit queries in session log; W1–W8 table in
  DATA_MODEL.md); grinds running single-worker with pacing.
- **2026-12-04 evening**: round-3 ER workstream closed (D51 + addenda 1–3): graph-side application corrected (cycle-safe apply, table normalization, loader durability); 496 same-decisions applied; duplicate sweep (4,361 edges); display hygiene (660); provenance repair (4,284 edges, 100%); commits 3ee0a6e / 6fe35c2 / f46adbe + count refresh.
- **2026-12-05 V2 (D52/D53)**: 25-110 standard-filing corpus fetched, OCR-salvaged, chunked, embedded, and indexed (`fcc_25_110`, 8,879 points). Chunker attachment bug fixed and re-indexed. Migration tooling productionized from the Hermes handoff; 38-question NOI issue spine extracted and quote-validated. Position/recommendation/argument extraction, canonicalization, idempotent loader, gold preparation, evaluation, W9-W11 validation, and five query/API surfaces implemented. A 25-filing stratified pilot is running; owner gold review gates the full 267-filing extraction/load.
- **2026-12-05 GPU embeddings (D54)**: production corpora rebuilt on TRX50 GPU/bf16 as `fcc_docs_trx` (3,230) and `fcc_25_110_trx` (8,879); ID parity and green status verified. GPU reranker enabled, server tail-padding fix applied, config defaults switched to TRX50 endpoints + `_trx` collection suffix. CPU collections retained as A/B baselines; `fcc_docs_4k` and editor `ws-*` excluded.
- **2026-12-05 topology (D55)**: legacy ers76 `stella-embeddings` and `bge-reranker` user units stopped and disabled; no local 8003/8004 listeners remain. All ECFS/Kilo inference uses TRX50. Kilo workspace index `ws-b8326ca7ee123120` rebuilt on GPU (1,174 vectors; 77/77 files complete). Current-state documentation reconciled; D52-D54 local-service notes marked historical.
- **2026-12-05 V2 pilot regenerated (D54 follow-up)**: all 25 pilot extractions re-run on `fcc_25_110_trx` with TRX50 issue-query vectors (old CPU vector cache moved aside); 25/25 done incl. the 2 previously missing sids, 0 validation errors. Next: gold worksheet + C5 eval gate.
- **2026-12-05 B1 issue review passed (owner)**: Eric reviewed `issues.json` (38 NOI-derived issues) and signed off on the spine and pipeline construction. C5 gold review in progress.
- **2026-12-05 quote-first arguments (D62/D63/D64)**: claim layer retired after gold review caught claim drift; owner observed v3 spans were premises/evidence with the supported argument undefined. Final shape (extract-v4): `Argument = {arg_type, claim_span (verbatim conclusion sentence, required), evidence_spans[]}`; recommendations are quoted spans; no paraphrase, no self-reported confidence. D64: extraction recall rebuilt — candidate coverage all chunks for filings ≤100 (NTIA 31/81 → 81/81 seen), no-thinking default (thinking path under-extracted 1 vs 10 positions on NTIA), span-shape hydration + mechanical boundary snapping, position/argument decoupling, gold prefill now includes all model positions with per-position `prefill_errors` hints (eval no longer hides flagged positions). Final pilot: 320 positions, 501 arguments, 83 flagged (26%), 1 zero-position filing; NTIA 1→9 positions / 2→24 arguments / 4 recommendation spans. Tests 106/106.
- **2026-12-05/06 reasoning-mode A/B (D65/D66)**: TRX50 vLLM accepts `reasoning_effort` ∈ {off, low, high, xhigh} (medium rejected); low collapses recall. Full 25-filing xhigh batch: 243 positions/499 arguments/3 flagged (1%) vs no-thinking 319/499/83 (26%); xhigh has a long-filing bail mode (4 filings → single generic I01 position; windowed extraction proposed as D67). Owner compared batches: **xhigh is the workflow default** (`--reasoning-effort` default; no-thinking remains fallback; `--reasoning-effort off` escape); xhigh batch at `enrichment/25-110-xhigh/` + `gold/25-110-xhigh/`. Bedrock `us.amazon.ergo-1.0` wired and A/B-tested (3 filings: 9/0, 11/0, 24/6; redacted reasoning, no control, ~4 min/filing); owner declined full Ergo batch — kept for on-demand only (`gold/25-110-ergo/`). Tests 107/107.
- **2026-12-06 qwen38 A/B (D67)**: `qwen38-flashnext-nvfp4` on :8007 (256k ctx, 4-way concurrency) tested on the same 3 filings: NTIA 1, oneNav 23 (short-deck over-extraction), Neology 1/1 error (long-filing bail to generic I01). Not adopted; xhigh Qwen4 remains default. Shard + no-vector-call wiring added (`--shard`, `--cached-vectors-only`, `ECFS_NO_VECTOR_CALLS` guards); comparison set at `enrichment/25-110-qwen38/` + `gold/25-110-qwen38/`.
- **2026-12-06 windowed extraction (D68, EXPERIMENT)**: long-filing bail addressed — `lib/windowed.py` + `extract_positions` window args (20K-char windows, 2-chunk overlap, threshold 50, window-level concurrency 8). Six long filings tested: NTIA 6→15 positions, NextNav-155 1→16, SIA-55 1→22, GPSIA-172 1→52, CARMEN-155 1→38 (43 fabricated spans flagged), Neology not windowed (49 Qdrant chunks ≤ threshold; rerun variance 1 vs 21 earlier). Citation healing at merge (unique-chunk match) fixed mis-cited quotes; gold at `gold/25-110-windowed/`.
- **2026-12-06 retrieval extraction prototype (D69, EXPERIMENT)**: Qdrant per-issue top-k sweeps tested as a replacement for full/windowed extraction. Not adopted: 198 positions across 6 filings (87% of issue-filing pairs — leading-question bias), evidence-span coverage of full-read spans only 14% at k=6 / 38% at k=24 / 63% at k=48. Verdict: RAG for targeted augmentation/discovery, not exhaustive gold extraction; windowed/full-context remains the gold base (`enrichment/25-110-rag/`, `gold/25-110-rag/`).
- **2026-12-07 evaluation harness + checkpoint (D68/D69 experiments)**: `tools/evaluate_extraction.py` fixed — reviewed-only gold rows; separate detection/stance/argument-type metrics; repeatable `--extractions-dir` candidates all scored against the same gold; latent `rec_data` bug fixed. `tools/measure_retrieval_coverage.py` added (D69 candidate-set coverage; merger bug fixed — RAG candidates now persist `retrieved_chunk_ids`). Active reviewed gold = 1 row (`gold/25-110-xhigh`, oneNav); harness runs are smoke tests, not gates: xhigh 1.0 (prefill source, circular), no-think detection F1 0.167, Ergo 0.909, qwen38 0.647, RAG 0.462; RAG candidate coverage claim 69.6% / evidence 77.8% / recommendation 40%. D68/D69 stay experiments until more gold is reviewed. Tests 121/121. Gold dirs: active `gold/25-110-xhigh/`; other batches under `gold/Archived_extractions/`.
