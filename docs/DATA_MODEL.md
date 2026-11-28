# Data Model — ECFS Knowledge Graph v1

Status: living document; changes to this file must bump `norm_version` /
spec versions in `lib/config.py` and append a decision to `../NOTES.md`.
Node/edge counts below are a snapshot (2026-11-28 ~11:12 PST, mid-grind; refresh via the audit queries in ARCHITECTURE.md).

## Namespaces and keys

| Node | Key property | Keying rule | Decision |
|---|---|---|---|
| `Proceeding` | `bureau_id` | ECFS docket number exactly as ECFS keys it (e.g. `17-108`, `MB 22-459` → `22-459`) | D9 |
| `Filing` | `submission_id` | ECFS `id_submission` as **string** (leading zeros preserved; all 365k raw rows verified string) | D6 |
| `Filer` | `norm_key` | `normalize_name()` output (exact-match auto-merge only; fuzzy pairs go to REVIEW, never auto) | D24 |
| `Campaign` | `campaign_key` | `docket + '|' + text_hash` | plan task 6 |
| `Document` | `document_key` | namespaced: `fr:` + FR doc number, `edocs:` + EDOCS id, `fcc:` + FCC doc number (e.g. `fcc:DA-15-1183`) | D27 |
| `Rulemaking` | `key` | `rin:` + RIN when the FR doc has one, else per-doc `fronly:` + FR doc number. **No title parsing ever.** No-RIN clustering is v2 (siblings surfaced query-side) | D15 |
| `RuleSection` | `ecfr_id` | `47 CFR <section>` (e.g. `47 CFR 73.3572`) | D13 |
| `Statute` | `usc_cite` | `47 USC <section>` (sub-cites kept in `usc_subcite`) | plan task 8 |
| `Bureau` | `code` | **declared, not yet populated** (see Known wrong) | plan task 2 |

## Node catalog (snapshot 2026-11-28)

| Label | Count | Carries |
|---|---|---|
| Proceeding | 20,480 | title, kind (R/D), created/closed/NPRM/R&O dates, sunshine window, exparte flag, face_card_id |
| Filing | 303,581 | kind `standard`/`express`, type (ECFS short), date_received/submission/disseminated (UTC, D26), is_staff_upload, id_edocs, doc_number, text_hash, description, norm_version |
| Filer | 134,740 | canonical_name, kind (`law_firm` or null), norm_version. **Known wrong: includes 2,726 staff/bureau pseudo-filers** |
| Document | 21,640 | doc_source (`fr`/`ecfs`), fr_document_number, doc_type (FR vocabulary), date, citation, title, url, action, cfr_parts, rin, doc_number |
| Rulemaking | 7,807 | rin, name |
| RuleSection | 183 | section, part, title, current_text_date, text (**truncated at 5,000 chars — known wrong**), amendment_count |
| Statute | 12 | usc_subcite |
| Campaign | 0 | count, first/last date, sample_ids (appears as the express grind reaches 2014-2015 deadline waves) |
| Bureau | 0 | — |

## Edge catalog

| Edge | From → To | Semantics | Provenance / confidence |
|---|---|---|---|
| `FILED_IN` | Filing → Proceeding | the filing's ECFS `proceedings[]` array, verbatim (matches ECFS's own index semantics; filings can list up to ~46 dockets) | source field |
| `FILED_BY` | Filing → Filer | filer entity, normalized | edge keeps `filer_name_raw` (raw ECFS string); alias application preserves it |
| `REPRESENTED_BY` | Filing → Filer(`law_firm`) | law firm of record | edge keeps `filer_name_raw` |
| `SUBMITTED_IN` | Campaign → Proceeding | ≥-threshold identical-text express group | derived (recomputable) |
| `COMPRISES` | Rulemaking → Proceeding | FR doc's parsed dockets (`<bureau> Docket No. NN-NNN`); `FCC NN-NN`/`FR ID` strings skipped | edge `source='fr'` (D15) |
| `ESTABLISHED_BY` | Rulemaking → Document | the FR doc that carries the RIN / defines the fronly node | source field |
| `IN_PROCEEDING` | Document → Proceeding | document belongs to docket: FR-parsed dockets, ECFS staff uploads, curated workspace-doc headers (D27) | mixed — see doc_source |
| `CITES` | Document → RuleSection/Statute | rule/statute signals extracted by the /mnt/data chunkers (`chunks_meta.jsonl`) | **extracted, not assigned** — text-mined with the corpus's own regexes (D27) |
| `AMENDED_BY` | RuleSection → Document(fr) | eCFR section amendment history joined to FR by (part, publication_date) via `toString()` normalization (D18); eCFR baseline date 2016-12-15 excluded | **heuristic join**: 109 ambiguous date+part cases skipped silently-by-count, unlabeled — needs confidence flag |
| `REVIEW_PAIR` | Filer → Filer | fuzzy candidates awaiting human decision | score = name-ratio×0.4 + shared-lawfirm×20 + shared-docket×5 (D24); never auto-merged |

Edges designed but not yet built: `ADMINISTERED_BY` (Bureau), `RELATED_TO`
(docket co-appearance beyond FR parsing), `ADDRESSES` (Filing → RuleSection,
deferred to v2 — D19: no `rule_parts[]` in today's API).

## Normalization specs (pinned)

**`normalize_name` (ER layer 1)** — uppercase → `&`→` AND` → strip
non-alphanumeric → abbreviation map (ASSN→ASSOCIATION, NATL→NATIONAL, …) →
drop trailing entity suffixes (LLP, LLC, INC, LTD, PC, CO, CORP, …) →
collapse whitespace. Single mapping module (`lib/normalize.py`); raw ECFS
names always preserved on edges.

**`text_hash` (campaigns)** — NFKC → drop control chars → fold punctuation
variants (curly→straight quotes, en/em dash→hyphen, nbsp→space) → lowercase
→ collapse whitespace → SHA-256. **Punctuation is NOT stripped** by design:
distinct filings differing only in punctuation hash differently. Known
consequence: name-substituted robocall variants hash apart (campaign
undercount risk; 02-278 spot-check will quantify). Spec version-pinned.

**Timestamps** — all stored as UTC Z-form with milliseconds; ECFS records mix
`Z` and `-04:00/-05:00` offsets and the query API compares in UTC (D26).
`to_utc()` in `fetch/fetch_filings_docket.py` is the canonical converter.

**Date-field semantics** — `date_submission` = filer submission time (walk
key, D26); `date_received` = ECFS receipt (used by older walk + campaign
first/last); `date_disseminated` = ECFS publication (drain fallback,
staff-doc date). The plan's "watermark = date_received" is superseded by
D26; document which field a watermark uses in `.state.json` (`walk` key).

## Provenance rules

1. Every Document carries `doc_source`; FR vs ECFS staff-upload vs curated
   workspace docs are distinguishable without guessing.
2. Every edge created from a *derived* join carries a source tag (`COMPRISES`
   → `source:'fr'`; `AMENDED_BY` → `source:'ecfr'`); edges created from raw
   API fields carry the raw value (e.g. `filer_name_raw`).
3. Derived nodes (Campaign) are delete-and-recompute, never patched.
4. Text-mined CITES edges never double as docket assignments (D27).
5. Loads record their raw-run path where it matters (`Proceeding.loaded_from`).

## Known wrong / open ontology calls (owner: Eric)

| # | Issue | Evidence | Proposed resolution |
|---|---|---|---|
| W1 | Bureau nodes absent; `ADMINISTERED_BY` unbuilt | audit: 0 nodes/edges | populate from ECFS bureau fields + EDOCS bureau codes at next load |
| W2 | 2,726 staff/bureau pseudo-Filers | audit: "Consumer & Governmental Affairs Bureau" 175 filings | stop FILED_BY for `is_staff_upload=1`; link staff filings to Bureau nodes (needs W1 ruling) |
| W3 | RuleSection.text truncated at 5,000 in raw cache | 73.622 much longer | refetch with full text; store path+hash in graph |
| W4 | `fronly:` Rulemakings are per-doc (QRR 2023/2025 split) | dossier siblings | no-RIN clustering derivation (docket-set + doc-number lineage), reversible, owner-approved |
| W5 | AMENDED_BY unlabeled heuristic | 438 edges / 109 ambiguous skips | add `confidence` + `ambiguous_alternatives` fields; enumerate skips loudly |
| W6 | FR `doc_type` vocabulary ≠ FCC R&O/PN/NOI | "Proposed Rule", "Rule" | mapping table or dual property — owner call |
| W7 | CITES coverage limited to workspaces with chunks_meta | 227 edges from 4 of 6 signal-bearing workspaces | fine for v1; grows with corpus |
| W8 | Campaign exact-hash grouping may undercount | robocall name-substitution | per-docket thresholds + optional fuzzy campaign pass (v2, owner call) |
