# Auction 115 NPRM Consistency Test — AU Docket 26-191

**Status:** consistency test / design memo  
**Date:** 2026-12-09  
**Document:** *Auction of Flexible-Use Licenses in the Upper C-Band for
Next-Generation Wireless Services Scheduled for April 27, 2027; Comment Sought
on Competitive Bidding Procedures for Auction 115*, AU Docket No. 26-191
(DA 26-769)  
**Federal Register:** 2026-15725, 91 FR 48809 (2026-08-03), 15 pages / 15,666 words  
**Companions:** `noi_triage_25-110.md`, `nprm_triage_uwb-26-245.md`  
**Artifacts:** `~/Desktop/ecfs-au-request-triage.html`,
`/mnt/data/_ECFS_/sandbox/triage-au-26-191/`,
`/mnt/data/_ECFS_/enrichment/au-26-191/`

---

## 0. TL;DR

The audit contract holds again, but Auction 115 is **proposal-heavy** and
exposes two new issues:

1. **Proposed-rule dominance.** 69 `propose_rule` + 24 `propose_action` = **66%**
   of the 141 asks. `RequestForComment` + `modality` + `target` works; this is
   not a question-and-comment document in the NOI sense.
2. **IRFA restatement double-counting.** The IRFA "Need for and Objectives"
   section (¶97–99) restates the proposals from ¶10–88. It carries **21** entries,
   many of which are not new asks. The graph needs `RESTATES`/`SUMMARIZES` or
   dedupe by rule target.

The auction also confirms section ranges: **31 issues over ¶1–111**, with the
deepest structure yet (Clock Phase → Clock Design, Generic Blocks, Bidding
Rounds, Stopping Rule, Activity Rule, Acceptable Bids, Bid Processing;
Assignment Phase → Sequencing, Bids/Processing).

The question-type taxonomy is the weakest fit so far: **58 procedural / 42
economic / 27 technical**. Auction-design asks are being split between
"procedural" and "economic"; a domain type (`auction_design`, `bidding_procedure`,
`payment`, `eligibility`, `information`) or the free `topics` field is needed.

---

## 1. Source and method

- Federal Register text, 15,666 words, 15 pages, numbered paragraphs **¶1–111**.
- Derived a heading spine: **31 issues with paragraph ranges**. Main sections:
  - I. Introduction (¶1–2)
  - II. Licenses / Description / Transition (¶3–8)
  - III. Part 1 rules: Certification, Bidding Credit Caps, Upfront Payments,
    Delay/Suspension, Deficiency Payments (¶9–26)
  - IV. Information Procedures / Prohibited Communications (¶27–34)
  - V. Proposed Bidding Procedures:
    - Clock Auction Design ¶37–40
    - Generic License Blocks ¶41
    - Bidding Rounds ¶42–45
    - Stopping Rule ¶46
    - Activity Rule ¶47–53
    - Acceptable Bids ¶54–75
    - Bid Processing ¶76–87
    - Assignment Phase: Sequencing ¶89–91, Bids/Processing ¶92–94
  - VI. Tutorials (¶95)
  - VII. IRFA (¶96–111), split into Need/Objectives, Legal Basis, Small Entities,
    Economic Impact, Significant Alternatives, Federal Rules.
- Same extraction and paragraph/section-anchored mapping as the NOI/UWB, with
  `propose_rule` / `propose_action` modalities and the ask-cue sweep.
- Full spine: `/mnt/data/_ECFS_/enrichment/au-26-191/au_issues.json`.

---

## 2. Results

| Metric | Value |
|---|---:|
| Requests | **141** |
| Issues | 31 |
| Issues with requests | **25 / 31** |
| Multi-issue | **1 (0.7%)** |
| Orphans | 0 |
| Anchored | **139 / 141 (98.6%)** |
| Avg requests / issue | **4.55** |
| Quote-valid | 139 / 141 |

### 2.1 Distribution

| Issue | Requests | Range |
|---|---:|---|
| AU:I19 Acceptable Bids | **25** | ¶54–75 |
| AU:I26 Need for and Objectives (IRFA) | **21** | ¶97–99 |
| AU:I20 Bid Processing | 10 | ¶76–87 |
| AU:I30 Significant Alternatives | 10 | ¶107–110 |
| AU:I07 Bidding Credit Caps | 9 | ¶11–18 |
| AU:I11 Information Procedures | 8 | ¶27–31 |
| AU:I08 Upfront Payments/Eligibility | 7 | ¶19–22 |
| AU:I18 Activity Rule | 7 | ¶47–53 |
| AU:I22 Sequencing/Grouping of PEAs | 6 | ¶89–91 |
| AU:I23 Assignment Bids/Processing | 6 | ¶92–94 |
| AU:I01 Introduction | 4 | ¶1–2 |
| AU:I16 Bidding Rounds | 4 | ¶42–45 |
| AU:I29 Economic Impact/Compliance | 4 | ¶104–106 |
| AU:I04 Transition of Incumbent Ops | 3 | ¶8 |
| AU:I06 Certification of Notice | 3 | ¶10 |
| AU:I12 Prohibited Communications | 3 | ¶32–34 |
| 0 requests | 6 issues | Licenses, Implementation, Generic Blocks, Tutorials, Small Entities, Federal Rules |

### 2.2 Modalities

| Modality | Count | Share |
|---|---:|---:|
| **propose_rule** | **69** | 49% |
| seek_comment | 33 | 23% |
| **propose_action** | **24** | 17% |
| other | 5 | 4% |
| invite_comment | 4 | 3% |
| ask | 4 | 3% |
| request_data | 2 | 1% |

### 2.3 Question types

procedural 58, economic 42, technical 27, implementation 11, legal 2, scope 1.

### 2.4 Comparison

| | NOI 25-110 | UWB NPRM 26-245 | Auction 115 |
|---|---:|---:|---:|
| Requests | 193 | 221 | 141 |
| Issues | 38 | 17 | 31 |
| Avg / issue | 5.08 | 13.0 | 4.55 |
| Multi-issue | 2.1% | 0.5% | 0.7% |
| Proposal asks | 0 | 20 | **93 (66%)** |
| Top issue share | 7.8% | 28.1% | 17.7% |
| Top-4 share | 23% | 60% | 47% |

Auction 115 is the middle case on concentration and the extreme case on
proposal dominance.

---

## 3. Findings

### 3.1 Proposal-heavy is a different document type

69 `propose_rule` and 24 `propose_action` asks: the Commission is not asking
"what do you think?" as much as "we propose this procedure; comment on it."
The request inventory still works, but `modality` is doing heavy lifting.
Capture the **target** of each proposal (rule section, procedure, device class,
auction parameter) so an agent can answer "what exactly is proposed for the
activity rule?" rather than only "there is a proposal."

### 3.2 IRFA restatements double-count proposals

The IRFA "Need for and Objectives" section (¶97–99) restates the proposals from
¶10–88. The extractor found **21** entries there, many of them `propose_rule`
restatements of earlier sections (e.g. ¶99 summarizes the certification,
bidding credits, upfront payments, delay authority, default payment, information
procedures, clock format, stopping rule, activity rule, acceptable bids, bid
processing, and assignment phase). These are not new asks.

**Model fix:** add `(RequestForComment)-[:RESTATES]->(RequestForComment)` or
`(IRFASummary)-[:SUMMARIZES]->(Proposal)`, and dedupe by rule target, not by
quote. Without this, the IRFA inflates the proposal count and the issue hub
I26 is a false signal.

### 3.3 Section ranges hold; issue kinds are needed

31 issues, 139/141 anchored, one embedding-only edge case. Six issues have no
requests: Licenses To Be Offered, Implementation of Part 1 Rules, Generic
License Blocks, Tutorials, Small Entities, Federal Rules. Some are informational
or summary sections, not question-bearing. Mark `Issue.kind` or `has_asks=false`
so "0 requests" is not read as a coverage failure.

### 3.4 Question-type taxonomy is too coarse for auction design

58 "procedural" and 42 "economic" asks split the auction design unevenly. The
same ask can be "procedural" (an auction procedure) and "economic" (a market
design choice). The free `topics` field is doing the real work ("bidding credit
cap", "clock price increment", "activity rule", "upfront payment", "PEA
sequencing"). Add a domain-extensible question-type registry or rely on topics
for the auction lens. The NOI/UWB taxonomy does not transfer cleanly.

### 3.5 Quote hygiene

Two quotes were partial/paraphrased (R002 ¶2, R072 ¶67). Add quote snapping to
the paragraph or reject invalid quotes; the `quote_valid` flag is working.

### 3.6 Paragraph parser bounds

The parser originally capped at 2-digit paragraph numbers; Auction 115 has
¶100–111. Fixed to 3 digits. The same fix corrects UWB ¶100–103. Any document
parser must be document-scoped, not NOI-scoped.

---

## 4. Consistency verdict

The core contract still holds:

- `RequestForComment` as the unit of triage.
- `Paragraph` as provenance.
- `Issue` as the stable cross-document anchor.
- `ASKS_ABOUT` with confidence/review status.
- Multi-issue is rare; a hierarchy is right.
- Section ranges are required for NPRMs; single-paragraph issues for the NOI.

**New extensions from Auction 115:**

1. **`RESTATES` / `SUMMARIZES`** for IRFA and summary sections; dedupe proposals
   by target.
2. **`target` on proposals** (rule section, procedure, auction parameter).
3. **Domain-extensible question types** (or use `topics` as the auction lens).
4. **Issue kinds / `has_asks=false`** for informational sections.
5. **Quote snapping/rejection** for invalid quotes.

No new node type is required. `RequestForComment` with modality + target can
represent an auction proposal; `ProposedRule` can remain a promotion for later
if queries need it.

---

## 5. Artifacts

| Artifact | Path |
|---|---|
| Auction dashboard | `~/Desktop/ecfs-au-request-triage.html` |
| Triage JSON | `/mnt/data/_ECFS_/sandbox/triage-au-26-191/triage.json` |
| Request extracts | `/mnt/data/_ECFS_/sandbox/triage-au-26-191/requests/` |
| Sweep extracts | `/mnt/data/_ECFS_/sandbox/triage-au-26-191/sweep/` |
| Derived spine | `/mnt/data/_ECFS_/enrichment/au-26-191/au_issues.json` |
| Clean text | `/mnt/data/_ECFS_/enrichment/au-26-191/au_clean.txt` |
| Screenshots | `~/Desktop/ecfs-au-{map,learn}.png` |

---

## 6. Next

1. **Freeze the contract** with the extensions: section ranges, proposal
   modality/target, `RESTATES`, issue kinds, domain question types, quote
   hygiene.
2. **Map the Wi-Fi Alliance comment** to the NOI request inventory — the real
   acceptance test.
3. **Add SubIssue/QuestionGroup** for the auction hubs (Acceptable Bids 25,
   Bid Processing 10) and UWB's Scope of Use (62).
4. **Corpus scale:** request inventories for every NOI/NPRM; comments/replies/
   ex parte mapped to requests; measure response coverage and ignored asks.