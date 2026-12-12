# 2022 QRR NPRM Consistency Test — MB Docket 22-459

**Status:** consistency test / design memo  
**Date:** 2026-12-09  
**Document:** *2022 Quadrennial Regulatory Review — Review of the Commission's
Broadcast Ownership Rules and Other Rules Adopted Pursuant to the
Telecommunications Act of 1996*, MB Docket No. 22-459 (FCC 25-64)  
**Federal Register:** 2025-20001, 90 FR 51291 (2025-11-17), 10 pages / 10,351 words  
**Companions:** `noi_triage_25-110.md`, `nprm_triage_uwb-26-245.md`,
`nprm_triage_au-26-191.md`  
**Artifacts:** `~/Desktop/ecfs-qrr-request-triage.html`,
`/mnt/data/_ECFS_/sandbox/triage-qrr-22-459/`,
`/mnt/data/_ECFS_/enrichment/qrr-22-459/`

---

## 0. TL;DR

The contract holds, and the QRR is the **cleanest partition** in the set:

- **194 requests / 18 section-ranged issues**
- **194/194 (100%) anchored** to a section
- **0 multi-issue, 0 orphans**
- **Question-heavy:** 102 `seek_comment` + 63 `ask` + 14 `request_data` +
  11 `seek_information`; only 2 proposals.

The asks are about **market competition and alternatives**, not the rule text.
Video Marketplace Competition (38), Local Radio Ownership Limits (33), Dual
Network Metrics (25), and Audio Marketplace Competition (19) are the hubs; the
legal rule sections themselves are thin (Radio Rule 4, TV Rule 4, Dual Network
Rule 1).

This is the Media Bureau counterpart to the Auction 115 test, and the clearest
demonstration that **modality is a document-type signature**, not a fixed
property of "an FCC request."

---

## 1. Source and method

- Federal Register text, 10,351 words, 10 pages, **¶1–66**.
- Derived 18 section-ranged issues:
  - Introduction and Framework ¶1–10
  - Local Radio Ownership Rule ¶11–13
  - Audio Marketplace Competition ¶14–17
  - Local Radio Ownership Limits ¶18–21
  - Local Television Ownership Rule ¶22–24
  - Video Marketplace Competition ¶25–30
  - Local Television Ownership Limits ¶31
  - Dual Network Rule ¶32–34
  - Dual Network Metrics and Competition ¶35–40
  - Dual Network and Network-Affiliate Model ¶41–44
  - Procedural Matters ¶45–47
  - IRFA Need for and Objectives ¶48
  - Legal Basis ¶49
  - Small Entities ¶50–53
  - Economic Impact and Compliance ¶54–56
  - Significant Alternatives ¶57–62
  - Federal Rules ¶63
  - Ordering Clauses ¶64–66
- Same extraction and section-anchored mapping; **8 concurrent workers** on
  `:8009`. Extraction: 57s for 194 requests.

---

## 2. Results

| Metric | Value |
|---|---:|
| Requests | **194** |
| Issues | 18 |
| Issues with requests | **14 / 18** |
| Multi-issue | **0 (0%)** |
| Orphans | 0 |
| Anchored | **194 / 194 (100%)** |
| Avg requests / issue | **10.78** |
| Quote-valid | 193 / 194 |

### 2.1 Distribution

| Issue | Requests | Range |
|---|---:|---|
| QRR:I06 Video Marketplace Competition | **38** | ¶25–30 |
| QRR:I04 Local Radio Ownership Limits | **33** | ¶18–21 |
| QRR:I09 Dual Network Metrics/Competition | **25** | ¶35–40 |
| QRR:I03 Audio Marketplace Competition | 19 | ¶14–17 |
| QRR:I16 Significant Alternatives | 19 | ¶57–62 |
| QRR:I10 Dual Network/Network-Affiliate | 18 | ¶41–44 |
| QRR:I01 Introduction and Framework | 11 | ¶1–10 |
| QRR:I07 Local Television Ownership Limits | 10 | ¶31 |
| QRR:I12 IRFA Need/Objectives | 7 | ¶48 |
| QRR:I02 Local Radio Ownership Rule | 4 | ¶11–13 |
| QRR:I05 Local Television Ownership Rule | 4 | ¶22–24 |
| QRR:I15 Economic Impact/Compliance | 3 | ¶54–56 |
| QRR:I11 Procedural Matters | 2 | ¶45–47 |
| QRR:I08 Dual Network Rule | 1 | ¶32–34 |
| 0 requests | 4 issues | Legal Basis, Small Entities, Federal Rules, Ordering |

Top four = **115 / 194 = 59%**. The economic competition sub-issues dominate;
the rule sections themselves are thin.

### 2.2 Modalities

| Modality | Count | Share |
|---|---:|---:|
| seek_comment | 102 | 53% |
| ask | 63 | 32% |
| request_data | 14 | 7% |
| seek_information | 11 | 6% |
| invite_comment | 2 | 1% |
| propose_rule | 1 | 0.5% |
| propose_action | 1 | 0.5% |

### 2.3 Question types

economic 76, scope 52, legal 25, technical 16, procedural 9, implementation 7,
policy 5, public_safety 2, security 1, other 1.

Economic + scope = 66% of asks. This is a market/competition review, not a
technical rulemaking.

### 2.4 Four-document comparison

| | NOI 25-110 | UWB NPRM | Auction 115 | QRR 22-459 |
|---|---:|---:|---:|---:|
| Requests | 193 | 221 | 141 | 194 |
| Issues | 38 | 17 | 31 | 18 |
| Avg / issue | 5.08 | 13.0 | 4.55 | 10.78 |
| Multi-issue | 2.1% | 0.5% | 0.7% | **0%** |
| Anchored | 97.9% | 97.7% | 98.6% | **100%** |
| Proposal asks | 0 | 20 | **93 (66%)** | 2 (1%) |
| Top issue share | 7.8% | 28.1% | 17.7% | 19.6% |
| Top-4 share | 23% | 60% | 47% | 59% |

The modality signature is the clearest discriminator:

- **NOI / QRR:** question-heavy.
- **UWB:** mixed (proposals + questions).
- **Auction 115:** proposal-heavy.

---

## 3. Findings

### 3.1 The cleanest partition so far

100% anchored, 0 multi-issue, 0 orphans. Every request falls inside one section
range. The QRR's sections are a natural partition; the request layer adds the
granularity. This is the strongest evidence that the **section-range anchor** is
the right structural prior.

### 3.2 The asks are about competition, not rule text

Video Marketplace 38, Local Radio Limits 33, Dual Network Metrics 25, Audio
Marketplace 19. The rule sections themselves: Local Radio Rule 4, Local TV Rule
4, Dual Network Rule 1. The Commission is seeking a market-competition record
and alternatives (Significant Alternatives 19), not line-by-line rule comments.
A graph centered only on "rule sections" would miss where the asks actually are.

### 3.3 Modality is a document-type signature

190/194 are `seek_comment`/`ask`/`request_data`/`seek_information`; only 2 are
proposals. Compare Auction 115: 93 proposals. The same `RequestForComment` node
covers both, but `modality` is not incidental — it is how you tell a QRR from an
auction procedures notice.

### 3.4 Informational issues are real

Four issues have 0 requests: Legal Basis, Small Entities, Federal Rules, and
Ordering Clauses. They are informational/procedural, not coverage failures.
`Issue.kind` / `has_asks=false` is needed.

### 3.5 Quote hygiene

One invalid quote (R190 ¶61). Add quote snapping/rejection. The same pattern as
the auction (2 invalid) and the UWB (0 after fixes).

### 3.6 Concurrency

8 concurrent requests on `:8009` handled the 10k-word document comfortably:
57s for extraction. The sectioned map-reduce scales with concurrency; the
reduce step is still the serial bottleneck.

---

## 4. Consistency verdict

The core contract holds across four documents and three bureaus:

- `RequestForComment` as the unit of triage.
- `Paragraph` as provenance.
- `Issue` as the cross-document anchor.
- `ASKS_ABOUT` with confidence/review status.
- Section ranges for NPRMs; single-paragraph issues for the NOI.
- Multi-issue is rare; a hierarchy with optional cross-links is correct.

The QRR adds no new structural requirement beyond what the UWB and Auction tests
already exposed. It mainly **confirms** the model and shows that the economic
competition layer, not the rule text, is where the asks concentrate.

Before the Wi-Fi mapping, freeze the contract with these extensions:

1. Section ranges (`COVERS_PARAGRAPH {start,end}`).
2. `propose_rule` / `propose_action` modality + `target`.
3. `RESTATES`/`SUMMARIZES` for IRFA/summary sections; dedupe by rule target.
4. `Issue.kind` / `has_asks=false` for informational sections.
5. Domain-extensible question types (or use `topics` for the domain lens).
6. Quote snapping/rejection.
7. `SubIssue`/`QuestionGroup` for hubs (QRR Video 38, UWB Scope 62, Auction
   Acceptable Bids 25).

---

## 5. Artifacts

| Artifact | Path |
|---|---|
| QRR dashboard | `~/Desktop/ecfs-qrr-request-triage.html` |
| Triage JSON | `/mnt/data/_ECFS_/sandbox/triage-qrr-22-459/triage.json` |
| Request extracts | `/mnt/data/_ECFS_/sandbox/triage-qrr-22-459/requests/` |
| Derived spine | `/mnt/data/_ECFS_/enrichment/qrr-22-459/qrr_issues.json` |
| Clean text | `/mnt/data/_ECFS_/enrichment/qrr-22-459/qrr_clean.txt` |
| Screenshots | `~/Desktop/ecfs-qrr-{map,learn}.png` |

---

## 6. Next

1. **Freeze the ontology contract** with the seven extensions above.
2. **Map the Wi-Fi Alliance comment** to the NOI request inventory — the
   acceptance test.
3. **Add SubIssue/QuestionGroup** and a domain-question-type registry.
4. **Corpus scale:** request inventories for every NOI/NPRM; comments/replies/
   ex parte mapped to requests; measure response coverage and ignored asks.