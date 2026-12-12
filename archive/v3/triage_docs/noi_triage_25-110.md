# NOI 25-110 — Request Triage Discovery Note

**Status:** discovery / design memo  
**Date:** 2026-12-09  
**Scope:** FCC Notice of Inquiry, WT Docket 25-110 (FCC 25-20A1), 38-issue spine  
**Artifacts:** `sandbox/triage.py`, `sandbox/triage_html.py`,
`/mnt/data/_ECFS_/sandbox/triage-25-110/`,
`~/Desktop/ecfs-noi-request-triage.html`

---

## 0. TL;DR

The 38-issue spine is a good **paragraph-level** partition, not a
**request-level** unit. The NOI contains **193 distinct requests for comment**
mapped to those 38 issues. **189/193 (97.9%)** sit in a paragraph the spine
already anchors; only **4 requests (2.1%)** genuinely span issues.

The right model is:

> **request = unit of triage · paragraph = provenance bridge · issue = stable
> cross-document anchor**

A single issue can be a hub of many sub-questions (I10 has 15), while five
issues have exactly one. The spine needs a request layer and probably a
sub-issue/question-group layer, not a flatter or denser issue graph.

Next: test the same contract on an NPRM (where asks include proposed rules and
tentative conclusions), then map the Wi-Fi Alliance comment's claims to the NOI
request inventory.

---

## 1. Question and context

NOIs and NPRMs typically seek comment on a large number of items. The existing
25-110 issue spine (38 issues) was extracted top-down from the Commission's own
NOI paragraphs (`enrichment/25-110/issues.json`). That spine works for
labeling a filing with issues, but it was not designed to answer:

- Which specific asks did the Commission make?
- Which asks coagulate under the same higher-order issue?
- Which asks are multi-issue, procedural, or unanchored?
- Which asks did a commenter actually respond to?

This note documents an experiment to answer those questions for 25-110 and to
derive the data-model implications.

**Source data**

| Item | Value |
|---|---|
| NOI text | `enrichment/25-110/noi.txt` (FCC 25-20A1) |
| Size | 15,554 words · 28 pages · 68 numbered body paragraphs |
| Issue spine | 38 issues, each with `noi_para`, `name`, `description`, `quote`, `category` |
| Model | `qwen4-35b-a3b-fp8` (vLLM), thinking on, 1M context |
| Embeddings | `dunzhang/stella_en_1.5B_v5` |

The NOI fits the model context easily (~25k tokens). The experiment is about
structure and mapping, not context capacity.

---

## 2. Method

1. **Parse numbered body paragraphs.** Track `^(N).` sequence; drop
   subsection headings (short, title-case lines) and keep the longest duplicate.
   Result: 68 body paragraphs.
2. **Extract requests.** Window the paragraphs to ~2,000 words; for each window,
   an LLM extracts every distinct ask with:
   - `para` — NOI paragraph number
   - `quote` — exact verbatim span
   - `text` — normalized ask
   - `modality` — seek_comment / seek_information / invite_comment / ask /
     request_data / propose / other
   - `question_type` — definition / scope / technical / economic / security /
     public_safety / legal / procedural / implementation / policy / other
   - `topics` — free terms
   Extraction: 4 workers, thinking on, 15k reasoning / 40k output per window.
3. **Map to the 38 issues.**
   - **Pass 1 (pure embedding):** cosine between request text and issue
     name/description/quote; top-k; threshold 0.38.
   - **Pass 2 (paragraph-anchored):** if the request's paragraph has one or more
     spine issues, restrict candidates to those issues; embeddings only break
     ties (e.g. ¶34 → I08/I09). Unanchored requests fall back to embedding.
4. **Aggregate.** Per-issue primary/total counts, multi-issue, orphans, issue ×
   question-type matrix, paragraph density, co-occurrence.
5. **Render.** Self-contained dashboard with a coagulation map, issue dossiers,
   request inventory, and learnings.

**Reproduce**

```bash
cd /home/eric/_ECFS_
venv/bin/python -m sandbox.triage \
  --out-dir /mnt/data/_ECFS_/sandbox/triage-25-110
venv/bin/python -m sandbox.triage_html
```

`--reuse` reruns mapping/aggregation from the saved per-window extracts.

---

## 3. Findings

### 3.1 The spine is a paragraph-level partition

| Metric | Value |
|---|---:|
| Requests extracted | **193** |
| Issues | 38 |
| Paragraph-anchored | **189 (97.9%)** |
| Unanchored (embedding-only) | 4 |
| Multi-issue | **4 (2.1%)** |
| Orphans | 0 |
| Avg requests / issue | 5.08 |
| Quote-valid | 193/193 |

Only four requests lack an exact issue paragraph, all in background prose:
¶4 (spectrum authority), ¶14 (federal resiliency work), ¶18 (identify omitted
RF-based PNT solutions). They mapped plausibly to I35, I11, and I09.

### 3.2 Granularity is wildly uneven

| Requests | Number of issues | Examples |
|---:|---:|---|
| 7+ | 9 | I10 (15), I33 (12), I30 (11), I07/I26/I27 (9) |
| 4–6 | 18 | I08, I36, I02, I11, I12, I13, I20, I28 |
| 2–3 | 6 | I04, I21, I24, I32, I35, I38 |
| 1 | 5 | I03, I14, I15, I17, I29 |

**I10 — Integration, interoperability, and standards — is the hub: 15 requests.**
It includes distinct asks about:

- viewing PNT as individual technologies vs data sources vs components;
- which technologies work better together;
- dependence on existing PNT for time/data;
- decentralized protocol-level solutions;
- complement vs RF-based alternative to GPS;
- which elements need to interoperate;
- current standards and gaps;
- standards evolution and backward compatibility;
- transition to alternative PNT sources;
- obsolescence and firmware/software updates.

A single `Issue` node hides all of that structure. The same pattern, at smaller
scale, holds for I33 (spectrum policy), I30 (rulemaking), I07 (infrastructure),
and I26/I27 (security).

### 3.3 Multi-issue is rare but real

Only 4 requests span issues:

| Request | ¶ | Issues | Why |
|---|---|---|---|
| R005 | 4 | I35 / I33 | spectrum authority + policy |
| R013 | 18 | I09 / I02 | identify omitted RF-based PNT solutions |
| R041 | 34 | I09 / I08 | additional spectrum + interference |
| R113 | 49 | I24 / I25 | opportunistic terrestrial + crowdsourced data |

Two come from shared paragraphs (¶34 → I08/I09; ¶49 → I24/I25); two come from
unanchored background paragraphs. **The model should be hierarchical with
optional cross-links, not a dense issue co-occurrence web.**

### 3.4 Question type and category are different axes

**Question types:** technical 69, legal 24, economic 24, implementation 19,
scope 18, policy 15, security 14, procedural 4, definition 2, other 2,
public_safety 2.

**Category totals (mapped requests):** technology 78, legal 25,
national_security 24, economic 23, spectrum 19, other 17, resilience 6,
interference 5, public_safety 1.

The spine has one `category` per issue. It does not encode whether a request is
technical, legal, economic, or procedural. That mix is exactly what triage
needs.

### 3.5 Request pressure concentrates in a handful of paragraphs

Densest NOI paragraphs: **¶35 (15)**, ¶54 (11), ¶57 (11), ¶34 (10),
¶33 / ¶50 / ¶51 (9), ¶48 / ¶60 (7).

The long tail is one-request paragraphs. A document model that treats each
paragraph as a single unit loses this concentration.

### 3.6 The loop mattered

The first pass (pure embedding, threshold 0.38) over-assigned:

- all 38 issues populated;
- 0 orphans;
- inflated totals (e.g. I06 reached 43 total);
- 46 "multi-issue" requests.

Making the NOI paragraph anchor authoritative produced the clean distribution
above. **Lesson: the document's own structure is the strongest prior; use
embedding similarity only to break ties and to place unanchored text.**

### 3.7 Extraction granularity is a real caveat

The extractor over-split the discussion windows (45 / 59 / 60 requests in
windows 4–6). Some asks are fine-grained sub-questions; some are fragments
("Ask what the existing challenges are."). The inventory needs a dedupe/merge
step and a quality score before it becomes a trusted node set.

---

## 4. Data-modeling challenges

1. **Granularity mismatch.** The spine is paragraph-level; requests are finer.
   One issue can carry 15 sub-questions; another carries one.
2. **Paragraph ≠ issue.** ¶34 carries I08 (spectrum) and I09 (interference);
   ¶49 carries I24 (opportunistic terrestrial) and I25 (crowdsourced). The
   relation is many-to-many, even if rare.
3. **Multi-issue is the exception.** Do not model the issue layer as a dense
   network. Model a hierarchy with optional cross-links.
4. **Question type and modality are missing.** The spine's single category
   cannot distinguish technical vs legal vs economic vs procedural asks.
5. **Background and procedural text is outside the spine.** Four background
   requests are unanchored; procedural paragraphs (¶63–68) were excluded by
   design and need a separate class.
6. **Request identity across documents.** An NOI ask, an NPRM proposal, and a
   comment response are different objects. Request identity must be scoped by
   document + paragraph + span, not by text alone.
7. **Issue identity across documents.** An NPRM may restate, renumber, or split
   NOI issues. Issues need a canonical layer plus per-document mentions.
8. **Extraction is probabilistic.** Confidence, review status, and provenance
   must be first-class.

---

## 5. Proposed spine and structure

### 5.1 Nodes

| Node | Key | Notes |
|---|---|---|
| `Document` | `document_id` | NOI, NPRM, comment, reply, ex parte, letter, order |
| `Paragraph` | `(document_id, para)` | Numbered Commission paragraph; provenance bridge |
| `RequestForComment` | `(document_id, para, request_id)` | One distinct ask; quote + normalized text |
| `Issue` | `issue_id` | Stable cross-document anchor (e.g. 25-110:I10) |
| `IssueTheme` | `theme_id` | Optional higher-order grouping (e.g. technology, legal) |
| `SubIssue` / `QuestionGroup` | `(issue_id, group_id)` | Optional grouping of related asks within an issue |
| `Proceeding` | `docket` / `RIN` | WT 25-110, etc. |
| `Filer` / `Author` | `org_id` | Commenter, counsel, consultant (filer ≠ author) |
| `Claim` / `Assumption` | `(document_id, claim_id)` | Content units in comments/replies |
| `EvidenceSpan` | `(document_id, chunk_id, page)` | Verbatim grounds |

### 5.2 Edges

```
(Document)-[:HAS_PARAGRAPH]->(Paragraph)
(RequestForComment)-[:IN_PARAGRAPH]->(Paragraph)
(RequestForComment)-[:ASKS_ABOUT {confidence, review_status}]->(Issue)
(RequestForComment)-[:HAS_QUESTION_TYPE]->(QuestionType)
(RequestForComment)-[:HAS_MODALITY]->(Modality)
(Issue)-[:ASKED_IN]->(Paragraph)                     # the NOI anchor
(Issue)-[:PART_OF]->(IssueTheme)
(SubIssue)-[:PART_OF]->(Issue)
(RequestForComment)-[:PART_OF]->(SubIssue)?          # optional
(Document)-[:IN_PROCEEDING]->(Proceeding)
(Comment)-[:RESPONDS_TO]->(RequestForComment)        # the bridge we want
(Comment)-[:ON_ISSUE]->(Issue)
(Reply)-[:REPLIES_TO]->(Comment)
(ExParte)-[:EX_PARTE_RE]->(Proceeding)
(Claim)-[:ASSERTED_IN]->(Document)
(Claim)-[:RESPONDS_TO]->(RequestForComment)
(Claim)-[:EVIDENCED_BY]->(EvidenceSpan)
```

### 5.3 Properties

- `RequestForComment.modality`: seek_comment / seek_information /
  invite_comment / ask / request_data / propose_rule / propose_action / other.
- `RequestForComment.question_type`: definition / scope / technical / economic /
  security / public_safety / legal / procedural / implementation / policy /
  other.
- `RequestForComment.confidence`, `review_status`, `extractor_version`.
- `Paragraph.page`, `Paragraph.text_hash`.
- `Issue.category`, `Issue.name`, `Issue.description`, `Issue.quote`.
- `Claim.kind`: assumption / finding / recommendation / prediction / comparison /
  definition / legal_argument.

### 5.4 Identity rules

- A request is **document-scoped**: `(document_id, para, request_id)`. The same
  ask in an NOI and an NPRM is not the same node; link via `RESTATES` or
  `SUCCEEDS` if needed.
- An issue is **proceeding-scoped and canonical**: `issue_id` stays stable
  across the NOI/NPRM/comments. Per-document restatements become `IssueMention`
  or `IssueVersion` edges.
- A paragraph is **document-scoped**: `(document_id, para)`.
- A claim is **document-scoped**: `(document_id, claim_id)`.

### 5.5 Why this shape

- It preserves the Commission's own paragraph structure as provenance.
- It makes the request the unit of triage and response.
- It keeps the issue as the stable cross-document anchor for retrieval and
  comparison.
- It allows a request to map to one issue (the norm) or several (the exception)
  with confidence.
- It supports later comment/reply/ex parte mapping without changing the spine.

---

## 6. NPRM consistency test

### 6.1 Why NPRMs are the right next test

NPRMs are not just larger NOIs. They typically include:

- **proposed rules** (specific rule text);
- **tentative conclusions**;
- requests for comment on proposals, alternatives, and record gaps;
- legal authority and procedural sections.

The contract must distinguish an open question from a proposed rule. If the
model only has `RequestForComment`, the NPRM will either flatten proposals into
questions or lose them. Likely additions:

- `RequestForComment.modality` values `propose_rule` / `propose_action`;
- optional `ProposedRule` and `TentativeConclusion` nodes;
- `RequestForComment.target` (rule section, issue, or record gap).

### 6.2 Candidate

The 25-110 NPRM is OMB-pending (RIN 3060-AM01, at OMB since 2026-03-02), so it
is not available for this test. A good first NPRM is a substantive, technical
proceeding in a different bureau/domain:

- **Unleashing the Power of Unlicensed Ultra-Wideband Devices** —
  ET Docket No. 26-245, FCC 26-66, FR 2026-22337 (2026-11-02).
  Technical/spectrum; many proposed rule changes and coexistence questions.
- Second candidate: **Cybersecurity Labeling for Internet of Things** —
  PS Docket No. 23-239, DA 26-1162, FR 2026-23812 (2026-11-23). Different
  domain (security/procedural); tests the taxonomy's breadth.

### 6.3 Test plan

1. Fetch the NPRM text (FR full text XML/HTML or ECFS).
2. Parse numbered paragraphs and section headings.
3. Extract asks with the same schema, adding `propose_rule` /
   `propose_action` modality.
4. Derive or locate the NPRM's issue spine (if it restates NOI issues, use the
   canonical issues + `IssueMention`).
5. Map asks with the same paragraph-anchored method.
6. Compare against 25-110 on:
   - paragraph-anchoring rate;
   - multi-issue rate;
   - request type/modality mix;
   - granularity distribution (hubs vs one-request issues);
   - shared paragraphs;
   - orphan/procedural rate;
   - whether proposed rules fit the `RequestForComment` contract or require a
     subtype.
7. Decide whether the contract is stable, needs a subtype, or needs a different
   unit.

**Consistency is not "same counts."** It is: the same node/edge/property
contract can represent the NPRM's asks without special cases, and the same
queries work (which asks, which issues, which are multi-issue, which are
procedural, which are rule proposals).

**Result (2026-12-09):** see `nprm_triage_uwb-26-245.md` and
`nprm_triage_au-26-191.md`. The UWB NPRM (221 requests / 17 section-ranged
issues) confirms the core contract and requires section ranges
(`COVERS_PARAGRAPH`), `propose_rule`/`propose_action` modalities, a canonical
category registry, and an informational-issue kind. Auction 115 (141 requests /
31 section-ranged issues) adds proposal dominance (66%), IRFA
`RESTATES`/dedupe-by-target, and domain-extensible question types. The 2022 QRR
(194 requests / 18 section-ranged issues; 100% anchored, 0 multi-issue, 0
orphans) is the Media Bureau counterpart and the cleanest partition in the set
(`nprm_triage_qrr-22-459.md`). The request remains the unit of triage; the issue
remains the cross-document anchor.

---

## 7. Wi-Fi Alliance comment mapping (after the spine stabilizes)

The Wi-Fi Alliance / Plum Consulting comment graph is the acceptance test for
the ontology. It currently has ~79 entities, 22 claims, 8 assumptions, and
topics (building entry loss, site density, AWGN, etc.). The NOI graph has
requests and issues. The bridge should be:

```
(Comment)-[:IN_PROCEEDING]->(Proceeding 25-110)
(Comment)-[:RESPONDS_TO]->(RequestForComment)
(Claim)-[:ASSERTED_IN]->(Comment)
(Claim)-[:RESPONDS_TO]->(RequestForComment)
(Claim)-[:ON_ISSUE]->(Issue)
(Claim)-[:ABOUT]->(Topic/Technology/Band)
(Claim)-[:EVIDENCED_BY]->(EvidenceSpan)
```

The test questions:

- Which NOI requests did Wi-Fi Alliance/Plum respond to?
- Which requests were ignored by this filing?
- Which assumptions/evidence attach to which request/issue?
- Can an agent traverse comment claim → request → issue → other comments?

This will validate whether the request inventory is the right unit. If the
comment's claims map cleanly to requests, the model is right. If they only map
at the issue level, the request layer is too fine or the extraction needs
better span alignment.

---

## 8. Risks and open decisions

- **Naming:** `RequestForComment` vs `CommissionAsk` vs `Question`. A broader
  `CommissionAsk` may be better once NPRM proposals are included.
- **NPRM subtypes:** `ProposedRule`, `TentativeConclusion`, or a modality/target
  property. Prefer properties first; promote to nodes only if queries need them.
- **Paragraph identity:** `(document_id, para)` is stable within a document;
  cross-document paragraph alignment is not assumed.
- **Issue identity:** canonical issues + per-document mentions/versions. Do not
  let an NPRM silently renumber the spine.
- **Review gating:** extraction is prefill; only reviewed requests/issues become
  asserted. Keep `confidence` and `review_status` on every edge.
- **Extraction granularity:** dedupe/merge over-split asks; flag fragments;
  separate procedural/background asks.
- **Scale:** every NOI/NPRM emits a request inventory; every comment/reply maps
  to requests. This is a corpus-scale model, not a one-document view.

---

## 9. Artifacts

| Artifact | Path |
|---|---|
| Triage dashboard | `~/Desktop/ecfs-noi-request-triage.html` |
| Triage JSON | `/mnt/data/_ECFS_/sandbox/triage-25-110/triage.json` |
| Per-window request extracts | `/mnt/data/_ECFS_/sandbox/triage-25-110/requests/` |
| Request extractor / mapper | `sandbox/triage.py` |
| Triage HTML renderer | `sandbox/triage_html.py` |
| Screenshots | `~/Desktop/ecfs-triage-{map,issues,requests,learn}.png` |
| Earlier NOI graph | `~/Desktop/ecfs-freewheel-noi-25-110.html` |
| Earlier Wi-Fi graph | `~/Desktop/ecfs-freewheel-1042817716000-thinking.html` |

---

## 10. Next steps

1. **NPRM consistency test** on ET Docket 26-245 (UWB) — same schema, same
   metrics, add proposed-rule modality. Decide if the contract holds.
2. **Refine request extraction**: dedupe/merge, fragment flags, procedural
   class, proposed-rule separation.
3. **Add a SubIssue/QuestionGroup layer** for hubs like I10 (15 asks under one
   issue).
4. **Map the Wi-Fi Alliance comment** to the NOI request inventory and run the
   acceptance queries.
5. **Freeze the ontology contract** (node/edge/property/identity/review rules)
   before loading anything into Neo4j.
6. **At corpus scale**, build request inventories for every NOI/NPRM, then map
   comments/replies/ex parte to requests and measure response coverage.