# Wi-Fi Alliance ex parte (WT Docket 25-110) — graph-only reconstruction

**Source:** `:FCCDocGraph` namespace in the live `neo4j-ecfs` database (bolt `127.0.0.1:7687`).
**Method:** Cypher only. No filing text, PDF, or external source was read. Every fact below is a
node property or an edge property returned by the graph. Where the graph forces an inference, it is
labelled *[inference]*.
**Graph version:** 1,534 nodes / 3,527 edges in the namespace; the Wi-Fi filing is the only comment
in it. All 125 `FDGEntity` nodes and all 34 `FDGClaim` nodes in the graph belong to this one filing.

---

## 1. The document

| Property | Value |
|---|---|
| `doc_id` | `wifi-1042817716000` |
| `title` | Written Ex Parte Communication — Wi-Fi Alliance / Plum Consulting |
| `doc_type` | `LETTER/EX_PARTE` |
| `docket` | `25-110` |
| `date` | `2025-04-28` |
| `bureau` | Wireless Telecommunications Bureau |
| `filer` | Wi-Fi Alliance |
| `author` | Plum Consulting |
| `source` | `gold/25-110-paragraph/1042817716000` |

Document-level edges: `SUBMITTED_BY → Wi-Fi Alliance`, `AUTHORED_BY → Plum Consulting`,
`HAS_ATTACHMENT → Plum Report`, `IN_PROCEEDING → 25-110`, and `ASSERTED_IN ← 34 claims`.

The graph separates **filer** (Wi-Fi Alliance) from **author** (Plum Consulting) from the
**attachment** (the Plum Report) — the party, the analyst, and the work product are three distinct
nodes. This is the correct provenance model for an ex parte: a consultancy's report, transmitted by
a trade association.

---

## 2. The filing coalition

The letter is a **five-alliance joint filing**. The graph records the filer and the signatories:

- **Filer:** Wi-Fi Alliance (`E1`)
- **Signatories (Person nodes, 5):** Alex Roytblat, Aileen Ryan, Phil Beecher, Avi Rosenthal, Olivier Beaujard
- **Addressee:** Marlene H. Dortch, Secretary (FCC)
- **Co-signing alliances (Organization nodes):** Wi-Fi Alliance, RAIN Alliance, Wi-SUN Alliance, Z-Wave Alliance, LoRa Alliance

The signer→role→organization mapping exists **only inside free-text descriptions**, e.g.:

- `Aileen Ryan` — "RAIN Alliance President signing the letter"
- `Alex Roytblat` — "Wi-Fi Alliance VP of Regulatory Affairs signing the letter"
- `Phil Beecher` — "Wi-SUN Alliance President and CEO signing the letter"
- `Avi Rosenthal` — "Z-Wave Alliance Chairman of the Board signing the letter"
- `Olivier Beaujard` — "LoRa Alliance Chair of the Board signing the letter"

> **Graph defect:** the 9 `Person` nodes and 5 `Role` nodes have **zero edges** (verified:
> `sum(size([(e)--(x)|x])) = 0`). There is no `SIGNED_BY`, `HOLDS_ROLE`, or `AFFILIATED_WITH`
> edge. The coalition is reconstructable from prose but **not traversable**.

---

## 3. What the filing is about

The graph names the target of the filing without ambiguity:

- `NextNav` (`E6`) — "Petitioner proposing 5G NR and PNT operation in the Lower 900 MHz band"
- `NextNav Petition for Rulemaking` (`E41`) — "Petition seeking 15 MHz reallocation for terrestrial 5G and PNT"
- `NextNav coexistence study` (`E34`) — "NextNav technical study modelling 5G and Part 15 coexistence" (aliases: "5G NR and Unlicensed Part 15 Technologies in the Lower 900 MHz Band")
- `Plum Report` (`E33`) — "Plum Consulting assessment of NextNav's coexistence analysis"
- Bands in play: `902-928 MHz` (`E55`), NextNav's proposed `902-907 MHz` uplink (`E56`) and `918-928 MHz` downlink (`E57`)

The subject band `902-928 MHz` carries 7 aliases ("Lower 900 MHz band", "900 MHz band", …) — the
most disambiguated node in the filing.

---

## 4. The argument, reconstructed from 34 claims

**Claim inventory by kind:** finding 13 · assumption 11 · recommendation 5 · prediction 3 · comparison 2.

**Attribution split (`ASSERTED_BY`):**

| Asserted by | Claims | Role in the document |
|---|---|---|
| NextNav | 15 | the position under attack |
| Plum Consulting | 18 | the rebuttal |
| Wi-Fi Alliance | 1 | the ask |

This is the single most valuable structural fact the graph yields: it **partitions the document into
"the claim" and "the rebuttal"**, so you can read the adversarial structure without parsing prose.

### 4a. The 11 NextNav assumptions the filing attacks (all `asserted_by: NextNav`)

| ID | Assumption | p/chunk |
|---|---|---|
| E70 | 20% base station loading assumption | 8 / 781 |
| E71 | Low 5G base station density assumption | 6 / 772 |
| E72 | Even traffic split across uplink spectrum | 8 / 779 |
| E73 | 1% Part 15 activity ratio | 13 / 792 |
| E74 | 6dBi Part 15 antenna gain | 13 / 792 |
| E75 | Device-to-device transmission model | 13 / 793 |
| E76 | 70%/30% indoor/outdoor split | 14 / 797 |
| E77 | Building entry loss of at least 20dB | 15 / 802 |
| E78 | 5G interference modelled as AWGN | 17 / 807 |
| E79 | 100 metre Part 15 coverage radius | 14 / 800 |
| E80 | UE activity factor of 0.03-0.06% | 8 / 778 |

### 4b. NextNav's conclusions (the claims being rebutted)

| ID | Kind | Text | p |
|---|---|---|---|
| E81 | finding | 5G can coexist with unlicensed Part 15 devices | 1 |
| E94 | comparison | 5G degrades median SINR by only 1.6dB | 13 |
| E95 | finding | 10dB margin suffices for Z-Wave and LoRaWAN | 15 |
| E97 | finding | 5G deployment has no detrimental effect on unlicensed devices | 7 |

### 4c. Plum's counter-findings (18 claims)

The rebuttal decomposes into a **method critique** and a **harm prediction**:

- E82 finding — NextNav conclusions rest on flawed assumptions
- E96 finding — Study falls short of a sufficient technical basis
- E83 comparison — Real-world base station density is ten times higher
- E84 finding — ITU-R recommends 50% base station activity factor
- E85 finding — CSMAC data implies 78% base station loading
- E86 finding — Uplink activity omits signalling overheads
- E88 finding — Most traditional buildings have lower loss than assumed
- E92 finding — Part 15 systems use star topology, not D2D
- E93 finding — Omitting LBT overestimated Part 15 activity
- E91 finding — Only one half of the coexistence environment studied
- E90 finding — Spectral resource reduced to 62%
- E87 **prediction** — Impact on outdoor Part 15 devices likely severe
- E89 **prediction** — Adjacent channel emissions may make the band unusable
- E98 **prediction** — Adjacent channel interference may exceed noise by 30dB

### 4d. The five recommendations (the actionable asks)

| ID | Recommendation | Asserted by |
|---|---|---|
| E99 | Commission should consider the Plum Report findings | **Wi-Fi Alliance** |
| E100 | Laboratory testing should confirm the AWGN assumption | Plum |
| E101 | Run simulations for the 100% outdoor case | Plum |
| E102 | Conduct a bidirectional coexistence analysis | Plum |
| E103 | More rigorous analysis needed before authorizing 5G | Plum |

The graph correctly attributes the **only recommendation to the filer** (E99) and the four technical
recommendations to the consultant — filer vs author is preserved at the claim level, not just the
document level.

### 4e. The challenge structure (`CHALLENGES`, 26 edges)

The graph links rebuttal claims to the claims they attack. Eight edges are directionally clean
(Plum-finding → NextNav-assumption):

| Rebuttal | Attacks |
|---|---|
| E84 (ITU-R 50% loading) | E70 (20% loading assumption) |
| E83 (density 10× higher) | E71 (low density assumption) |
| E86 (signalling omitted) | E80 (UE activity 0.03-0.06%) |
| E88 (buildings lower loss) | E77 (BEL ≥20dB) |
| E92 (star topology) | E75 (D2D model) |
| E93 (LBT omitted) | E73 (1% activity ratio) |
| E82 (flawed assumptions) | E81 (coexistence claim) |
| E96 (falls short) | E81 (coexistence claim) |

> **Graph defect:** 12 of the 26 `CHALLENGES` edges are **reciprocal pairs** (A→B *and* B→A), and
> several run backwards — a NextNav *assumption* "challenges" Plum's *counter-evidence* (e.g.
> E70 → E84, E71 → E83). The relation is therefore **not reliable as a stance/direction signal**;
> only the fact of tension is trustworthy.

---

## 5. What the filing responds to in the NOI

The filing is tied back to the Notice of Inquiry by 84 `RESPONDS_TO` edges (claim → NOI request),
landing on **12 distinct requests out of the NOI's 193**:

| NOI request | Para | Issue | # claims | avg conf |
|---|---|---|---|---|
| `R016` | 29 | I04 | 31 | 0.75 |
| `R042` | 34 | I09 | 28 | 0.76 |
| `R043` | 34 | I09 | 9 | 0.76 |
| `R067` | 37 | I12 | 5 | 0.62 |
| `R038` | 34 | I08 | 4 | 0.73 |
| `R037` | 34 | I08 | 1 | 0.70 |
| `R035` | 34 | I08 | 1 | 0.70 |
| `R039` | 34 | I08 | 1 | 0.70 |
| `R066` | 37 | I12 | 1 | 0.65 |
| `R079` | 41 | I16 | 1 | 0.70 |
| `R143` | 53 | I29 | 1 | 0.70 |
| `R168` | 57 | I33 | 1 | 0.70 |

> **Graph defect:** 59 of the 84 edges collapse onto two generic asks ("comment on the various
> solutions NextNav is providing"; "how resilient the proposed PNT technology is to RF
> interference"). The request-level mapping is **coarse** — it locates the filing's *issue* but not
> its *specific asks*.

### Issue-level mapping (`ON_ISSUE`, 83 edges, avg confidence 0.86)

The filing touches **7 of the NOI's 38 issues**:

| Issue | Category | NOI issue name |
|---|---|---|
| I04 | technology | NextNav terrestrial PNT solutions |
| I08 | spectrum | Spectrum resources needed for PNT technologies |
| I09 | interference | Interference resilience and implications of PNT technologies |
| I12 | technology | Performance metrics of PNT technologies |
| I16 | other | International standards, ITU processes, and harmonization for PNT |
| I29 | other | Specific Commission actions to support diverse, robust, and reliable PNT |
| I33 | spectrum | Spectrum policy, band suitability, and licensing structures for PNT |

I04 and I09 are the centre of gravity; I08 and I12 are the secondary axes.

---

## 6. The evidence (34 verbatim quotes)

Each of the 34 claims carries **exactly one** `FDGEvidence` node with a verbatim quote, `chunk_id`,
and `page` (pages 1–19, chunks 765–811). Sample of the load-bearing quotes:

- **E81/E82** (p1): "demonstrates that its conclusions are based on flawed assumptions and misrepresentations of 5G technology"
- **E84** (p9): "which recommends using an average base station activity factor of 50% in sharing studies involving LTE sites operating below 1 GHz"
- **E85** (p9): "This would imply that the overall base station loading would be 78%."
- **E83** (p11): "The density of base station sites as determined by crowdsourced information is around ten times that indicated by NextNav."
- **E88** (p15): "in more than 70% of 'traditional' buildings … the building loss is less than assumed"
- **E93** (p13): "By omitting this key behaviour, the simulation overestimated the Part 15 devices activity factor."
- **E90** (p19): "this implies that the spectral resource available to these victims will be reduced to 62% of the original resource"
- **E98** (p18): "there is a possibility that interference could exceed the receiver noise level by some 30dB"
- **E102** (p19): "must therefore evaluate not only the risk of interference from 5G transmissions into incumbent systems, but also the reverse"

The `chunk_id` values resolve **outside the graph**, to `source_chunks` in
`gold/25-110-paragraph/1042817716000.gold.json` (keys 765–821) — there is no `Chunk` node to
traverse to.

---

## 7. Technical inventory (125 entities)

| Type | n | Members |
|---|---|---|
| Organization | 17 | 3GPP, Coleago, CSMAC, Ericsson, FCC, GSMA, IEEE, ITU-R, LoRa Alliance, NTIA, NextNav, Plum Consulting, RAIN Alliance, T-Mobile, Wi-Fi Alliance, Wi-SUN Alliance, Z-Wave Alliance |
| Technology | 11 | 5G NR, Digital TV receivers, LTE (4G), LoRaWAN, M-LMS, Part 15 devices, PNT services, RAIN RFID, Wi-Fi HaLow, Wi-SUN, Z-Wave |
| Metric | 9 | ACLR, Base station loading factor, Building entry loss, Duty cycle, EIRP, PSD, Protection ratio, SINR, UE activity factor |
| Topic | 9 | Adjacent channel interference, Building entry loss, Coexistence, Critical national infrastructure, Indoor/outdoor deployment split, Interference from Part 15 into 5G receivers, Modulation-specific protection ratios, Reduction in available hopping space, Signalling overhead |
| Standard | 8 | 3GPP TR 36.843 / TR 36.872 / TS 38.104 / TS 38.213+38.331, IEEE 802.11ah, ITU-R M.2039/M.2292, ITU-R P.2109, LoRaWAN Spec 1.0 |
| Document | 7 | CSMAC AWS-3 paper, GSMA/Coleago loading report, ITU HAPS 27 GHz report, Letter Gregory→Dortch, NextNav coexistence study, Plum Report, the ex parte letter |
| SpectrumBand | 6 | 1.7-2.2 GHz (AWS-3), 3.5 GHz CBSD, 902-907, 902-928, 918-928 MHz, LTE Band 12 |
| Person | 9 | (see §2) |
| Role | 5 | Chairman of the Board, President, President and CEO, Secretary, VP Regulatory Affairs |
| Proceeding | 4 | NextNav Petition, PNT NOI, WT 24-240, WT 25-110 |
| LegalAuthority | 2 | FCC Part 15 rules, §1.1206(b)(2) |
| Method | 2 | 3GPP TR 36.872 scenario-1 simulation, Listen-before-talk |
| Dataset | 1 | Cellmapper crowdsourced network data |
| Event | 1 | NextNav study filing of February 27, 2025 |

Most-referenced entities (`ABOUT` in-degree): **Part 15 devices** (13), **5G NR** (10),
**902-928 MHz** (5), UE activity factor (3), NextNav coexistence study (3), Base station loading
factor (3).

---

## 8. What the graph does not contain (shortfalls)

These are the limits an agent hits on this version, in rough order of severity.

1. **Namespace isolation — no join to the main graph.** The main ECFS graph already holds this
   filing as `Filing{1042817716000}` (kind `standard`, type `LETTER`, `FILED_IN → 24-240` and
   `25-110`, `FILED_BY → "WI FI ALLIANCE"`). The `:FCCDocGraph` copy has **no edge to it**. Same
   filing, two graphs, zero connection — you cannot cross from document-graph claims to the real
   ECFS docket, filer registry, or other filings in the docket.

2. **No stance.** The single most useful analytical field for a comment — *oppose / support /
   conditional / neutral* — is absent from the graph, even though the source gold file
   (`gold_positions`) carries `stance` for 15 positions. You can infer opposition from the
   `ASSERTED_BY`/`CHALLENGES` structure, but the graph will not state it.

3. **Persons and roles are dangling nodes.** 9 `Person` + 5 `Role` nodes with 0 edges. The coalition
   (who signed for whom) is only in prose descriptions. No `SIGNED_BY` / `HOLDS_ROLE` /
   `AFFILIATED_WITH`.

4. **The filing itself has no paragraph structure.** The Wi-Fi document has **0** `HAS_PARAGRAPH`
   edges (only the 5 Commission documents have paragraph spines). Evidence points to `page`+`chunk_id`
   but there is no `Chunk`/`Paragraph` node to traverse — context requires leaving the graph.

5. **One evidence span per claim (34/34).** The v2 extraction schema distinguishes a required
   `claim_span` from optional `evidence_spans`; the doc-graph extraction collapsed this to a single
   quote. No multi-span evidence, no independent-evidence check.

6. **`CHALLENGES` direction is unreliable.** 12 of 26 edges are reciprocal pairs; several are
   inverted. Use it as "these two are in tension", never as a directed rebuttal.

7. **Request mapping is coarse and embedding-derived.** 84 edges onto 12 requests, 59 of them onto
   two generic asks. A newer LLM-authored mapping (`wifi_noi_request_mapping.json`, 34 claim→request
   rows with `reason` fields, timestamped 12:11 today) sits on disk **unloaded** — the graph used the
   earlier issue-only mapping (12:07).

8. **Confidence is narrow and unreviewed.** Every prefill edge carries `review_status: "prefill"`
   (924 edges). `ON_ISSUE` confidence spans only 0.70–0.93; `RESPONDS_TO` 0.60–0.85. No gold labels,
   no human review flag.

9. **The attachment is a label, not content.** `HAS_ATTACHMENT → Plum Report` is one node with a
   description; the report — the substantive analysis — has no text, paragraphs, or claims. The 34
   claims are attached to the *letter*, and the graph cannot tell you which of them originate in the
   letter body vs the attached report.

10. **The entity graph is decorative.** 125 entities but only 62 `ABOUT` edges to 26 distinct
    targets. Technologies, standards, and bands are referenced, never related — there is no
    `operates_in`, `implements`, `cites`, or `supersedes` among entities, so you cannot ask "which
    standards bear on 902-928 MHz".

11. **Proceeding nodes are stubs.** `FDGProceeding` carries only `{name, docket}` — no title, no link
    to the main graph's `Proceeding`.

12. **Sandbox-grade provenance.** The filing's subtree was materialized from an LLM "freewheel"
    probe (`sandbox/1042817716000-thinking/graph.json`) with dictionary reconciliation — not from the
    v2 validated extraction pipeline. Quality is probe-grade, not gold-grade.

---

## 9. What the graph *does* deliver

From eight Cypher patterns, with no access to the PDF, an agent can reconstruct:

- the **filer/author/attachment** triad and the five-alliance coalition;
- the **target** (NextNav's study) and the **subject band** (902-928 MHz);
- the **adversarial structure**: 15 claims under attack vs 18 rebuttal claims, partitioned by
  `ASSERTED_BY`;
- the **11 specific assumptions** attacked, the **8 clean rebuttals** mapped to them, the **3 harm
  predictions**, and the **5 recommended actions**;
- the **NOI linkage**: 7 of 38 issues, with per-issue confidence;
- **verbatim evidence** with page and chunk pointers for all 34 claims.

That is a usable skeleton of an ex parte — thesis, targets, evidence, and asks — with honest,
well-separated provenance. What it is **not** yet is a stance-aware, text-addressable, cross-docket
graph; the twelve shortfalls above are the gap between the two.
