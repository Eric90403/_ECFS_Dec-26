# 25-110 Issue Spine (D53)

Source of truth: `/mnt/data/_ECFS_/enrichment/25-110/issues.json`
(38 issues, extracted from FCC-25-20A1 with paragraph + verbatim quote
provenance). `issue_spans.jsonl` carries the quote spans. This file is the
reviewable in-repo snapshot; the JSON is the loader input.

Owner-gate decisions (Q1-Q6):

1. **Position model:** `Position` node (`stance`, `recommendation`,
   `confidence`) linked to `Filing`, `Filer`, and `Issue`.
2. **Granularity:** NOI question-level (38 issues). Filing-originated topics
   stay out of the spine until reviewed; no automatic issue promotion.
3. **Text boundary:** short labels and verbatim quotes stay in Neo4j;
   full filing/chunk text stays in the data root + Qdrant.
4. **Duplicate policy:** keep all filings and passages at index time. Exact
   and semantic dedupe are query-time/canonicalization layers.
5. **Pilot/gold size:** 25 filings, stratified by filer/type/attachment count,
   including two multi-attachment filings and two OCR filings. Expand only
   if the quality gate misses.
6. **Stance taxonomy:** `support`, `oppose`, `mixed`, `conditional`,
   `neutral`, `unclear`. Conditional is not forced into support/oppose.

| ID | ¶ | Category | Issue |
|---|---:|---|---|
| 25-110:I01 | 3 | technology | Commission actions to incentivize complementary PNT technologies |
| 25-110:I02 | 17 | technology | Full range of PNT technologies and solutions and supporting Commission action |
| 25-110:I03 | 24 | technology | Identification of additional promising PNT data sources |
| 25-110:I04 | 29 | technology | NextNav terrestrial PNT solutions |
| 25-110:I05 | 31 | technology | General benefits and challenges of particular PNT technologies |
| 25-110:I06 | 32 | technology | Geographic scope and coverage of complementary PNT |
| 25-110:I07 | 33 | technology | Infrastructure and end-user equipment requirements |
| 25-110:I08 | 34 | spectrum | Spectrum resources needed for PNT technologies |
| 25-110:I09 | 34 | interference | Interference resilience and implications of PNT technologies |
| 25-110:I10 | 35 | technology | Integration, interoperability, and standards for PNT technologies |
| 25-110:I11 | 36 | resilience | Resiliency of PNT technologies against jamming and interference |
| 25-110:I12 | 37 | technology | Performance metrics of PNT technologies |
| 25-110:I13 | 38 | technology | Key performance indicators and evaluation of PNT services |
| 25-110:I14 | 39 | public_safety | Downstream impacts on 911 systems and public safety equipment |
| 25-110:I15 | 40 | other | International considerations and cross-border coordination for PNT |
| 25-110:I16 | 41 | other | International standards, ITU processes, and harmonization for PNT |
| 25-110:I17 | 42 | economic | Economic considerations for developing and deploying complementary PNT |
| 25-110:I18 | 43 | economic | Public versus private provision of PNT technologies |
| 25-110:I19 | 44 | economic | Market forces and standards bodies in selecting PNT technologies |
| 25-110:I20 | 45 | economic | Funding, investment recovery, and market power in PNT deployment |
| 25-110:I21 | 46 | economic | Minimizing deployment costs by leveraging existing networks |
| 25-110:I22 | 47 | economic | Deployment structure and incentives for equipment incorporation |
| 25-110:I23 | 48 | technology | Space-based PNT technologies, augmentation, and foreign GNSS interoperability |
| 25-110:I24 | 49 | technology | Opportunistic and ancillary terrestrial PNT data collection |
| 25-110:I25 | 49 | technology | Use of crowd-sourced data in PNT technologies |
| 25-110:I26 | 50 | national_security | Unauthorized receipt of non-U.S. GNSS signals by U.S. devices |
| 25-110:I27 | 51 | national_security | Security threats and benefits of permitting foreign GNSS signals |
| 25-110:I28 | 52 | national_security | Nexus between the Covered List and PNT equipment |
| 25-110:I29 | 53 | other | Specific Commission actions to support diverse, robust, and reliable PNT |
| 25-110:I30 | 54 | legal | Amending or adopting rules to promote complementary and alternative PNT |
| 25-110:I31 | 55 | legal | Existing rules that impede PNT investment and development |
| 25-110:I32 | 56 | legal | Adoption of definitions for key PNT terms |
| 25-110:I33 | 57 | spectrum | Spectrum policy, band suitability, and licensing structures for PNT |
| 25-110:I34 | 58 | legal | Technology neutrality of Commission rules for PNT |
| 25-110:I35 | 59 | legal | Sources of Commission legal authority to promote RF-based PNT |
| 25-110:I36 | 60 | other | Public-private partnerships for PNT development |
| 25-110:I37 | 61 | technology | Testbeds and demonstration projects for PNT technologies |
| 25-110:I38 | 62 | other | Use of Innovation Zones to test PNT technologies |

Review note: all 38 quote spans were revalidated after normalizing only PDF
hyphenation/whitespace artifacts. Q1-Q6 are resolved by the decisions above;
issue additions/merges after B1 are owner-review actions, not automatic LLM
writes.