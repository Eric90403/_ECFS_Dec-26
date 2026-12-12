# Archive: v3 Deep Document Graph & Early Prototypes

Archived on branch `cleanup/foundation-v1-v2` (2026-12-12) to separate experimental
deep-graph extraction from the production v1 + Qdrant + v2 warehouse foundation.
Nothing was deleted — all files were moved with `git mv` so full history is intact.

## What is here

- `lib/`: `entity_registry.py`, `roles.py`, `web_verify.py`
- `load/`: `load_v3_graph.py` (`:FCCDocGraphV3`), `load_doc_graph.py` (early `:FCCDocGraph` 5-doc prototype)
- `tools/`: 15 v3 bundle, registry, resolution, triage, and ECFS/web verification scripts
- `sandbox/`: interactive HTML triage and freewheel extraction prototypes
- `triage_docs/`: 20 WT Docket `25-110` phase/QA/triage reports (formerly `fcc_doc_graph_triage/`)
- `docs/`: `V3_PIPELINE_REVIEW.md`, `BRIEF_MOVE3_MENTION_PROVENANCE.md`, `WIFI_ALLIANCE_25-110_GRAPH_REPORT.md`
- `tests/`: `test_mention_provenance.py`

## What stayed in production

- `lib/normalize.py` (`identity_key`, `strip_trailing_acronym` — Move 2)
- `tools/verify_lawfirms.py` (Firecrawl law-firm web evidence harness — Move 1)
- Data on disk (`/mnt/data/_ECFS_/gold_v3/`, Neo4j `:FCCDocGraphV3` nodes) is untouched.

## Known issues to fix when reviving v3 surgically

See `archive/v3/docs/V3_PIPELINE_REVIEW.md` and the 2026-12-12 audit:
1. `lib/entity_registry.py`: fallback alias lookup at line 316 uses lowercase `norm()` against `identity_key()` (UPPERCASE); `NOW` is frozen at import time; `resolve()` does O(N) vector scan + per-vector SQLite query + per-mention commit; imports private `sandbox.extract._call_json`.
2. `load/load_v3_graph.py`: reads `noi-25-110.document.json` at import time; drops & recreates all 15 constraints on every run; non-atomic autocommit batches; hardcodes `docket:'25-110'` on `SAME_PROCEEDING`; overwrites Role `review_status` to `candidate`.
3. `tools/verify_global_candidates_ecfs.py`: `strong()` docket-gates only `Person` (45/54 orgs match other dockets).
4. Stale `web_verified` / `verified_web` vocabulary across `web_verify.py`, `entity_registry.py`, `verify_global_candidates.py`, `triage_global_candidates.py`, `dedupe_registry.py`.
5. Scope & volume: ~340 nodes/filing and ~94 low-confidence `CANDIDATE_RESPONSE` links/filing do not scale to 100k docs without selective extraction, confidence thresholds, and ANN indexing.
