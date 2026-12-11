# CHECKPOINT — start here

**Written:** 2026-12-10 (evening PST). **Repo:** `/home/eric/_ECFS_`. **HEAD:** `8aa9046`.
**Working tree:** clean (0 untracked, 0 modified).

This file is the "start here tomorrow" handoff. It is overwritten at each checkpoint.

---

## 1. One-line state

The ECFS v3 content graph works, but its **identity layer is wrong** and must be
replaced with v1's discipline. The codebase is now fully committed, the diagnosis is
written down, and the four owner decisions are locked. Nothing is half-done.

## 2. What was done today

| # | Action | Artifact |
|---|---|---|
| 1 | Independent read-only review of the v3 pipeline vs the live graph | `~/Desktop/ecfs-v3-review-findings.md` |
| 2 | Diagnosis of ECFS name reliability + proposed identity/evidence model | `docs/IDENTITY_EVIDENCE_MODEL.md` |
| 3 | Three read-only probes that reproduce every number in (2) | `docs/identity-evidence/*.py` |
| 4 | **Committed 56 previously-unversioned files + 11 modified files** | commits `831e6b7`, `d092600`, `bd582f9`, `0842696`, `8aa9046` |

**The most important thing today was #4.** A third of the repo — including the entire v3
pipeline — existed only on disk. It is now recoverable.

## 3. Owner decisions locked (2026-12-10)

1. **Evidence ladder** — keep `ecfs_filer_other_docket` as its own labeled rung; report
   both numbers instead of hiding the 45 organizations that don't match 25-110.
2. **Firecrawl** — burn the monthly credits (98,379 left, period ends **2026-12-20**).
   Search-then-batch-scrape harness; law firms first (960 strings), then the 4,926
   duplicate clusters (~30k credits total). There is **no batch-search endpoint** —
   search is 2 credits/10 results; `batch` applies to scraping.
3. **v1 vs v3** — **keep v3's content graph; replace v3's identity layer with v1's
   discipline.** Do *not* drop v3: it holds the 26-document content graph. Blast radius
   confirmed at ~2,700 lines / ~15 files (~15% of ~18,155).
4. **Law firms** — same normalization + web verification, modeled as v1 does
   (`Filer.kind='law_firm'`, `REPRESENTED_BY`). v3 has **no** law-firm type today.

## 4. First actions tomorrow (in order)

1. **Build the law-firm harness** — `fc.py search` per firm, then `fc.py batch` the
   result URLs. Prove the pattern on ~20 firms before running all 960.
2. **Swap the normalizer** in `load/load_v3_graph.py` to `lib/normalize.normalize_name`
   (v1's). Add the trailing-`(ACRONYM)` strip rule. Verified effect: T-Mobile 6 → 1
   identity; 25-110 187 → 181 keys.
3. **Add `filer_name_raw` + `id_submission` + `as_of` to `FDG3Mention`** — currently the
   raw ECFS string is discarded at extraction time. This blocks everything else.
4. **Bridge** `FDG3Entity` → `:Filer` (today: **zero edges**).
5. Then the review's top-5 fixes, starting with the `ecfs_filer_match` docket-gate
   (`tools/verify_global_candidates_ecfs.py:175-180` — gates only Persons, so 45 of 54
   organizations are wrongly `verified`).

## 5. Numbers to not re-derive

| Fact | Value |
|---|---|
| Total nodes in DB | 650,964 (grew by 3 when the test suite loaded pending filings) |
| `:Filer` | 198,677 — of which **856 are law firms** |
| `:Filing` | 391,825 · `:Proceeding` 20,492 · `:Document` 21,567 |
| `:FCCDocGraph` (v1 content) | 1,534 nodes / **5 documents** — a dead end, zero edges to the catalog |
| `:FCCDocGraphV3` (v3 content) | 8,819 nodes / **26 documents** — the valuable work |
| v3 → v1 bridges | `SAME_FILING` 25 · `SAME_PROCEEDING` 1 (documents only, **no entity bridges**) |
| 25-110 filer strings | 194 distinct, **11 variant clusters**, 23 with trailing `(ACRONYM)` |
| T-Mobile variants | 9 raw → v1 normalizer **1** identity / v3 normalizer **6** |
| Cross-docket (32 dockets) | 193,159 filer strings · 4,926 duplicate clusters (snapshot 2026-12-10 16:18) |
| Firecrawl | 98,379 credits · period ends **2026-12-20** · concurrency 50 |
| Tests | 135 passed, 1 failed (see §7) |

## 6. Reproduce the analysis

```bash
cd /home/eric/_ECFS_
venv/bin/python -B docs/identity-evidence/in_docket_variants.py
venv/bin/python -B docs/identity-evidence/normalizer_compare.py
venv/bin/python -B docs/identity-evidence/cross_docket_variance.py
```

All read-only (raw pulls + registry, `mode=ro`). No writes, no network.

## 7. Known state / gotchas

- **Test suite: 135 pass, 1 fail.** `tests/test_loaders.py::test_loader_rerun_is_noop`
  fails because the daily ETL queued new filings, so the loader correctly adds them
  (650,961 → 650,964 nodes). **Data drift, not a defect** — `load/load_filings.py` is
  untouched. Re-running the loader in the test *did* mutate the live graph by 3 nodes /
  4 edges (benign: real pending data).
- **Pre-commit hook:** any commit touching code must also update `docs/` or `NOTES.md`
  in the *same* commit. Honor it; do not `--no-verify`.
- **Neo4j password** lives in the `pass` store (`ecfs/neo4j_password`), never in `.env`
  (which holds only `NEO4J_URI` / `NEO4J_USER`).
- **Naming is genuinely confusing** and worth fixing: the README says "v1", the commit
  messages say "V2", the database says "V3" — same numbers, different meanings.
- **OpenCode permission prompts:** if you hand a brief to the coding agent, keep all
  paths *inside* the repo or it stalls on `external_directory` prompts. `opencode --auto`
  avoids this (recorded in the `opencode` skill).
- **OpenCode review session is resumable:** `ses_d9deccec0ffet3v2vlazEFCcgZ`
  ("ecfs-v3-review-brief.md Read-Only Review") holds the full transcript of the 60-tool-call
  review. Resume with `opencode -s ses_d9deccec0ffet3v2vlazEFCcgZ` (add `--auto` to avoid
  permission stalls). The TUI process was killed at checkpoint time — nothing is lost, the
  conversation lives in `~/.local/share/opencode/opencode.db`.

## 8. Still open (not blocking)

1. How much web verification to buy — all Organization/Person types (~9,000 entities), or
   only above a recurrence threshold, or on demand when a memo cites them?
2. Does `Filer` (v1) or `FDG3Entity` (v3) survive long-term? This checkpoint assumes v3's
   content absorbs v1's *policies*, not that the two merge.
3. `CHELSEY BROADCASTING` / `SHERJAN BROADCASTING C0` spellings (owner, since 2026-12-04).
4. The 392 display/raw mismatches in `docs/DISPLAY_NAME_CANDIDATES.csv` (owner review).
