# Review Bundle v3 — Process and Schema

**Status:** implementation + product note  
**Date:** 2026-12-09  
**Scope:** all 25 filings in `gold/25-110-paragraph` + the NOI 25-110 document  
**Bundles:** `/mnt/data/_ECFS_/gold_v3/`  
**Index:** `REVIEW_BUNDLES_V3_INDEX.md`  
**Builder:** `tools/build_review_bundles_v3.py`

---

## 0. What this is

The legacy `.gold.json` was a **comment-centric worksheet**:
`gold_positions` + `arguments` + `source_chunks`. The ontology we now load is
**two-sided**:

- the **Commission asks** (document → paragraph → request → issue → sub-issue →
  proposed rule), and
- the **filing response** (filing → position/stance → claim/evidence → response
  to a request).

v3 is the review artifact for that ontology. It does not replace the legacy gold;
it sits beside it and becomes the review surface, then the loader input.

The first full run produced:

| Artifact | Count |
|---|---:|
| Filing bundles | **25 / 25** |
| Document bundles | 1 (NOI 25-110) |
| Positions | **383** |
| Arguments | **1,349** |
| Evidence spans | **840** |
| Asks (recommendation spans) | **198** |
| Response links | **776** |
| NOI requests / issues / sub-issues | **193 / 38 / 14** |
| Validation warnings | **0** |

All 25 filings remain `prefill_unreviewed`; v3 is a **review artifact**, not
asserted gold.

---

## 1. Why the process changed

The old worksheet asked the reviewer to check a filing's positions against a
fixed issue spine. The new ontology asks two different questions:

1. **Document side:** did the Commission ask this, at this paragraph, under this
   issue/sub-issue, with this modality/type?
2. **Filing side:** did this party take this stance, assert this claim, cite this
   evidence, and respond to this specific request?

A single `gold_positions` file cannot review both. v3 is therefore a two-profile
bundle, linked by `doc_id`, `request_id`, and `issue_id`.

---

## 2. Two profiles

### Document profile

One bundle per Commission document.

| Section | Contents |
|---|---|
| `document` | doc_id, title, type, docket, date, bureau, source, review status |
| `paragraphs` | `{paragraph_id, para, text}` |
| `issues` | `{issue_id, name, category, kind, has_asks, para_start, para_end, description, quote, request_count}` |
| `subissues` | `{subissue_id, issue_id, name, request_ids, source, review_status}` |
| `requests` | `{request_id, text, quote, para, paragraph_id, modality, question_type, topics, primary_issue, secondary_issues, confidence, anchor, quote_valid, review_status}` |
| `proposed_rules` | rule_id, target, change_type, text (NPRMs only) |
| `review` | status, notes, reviewer, reviewed_at |

The NOI document bundle is at
`/mnt/data/_ECFS_/gold_v3/document/noi-25-110.document.json`.

### Filing profile

One bundle per filing (comment, reply, letter, notice, ex parte).

| Section | Contents |
|---|---|
| `document` | submission_id, doc_id, graph_doc_id, title, type, docket, date, filer, author, attachment, signatories, bureau, source, review status, `needs_enrichment` |
| `source_chunks` | `{chunk_id, page, text, part, word_count}` |
| `positions` | `{position_id, issue_id, stance, stance_conflict, recommendation, arguments, responses, review_status}` |
| `arguments` | `{argument_id, arg_type, claim_span, evidence_spans, window_index}` |
| `asks` | `{ask_id, position_id, issue_id, quote, page, chunk_id, responses}` |
| `responses` | `{request_id, position_id?, claim_id?, confidence, basis, reason?, review_status}` |
| `enrichment` | optional freewheel claims/entities (Wi-Fi exemplar) |
| `review` | status, legacy status/instructions, memo, memo_available, stance_nuance, notes |
| `provenance` | source gold, source extraction, schema version, extractor version |

`claim_span` preserves `quote`, `page`, `chunk_id`, and, where present,
`chunk_ids`/`page_end`. `evidence_spans` is a list; the 99 arguments with more
than one evidence span keep all of them.

---

## 3. Review workflow

1. **Review the document bundle first.** Confirm the requests, paragraphs,
   issues, section ranges, and sub-issues. The document questions are the
   reference for every filing.
2. **Review each filing bundle.** For each position:
   - confirm `issue_id`, `stance`, `stance_conflict`;
   - confirm the `claim_span` and each `evidence_span`;
   - confirm the `recommendation`/ask;
   - confirm or edit the `responses` (request links).
3. **Use `basis` and `confidence` honestly.** Position→request links are
   `basis: "embedding"` at `0.30+`; Wi-Fi enrichment claims are
   `basis: "llm_adjudicated"` with a reason. Both are `prefill`.
4. **Review memo/assessment separately.** `review.memo` is human-authored product
   content, not a machine claim. If it is used in the graph, label it
   `source: "client_memo"` and `review_status: "reviewed"`.

Do not promote a filing to asserted gold until its positions, spans, and
responses have been reviewed.

---

## 4. Provenance and validation

- The legacy `.gold.json` is untouched. v3 is derived and includes
  `provenance.source_gold`.
- The legacy review instructions are preserved under
  `review.legacy_instructions`.
- Every fragment is still traceable to `chunk_id`/`page`; the bundles also carry
  the full `source_chunks`.
- `manifest.json` validates 25 filings, 383 positions, 1,349 arguments, 840
  evidence spans, 198 asks, 776 responses, 0 unknown issue IDs, and 0 warnings.
- `1225049815559` is a valid empty filing: 0 positions, 21 source chunks.

---

## 5. The Wi-Fi exemplar

`1042817716000` is the reference bundle:

- 15 positions / 80 arguments / 71 evidence spans (validated gold worksheet)
- 8 asks from the gold recommendations
- 113 response links (position-level embedding + 84 LLM-adjudicated claim links)
- 34 enrichment claims/assumptions/recommendations from the freewheel probe
- source chunks split by `part`: 3 letter body, 54 Plum Report (chunk-range
  heuristic; the memo notes the letter and report are not separately paginated)
- a human-authored `review.memo` (see §6)

The other bundles use the same schema. Wi-Fi and NTIA are now enriched; the
remaining 23 still have `document.author`/`attachment`/`signatories` empty and
`needs_enrichment: true`; the fields exist so the review can fill them.

---

## 6. Product-market fit: the client memo as the reference product

`Wi-Fi-Alliance-25-110-Memo.pdf` is a six-page client memo: *what was filed,
who filed it, what it argues, what it asks for, where it lands in the NOI, what
it does not say, and what you should do next.* It is the product the v3 bundle
should be able to generate.

| Memo section | v3 bundle source |
|---|---|
| Filing at a glance | `document` (title, type, filer, author, date, docket, bureau, attachment, length) |
| Who filed / on whose behalf | `document.filer`, `document.author`, `document.signatories`, `document.attachment` |
| What the filing is about | `document` + `enrichment.claims` / topics (NextNav, 902–928 MHz, coexistence study) |
| The argument | `positions`, `arguments`, `enrichment.claims` (11 assumptions, 3 harms, procedural criticism) |
| What the filing asks | `asks` (gold) + `review.memo.asks` (curated 5) |
| Where it lands in the NOI | `positions.issue_id`, `responses`, `issue`/`request` links |
| What the filing does not say | `review.memo.what_it_does_not_say`, `review.stance_nuance` |
| Assessment / next steps | `review.memo.assessment`, `review.memo.recommended_next_steps` |

The memo makes three product requirements explicit:

1. **Coalition matters.** "Filer" is not enough. The bundle carries
   `document.signatories` (person, role, organization) so the memo can say
   "coalition opposition brief," not "a comment from Wi-Fi Alliance."
2. **Stance is not one field.** The filing opposes the *study's sufficiency* but
   does not take a position on outright grant/denial of the NextNav petition.
   `review.stance_nuance` records that distinction. A flat `stance: oppose`
   would be wrong for a client.
3. **"What it does not say" is a feature.** `review.memo.what_it_does_not_say`
   and `review.stance_nuance` are first-class, because the absence of a
   substitute rule text or an outright position is legally material.

The v3 bundle is therefore not just a graph feeder. It is the **filing profile**
from which a client memo, a docket monitor, or an agent answer can be generated.
The Wi-Fi bundle is the worked example; the 24 others need author/signatory
enrichment and a memo draft, but the schema is the same.


## 6a. Enrichment loop and NTIA double-click (2026-12-09)

All 25 filings were run through the freewheel enrichment loop (thinking-on,
8 concurrent workers). The freewheel is **not** a replacement for the gold
worksheet; it is the discovery/enrichment layer alongside the validated layer:

- 2,007 raw entities / 2,039 raw relations across the 25 filings
- 373 enrichment claims
- 893 claim→gold-position links (`relation` = supports/challenges/related)
- 68 direction-normalized `CHALLENGES` rows
- 744 claim→NOI-request responses (embedding prefill, plus LLM-adjudicated on NTIA)
- Review queue: `RESPONSE_LINK_REVIEW.md` + `gold_v3/review/<sid>.md`

**NTIA double-click** (`1030622877502`, profile at
`ntia_1030622877502_profile.md`):

- NTIA is the **transmitter**; the technical analysis is authored by the
  **U.S. Department of Transportation**. The bundle now records DOT as `author`
  and the DOT analysis as `attachment`.
- The letter is signed by **Gabrielle Roth**, NTIA Assistant Secretary, and
  addressed to Chairman Brendan Carr.
- Two gold “asks” (P02/P09) are the **letter header**, not recommendations.
  The actionable asks are the enrichment recommendations E79–E82 (KDB guidance
  comment, airplane/satellite-mode device behavior, on-screen warning, and
  further NTIA/industry information gathering).
- The technical claims are DOT-attributed: GNSS noise floor, 1 dB C/NO,
  isotropic antenna/link budget, 2 m device height, D2D interference, 30 dB OOBE
  relaxation, aircraft enforcement, filtering, E-LABEL, and MSS/GPS coexistence.
- Claim→request links were LLM-adjudicated; e.g. E70→R043/R044/R143,
  E79→R143/R145/R044, E72→R020/R060/R143.

This is the second product example after the Wi-Fi memo: the schema holds, and
the review surfaces the author/attachment distinction and the gold ask defect.

---

## 7. Migration from `.gold.json`

| Legacy | v3 |
|---|---|
| `gold_positions[].issue_id/stance/recommendation` | `positions[]` + `asks[]` |
| `gold_positions[].arguments[]` | `positions[].arguments[]` |
| `claim_span` / `evidence_spans` | preserved 1:1, including multi-span |
| `source_chunks` | `source_chunks[]` with `part` and word count |
| `review_status` | `document.review_status` + `review.status` |
| `instructions` | `review.legacy_instructions` |
| — | `responses[]` (new), `subissues[]` (document), `enrichment` (Wi-Fi), `review.memo` (Wi-Fi) |

The 25 legacy files are preserved. v3 is additive and reviewable.

---

## 8. File layout

```
/mnt/data/_ECFS_/gold_v3/
  manifest.json
  document/noi-25-110.document.json
  document/noi-25-110.subissue_groups.json
  filings/<submission_id>.filing.json   (25)
  enrichment/<sid>/{freewheel,normalized}.json, meta.json
  review/<sid>.md                       (response-link review)
fcc_doc_graph_triage/
  REVIEW_BUNDLE_V3.md                    (this file)
  REVIEW_BUNDLES_V3_INDEX.md             (25-row index)
  RESPONSE_LINK_REVIEW.md                (review queue summary)
  ntia_1030622877502_profile.md          (second product example)
```

---

## 9. Next steps

1. **Review the document bundle.** The 193 requests and 38 issues are LLM/curated
   prefill; the 14 sub-issues are LLM-grouped. Confirm them before they anchor
   the filings.
2. **Review the 25 filing bundles.** Start with the Wi-Fi exemplar; then the
   high-volume filings (GPS Innovation Alliance, NextNav reply, CARMEN+), then
   the empty/one-position filings.
3. **Enrich the 24.** Author, attachment, signatories, and stance nuance are
   missing for all but Wi-Fi. The fields are present and flagged
   `needs_enrichment`.
4. **Loader v2.** Load the reviewed v3 bundles as the validated layer **and**
   the freewheel enrichment as the discovery layer: positions/stances,
   multi-span evidence, source chunks, responses, signatories, proposed rules,
   enrichment claims/links/challenges, and the main-graph bridge
   (`SAME_FILING`/`SAME_PROCEEDING`).
5. **Re-run the graph-only audit.** The Wi-Fi reconstruction should then state
   the stance, traverse to the chunk text, name the signatories, and link to the
   main ECFS `Filing`/`Proceeding` — the 12 shortfalls should mostly close.