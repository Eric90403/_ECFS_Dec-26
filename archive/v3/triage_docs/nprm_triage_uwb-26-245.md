# UWB NPRM Consistency Test — ET Docket 26-245

**Status:** consistency test / design memo  
**Date:** 2026-12-09  
**Document:** FCC 26-66, *Unleashing the Power of Unlicensed Ultra-Wideband
Devices*, ET Docket No. 26-245 (with RM-11844, RM-12014)  
**Federal Register:** 2026-22337, 91 FR 68912 (2026-11-02), 14 pages / 14,583 words  
**Companion:** `noi_triage_25-110.md`  
**Artifacts:** `~/Desktop/ecfs-uwb-request-triage.html`,
`/mnt/data/_ECFS_/sandbox/triage-uwb-26-245/`,
`/mnt/data/_ECFS_/enrichment/uwb-26-245/`

---

## 0. TL;DR

The NOI contract **holds** on an NPRM, with three extensions:

1. **Section ranges.** NPRM issues are sections (e.g., Scope of Use ¶31–45), not
   single paragraphs. Add `COVERS_PARAGRAPH {start,end}` (or
   `para_start`/`para_end`).
2. **Proposed-rule/action modalities.** 20 asks are `propose_rule` /
   `propose_action`; `RequestForComment` remains the unit, with modality + target.
3. **Canonical category registry.** The UWB run exposed `technical` vs
   `technology` drift and `scope` used as an issue category. Categories must be
   one controlled vocabulary shared by NOI/NPRM.

The NPRM is **much more concentrated** than the NOI: 221 requests / 17 issues,
average 13.0 per issue, and the top four issues hold **60%** of all asks. I03
(Scope of Use) alone carries **62 requests (28%)**. The SubIssue/QuestionGroup
layer is more necessary here than on the NOI.

Two data-quality findings: the paragraph parser initially capped at ¶80 and
folded the IRFA into ¶80; fixing the bound recovered 21 IRFA/small-entity asks.
An ask-cue recall sweep is now part of the pipeline.

---

## 1. Source and method

- The NPRM has no numbered paragraphs. The Federal Register text uses
  **indented body paragraphs**; we parsed 95 substantive paragraphs (1–103) and
  excluded the Part 15 amendment text (¶104–115), which is proposed rule
  language rather than asks.
- **Heading-derived issue spine:** 17 issues with paragraph ranges:

| ID | Issue | Range | Category |
|---|---|---|---|
| UWB:I01 | UWB Transmitter Definition | ¶22–24 | technology |
| UWB:I02 | Measurement Procedures | ¶25–30 | technology |
| UWB:I03 | Scope of Use | ¶31–45 | technology |
| UWB:I04 | Advance Written Coordination Requirement | ¶46–47 | procedural |
| UWB:I05 | Ground Penetrating Radars | ¶48–54 | technology |
| UWB:I06 | New UWB Device Category | ¶55–63 | technology |
| UWB:I07 | AI-Enabled UWB Sensing | ¶64–65 | technology |
| UWB:I08 | Comprehensive Review and Modernization | ¶66 | other |
| UWB:I09 | Eligibility | ¶67–68 | legal |
| UWB:I10 | Marketing and Labeling Requirement | ¶69–73 | legal |
| UWB:I11 | Emission Limits | ¶74–77 | technology |
| UWB:I12 | Manual/Remote-Controlled Switches (Ten Second Rule) | ¶78–79 | technology |
| UWB:I13 | Removing Redundant Rules | ¶80–86 | legal |
| UWB:I14 | Regulatory Impact / Benefits and Costs | ¶87–94 | economic |
| UWB:I15 | Legal Basis | ¶95 | legal |
| UWB:I16 | Small Entities / Regulatory Flexibility | ¶96–103 | economic |
| UWB:I17 | Procedural and Filing Matters | ¶1–13 | procedural |

- Same extraction prompt as the NOI, plus explicit `propose_rule` /
  `propose_action` modalities.
- Same paragraph-anchored mapping, extended to section ranges.
- **Ask-cue sweep:** deterministic regex over "seek/seeks/invite/ask … comment/
  information" and "?" over paragraphs with no extracted request. No uncovered
  cues remained after the parser fix.

---

## 2. Results

| Metric | Value |
|---|---:|
| Requests | **221** |
| Issues | 17 |
| Issues with requests | **16 / 17** |
| Multi-issue | **1 (0.5%)** |
| Orphans | 0 |
| Paragraph/section-anchored | **216 / 221 (97.7%)** |
| Avg requests / issue | **13.0** |
| Quote-valid | 221/221 |

### 2.1 Distribution

| Issue | Requests | Share |
|---|---:|---:|
| UWB:I03 Scope of Use | **62** | 28.1% |
| UWB:I06 New UWB Device Category | **37** | 16.7% |
| UWB:I07 AI-Enabled UWB Sensing | 18 | 8.1% |
| UWB:I09 Eligibility | 15 | 6.8% |
| UWB:I01 UWB Transmitter Definition | 12 | 5.4% |
| UWB:I14 Regulatory Impact | 12 | 5.4% |
| UWB:I16 Small Entities | 9 | 4.1% |
| UWB:I02 Measurement Procedures | 8 | 3.6% |
| UWB:I13 Removing Redundant Rules | 8 | 3.6% |
| UWB:I11 Emission Limits | 7 | 3.2% |
| UWB:I17 Procedural/Filing | 7 | 3.2% |
| UWB:I05 Ground Penetrating Radars | 6 | 2.7% |
| UWB:I10 Marketing/Labeling | 6 | 2.7% |
| UWB:I12 Ten Second Rule | 6 | 2.7% |
| UWB:I04 Advance Coordination | 5 | 2.3% |
| UWB:I08 Comprehensive Review | 4 | 1.8% |
| UWB:I15 Legal Basis | **0** | 0% |

Top four = **132 / 221 = 60%**. The NOI's top four were 45 / 193 = 23%.

### 2.2 Modalities

| Modality | Count |
|---|---:|
| seek_comment | 130 |
| ask | 37 |
| invite_comment | 17 |
| **propose_rule** | **16** |
| request_data | 14 |
| **propose_action** | **4** |
| seek_information | 2 |
| other | 1 |

The NPRM produces 20 proposed-rule/action asks that the NOI did not. They fit
`RequestForComment` with modality, but the proposed target (rule section,
device class) should be captured.

### 2.3 Question types

technical 125, legal 25, scope 19, economic 15, procedural 12, implementation 11,
definition 4, other 4, safety 3, public_safety 1, security 1,
regulatory_structure 1.

### 2.4 Coverage findings

- **IRFA/small-entity asks exist and are now captured:** I14 = 12, I16 = 9.
  Before the parser fix, ¶81–103 were folded into ¶80 and those asks were
  misattributed to I13 (Removing Redundant Rules).
- **Legal Basis (I15) genuinely has 0 asks.** It is a legal-authority statement,
  not a question-bearing section. The model needs a way to mark informational
  issues rather than treating 0 as a failure.
- **The IRFA asks were explicit** ("The Commission seeks comment on multiple
  approaches…", "invites comment on alternative technical or operational
  frameworks…") in ¶102–103. The parser bound, not the LLM, was the failure.
  Recall checks against ask cues are mandatory.

---

## 3. Consistency verdict

### 3.1 What holds

- `RequestForComment` as the unit of triage.
- `Paragraph` as the provenance bridge.
- `Issue` as the stable cross-document anchor.
- `ASKS_ABOUT` with confidence/review status.
- Multi-issue is rare; a hierarchy with optional cross-links is right.
- The paragraph/section anchor is a strong prior; embedding similarity is for
  tie-breaking and unanchored text.

### 3.2 What must extend

1. **Section ranges.** Issues are sections. Add
   `(Issue)-[:COVERS_PARAGRAPH {start,end}]->(Paragraph)` or
   `para_start`/`para_end` on the issue mapping. The NOI uses single-paragraph
   issues; the model must support both.
2. **Proposed-rule/action modalities.** Keep `RequestForComment`; add
   `modality = propose_rule | propose_action` and a `target` property (rule
   section, device class, issue). Promote to `ProposedRule`/`TentativeConclusion`
   nodes only if queries need them.
3. **Canonical category registry.** Use one vocabulary:
   `technology | spectrum | interference | resilience | national_security |
   legal | economic | public_safety | procedural | other`.
   `scope` is a question type, not an issue category; `technical` should
   normalize to `technology`.
4. **Informational issues.** Add `Issue.kind = substantive | informational |
   procedural` or `has_asks=false` so Legal Basis is not treated as a coverage
   gap.
5. **SubIssue / QuestionGroup.** Even more necessary than on the NOI. Scope of
   Use carries 62 asks (toys, aircraft, ships, satellites, drones, noise floor,
   standards, etc.); New UWB Device Category carries 37; the ten-second rule,
   eligibility, marketing, and emission limits are natural sub-issues.
6. **Broader issue granularity.** NPRM issues are sections, not questions. The
   issue layer should be allowed to be coarser than the NOI's 38-question spine,
   with the request layer carrying the granularity.

### 3.3 What differs (and why it matters)

| | NOI 25-110 | UWB NPRM 26-245 |
|---|---|---|
| Requests | 193 | 221 |
| Issues | 38 | 17 |
| Avg / issue | 5.08 | 13.0 |
| Top-4 share | 23% | 60% |
| Multi-issue | 2.1% | 0.5% |
| Technical share | 36% | 57% |
| Proposed-rule asks | 0 | 20 |
| Issue anchor | paragraph | section range |

The same contract represents both; the difference is **granularity and roles**,
not the core model. The ontology should not assume the NOI's fine-grained
question spine is the universal shape.

---

## 4. Data-quality findings

1. **Parser bounds must be document-scoped.** `parse_paragraphs` capped at 80
   (a NOI heuristic); UWB ¶81–103 were appended to ¶80, so the IRFA asks landed
   in the wrong issue. Fixed to 500. Lesson: never hard-code a document's
   paragraph count into the parser.
2. **Ask-cue recall sweep.** A deterministic regex over ask cues and "?" is
   cheap and catches missed paragraphs. The sweep is now part of the pipeline;
   it should be a release gate for any document.
3. **Over-splitting.** Scope of Use produced 62 asks; some are fragments. Dedupe,
   merge, and sub-issue grouping are the next quality work.
4. **Section headings are an issue spine, but not all headings are asks.**
   Legal Basis is informational; the IRFA headings are economic/procedural
   sections with real asks. The spine needs issue kinds.

---

## 5. Artifacts

| Artifact | Path |
|---|---|
| UWB dashboard | `~/Desktop/ecfs-uwb-request-triage.html` |
| Triage JSON | `/mnt/data/_ECFS_/sandbox/triage-uwb-26-245/triage.json` |
| Request extracts | `/mnt/data/_ECFS_/sandbox/triage-uwb-26-245/requests/` |
| Sweep extracts | `/mnt/data/_ECFS_/sandbox/triage-uwb-26-245/sweep/` |
| Derived issue spine | `/mnt/data/_ECFS_/enrichment/uwb-26-245/uwb_issues.json` |
| Numbered body text | `/mnt/data/_ECFS_/enrichment/uwb-26-245/nprm_body_numbered.txt` |
| Clean NPRM text | `/mnt/data/_ECFS_/enrichment/uwb-26-245/nprm_clean.txt` |
| Screenshots | `~/Desktop/ecfs-uwb-{map,issues,learn}.png` |

---

## 6. Next

1. **Second domain test:** an auction or Media Bureau NPRM (user preference).
   This will test whether section ranges, proposal modalities, and the category
   registry survive a different organizational style.
2. **Freeze the ontology contract** with the extensions above.
3. **Add SubIssue/QuestionGroup** (UWB Scope of Use is the stress case).
4. **Map the Wi-Fi Alliance comment** to the NOI request inventory.
5. **Corpus-scale request inventories** for every NOI/NPRM; responses measured
   against requests, not just issues.