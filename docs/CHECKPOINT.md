# CHECKPOINT — start here

**Written:** 2026-12-12 (PST). **Repo:** `/home/eric/_ECFS_`. **Pre-checkpoint HEAD:** `c87619c`.
**Working tree:** clean (0 untracked, 0 modified). **Background jobs:** none running.

This file is the "start here" handoff for a fresh session. It is overwritten at each checkpoint.

---

## 1. One-line state

**Branch `cleanup/foundation-v1-v2` (2026-12-12):** Production foundation consolidated around
**v1 (metadata + truth spine + unified identity) + Qdrant + v2 (issue/position enrichment)**.
Broken `REPRESENTED_BY` Cypher queries and GDS graph collision/leak fixed in `load/research_api.py`
and `queries/10-shared-counsel.cypher`. v3 deep-graph pipeline, `load_doc_graph.py`, `sandbox/`,
and `fcc_doc_graph_triage/` archived cleanly to `archive/v3/` (via `git mv`, zero data deleted)
for future surgical revival. `master` remains untouched at `184f50f`.

## 2. What was completed (2026-12-10 → 2026-12-12)

| # | Work | Commit | Verified state |
|---|---|---|---|
| — | Initial repo checkpoint (56 untracked + 11 modified files) | `831e6b7`–`8aa9046` | Full v3 pipeline & triage docs under version control |
| — | Independent read-only review brought into repo | `ce41bdf` | `docs/V3_PIPELINE_REVIEW.md` (384 lines) |
| — | Identity & evidence model design note + read-only probes | `bd582f9` | `docs/IDENTITY_EVIDENCE_MODEL.md`, `docs/identity-evidence/*.py` |
| **Move 1** | Law-firm web verification harness + full run + scrape/ranking/junk fixes | `acc949b`, `d2b1f0e`, `c87619c` | `tools/verify_lawfirms.py`; **968/969 firms searched**, **797 (82%) with page content** across 643 distinct `.md` files under `/mnt/data/_ECFS_/identity/lawfirms/` (17 MB), **0 broken references**. Read-only w.r.t. Neo4j. |
| **Move 2** | Adopt v1 identity key + trailing-`(ACRONYM)` rule + alias rebuild | `acc949b` | `lib/normalize.py` (`identity_key`, `strip_trailing_acronym`, party-types only); `lib/entity_registry.py` (`rebuild_aliases`); `tools/rebuild_alias_index.py`; `tests/test_normalize_identity.py` (17/17 pass). T-Mobile 9 ECFS spellings → 1 (`organization:t-mobile`). Alias rows 3,204 → 3,079 (backed up first); **47 duplicate conflict clusters** surfaced to `/mnt/data/_ECFS_/gold_v3/ALIAS_CONFLICTS.json` (reported, not auto-merged). |
| **Move 3** | Mention-level provenance (`filer_name_raw`, `id_submission`, `as_of`) | `5c98f3a` | Written by **OpenCode** (`ses_d951df492ffeRJHyB23Gm3Zxjf`) from `docs/BRIEF_MOVE3_MENTION_PROVENANCE.md`. `load/load_v3_graph.py:load_filing()` + `tests/test_mention_provenance.py` (2/2 pass). Single-filing verification reload (`--sids 1042817716000`): all 104 mentions carry `filer_name_raw='Wi-Fi Alliance'` verbatim. |

Also fixed a live Firecrawl v2 bug in the `firecrawl` skill (`scripts/fc.py` + `references/api.md`):
`/v2/batch/scrape` requires `urls` as plain strings (not `[{"url": ...}]` objects), with
`formats`/`onlyMainContent` top-level.

## 3. Owner decisions locked (2026-12-10, D71)

1. **Evidence ladder** — keep `ecfs_filer_other_docket` as its own labeled rung; report both
   numbers instead of hiding the 45 organizations that don't match 25-110.
2. **Firecrawl** — burn monthly credits (**94,072 remaining**, period ends **2026-12-20**;
   ~4,307 spent on the law-firm run). Search-then-batch-scrape harness; law firms done, next
   are the 4,926 duplicate filer clusters (~25k credits). No batch-search endpoint exists.
3. **v1 vs v3** — **keep v3's content graph (`:FCCDocGraphV3`, 26 docs); replace v3's identity
   layer with v1's discipline.** Do *not* drop v3.
4. **Law firms** — same normalization + web verification, modeled as v1 does
   (`Filer.kind='law_firm'`, `REPRESENTED_BY`). v3 currently has no law-firm type.

## 4. Next actions (in order — nothing started yet)

1. **Reload the remaining 25 v3 filings** so all mentions carry `filer_name_raw`,
   `id_submission`, and `as_of` — right now only `1042817716000` (104 mentions) has them;
   **1,582 mentions in the other 25 filings** still lack them.
2. **Analyze the 797 captured law-firm pages** (`/mnt/data/_ECFS_/identity/lawfirms/`) into
   structured identity decisions (canonical name, aliases, renames, mergers/successors — e.g.
   Dow Lohnes → Cooley 2014, Wiley Rein & Fielding → Wiley Rein 2008).
3. **Bridge `FDG3Entity` → `:Filer`** (today: **0 edges**; only documents/proceedings bridge).
4. **Review & resolve the 47 alias conflict clusters** in
   `/mnt/data/_ECFS_/gold_v3/ALIAS_CONFLICTS.json` (16 Role, 8 Organization, 7 Document, …).
5. **Review's top-5 fixes** (`docs/V3_PIPELINE_REVIEW.md`), starting with the `ecfs_filer_match`
   docket-gate bug in `tools/verify_global_candidates_ecfs.py:175-180` (docket-gates only
   Persons; 45/54 verified orgs match only other dockets).
6. **Firecrawl duplicate-cluster run** on the 4,926 cross-docket near-duplicate filer clusters
   before the 2026-12-20 credit reset.

## 5. Verified graph & system baseline (2026-12-12)

| Check | Value |
|---|---|
| Total Neo4j nodes / rels | **650,983** / **1,256,214** |
| `:FCCDocGraphV3` (v3 content) | **8,819** nodes / 26 documents |
| `:FCCDocGraph` (v1 content) | **1,534** nodes / 5 documents (dead end, 0 bridges) |
| `:Filer` | 198,677 (856 `law_firm`) |
| Duplicate unique keys (all 9 `FDG3*` labels) | **0** |
| Parallel edges in `:FCCDocGraphV3` | **0** |
| Neo4j constraints | **34** intact |
| Reloaded filing `1042817716000` | 1 doc · 104 mentions · 104 distinct IDs · 104 `HAS_MENTION` edges |
| Entity registry (`gold_v3/entity_registry.sqlite`) | 1,084 canonicals · **3,079** alias rows (backup: `gold_v3/backups/entity_registry.20261212-072631.sqlite`) |
| Law-firm evidence (`/mnt/data/_ECFS_/identity/lawfirms/`) | 968/969 searched · **797** firms w/ pages across **643** `.md` files · 0 broken refs · 17 MB |
| Firecrawl credits | **94,072 / 100,000** remaining · resets **2026-12-20** |
| Test suite (`venv/bin/python -m pytest -q`) | **155 passed, 0 failed** (last full run after `5c98f3a`) |

## 6. Working rules & gotchas for the next session

- **Let OpenCode do repo coding from within `/home/eric/_ECFS_`** (owner directive, 2026-12-12).
  Write a brief inside `docs/` so OpenCode stays inside the repo tree (no `external_directory`
  permission stalls), launch with `opencode --model openrouter/deepseek/deepseek-v4.1-flash-1017 --auto`,
  and verify its work independently against tests and Neo4j before committing.
- **Keep all code resident in `/home/eric/_ECFS_`** — never leave driver scripts in scratch.
- **Pre-commit hook:** any commit touching code must also update `docs/` or `NOTES.md` in the
  same commit. Honor it; do not `--no-verify`.
- **Neo4j password** lives in `pass` (`ecfs/neo4j_password`), never in `.env`.
- **`tests/test_loaders.py::test_loader_rerun_is_noop`** can fail with data drift if the daily
  ETL has queued new filings since the last load (running it loads them into Neo4j).
- **Resumable OpenCode sessions** (in `~/.local/share/opencode/opencode.db`):
  - `ses_d9deccec0ffet3v2vlazEFCcgZ` — Read-only v3 pipeline review (60 tool calls)
  - `ses_d951df492ffeRJHyB23Gm3Zxjf` — Move 3 implementation (20 tool calls)
- **Read-only reproduction probes:**
  ```bash
  cd /home/eric/_ECFS_
  venv/bin/python -B docs/identity-evidence/in_docket_variants.py
  venv/bin/python -B docs/identity-evidence/normalizer_compare.py
  venv/bin/python -B docs/identity-evidence/cross_docket_variance.py
  ```
