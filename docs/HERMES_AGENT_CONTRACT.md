# Hermes Research Agent Contract

Status: **active** (v1.4 — updated after D78 Brave/Firecrawl guardrails, D79
full `25-110` standard-filing V2 enrichment, D80 composite Petition+PN
`:Issue` provenance `source_doc` / `anchor_ref` + `run_docket_pipeline.py`,
D82 `25-306` + map-reduce issue spine, and D83 `25-322` + bidirectional
Stella re-index).

This document is the read-only consumption contract for Hermes research agents
and automated daily cron reports querying the ECFS warehouse. For schema and
system internals, see `DATA_MODEL.md` and `ARCHITECTURE.md`.

---

## 1. Access surfaces & routing (prefer top to bottom)

| Need | Surface | Endpoint / Path |
|---|---|---|
| Docket overview, top filers, docs, rulemakings | Research API (`:8005`) | `GET /docket/{bureau_id}/dossier` |
| Rulemaking history, dockets, stakeholders, counsel | Research API (`:8005`) | `GET /rulemaking/{key}/dossier` (`rin:` or `fronly:`) |
| Filer activity, counsel, joint coalitions | Research API (`:8005`) | `GET /filer/{name}/profile` |
| 47 CFR rule amendment chain + current text | Research API (`:8005`) | `GET /rule/{section}/history` (e.g. `73.3572`) |
| Co-filing communities + shared counsel | Research API (`:8005`) | `GET /coalition/{seed}?community_size=40` |
| Extracted stances, recommendations, quotes *(v2)* | Research API (`:8005`) | `GET /docket/{id}/positions`, `/filer/{name}/positions?docket=...`, `/issue/{id}/landscape` |
| Curated cross-docket Topic → mapped Issues/positions *(v2)* | Research API (`:8005`) | `GET /topic/{topic_id}/positions` (e.g. `affiliate-network-relationship`, `mvpd-bargaining-leverage`; includes descendant topics & mapping rationale) |
| Certified spectrum term → filing mention evidence *(v2)* | Research API (`:8005`) | `GET /spectrum/term/{term_id}/filings?since=YYYY-MM-DD&until=YYYY-MM-DD&docket=...&include_metadata=false` (term-generic; expands descendant terms; grouped by docket with verbatim evidence; e.g. `uhf-tv-470-608`, `band-sdars-2320-2345`, `wcs-c-block-2315-2320`) |
| Longitudinal FCC band trajectory & § 2.106 allocations | Research API (`:8005`) | `GET /band/{band_id}/trajectory?since=2016-01-01` (e.g. `sub-1ghz`, `uhf-tv-470-608`) |
| Longitudinal Filer stance & M&A lineage trajectory | Research API (`:8005`) | `GET /filer/{name}/trajectory?docket=...` (follows `SUCCEEDED_BY` + `JOINT_MEMBER` + stance shifts) |
| One-step Graph-Enhanced Vector Search (Qdrant ↔ Neo4j) | Research API (`:8005`) | `POST /search/graphrag` (`{query, collection, top_k, rerank}`) |
| Single-call docket topic census (Qdrant + v2 + band mentions + anchor) | Research API (`:8005`) | `POST /docket/{bureau_id}/topic-census` (`{terms, literal_checks, exclude_terms, max_filings}`) |
| Commission anchor document (NOI/NPRM/PN) text & paragraph search | Research API (`:8005`) | `GET /docket/{bureau_id}/anchor?query=...&start_line=...&end_line=...` |
| Ontology pre-check for ad-hoc read-only Cypher (OBQC) | Research API (`:8005`) | `POST /cypher/validate` (`{cypher}`) — always run before custom Cypher |
| Active Regulatory-Radar daily/periodic digest | CLI (`P3.2`) | `venv/bin/python tools/radar_digest.py --days 7` |
| Full-text / technical concept search (direct) | Qdrant (`:6333`) | `*_trx` collections (`fcc_docs_trx`, `fcc_25_110_trx`, `fcc_26_263_trx`, `fcc_25_168_trx`, `fcc_25_306_trx`, `fcc_25_322_trx`) + GPU host reranker (`:8004`) |
| Custom relational questions | Neo4j (`bolt://127.0.0.1:7687`) | Read-only sessions; validate via `/cypher/validate` first; start from `queries/*.cypher` |

Base URL: `http://127.0.0.1:8005` (`GET /health` verifies Neo4j connectivity).
For MCP clients (Hermes, Claude Code, Cursor, VS Code, or remote collaborators),
all 16 research routes + `/health` plus 4 discovery resources (`ecfs://contract`,
`ecfs://dockets`, `ecfs://taxonomy/spectrum`, `ecfs://taxonomy/topics`) are also
exposed over Streamable HTTP via the read-only MCP sidecar (`:8006`,
`load/mcp_server.py` — see `docs/MCP_SERVER.md`).

**Hermes MCP tool-registration recovery:** If `manage_connections` reports the
`ecfs` MCP connection as `connected` but `mcp__ecfs__*` tools return `not_found`
or unavailable (or `tool_search` misses them), refresh the deferred catalog with
`manage_connections(action="enable", connectors=[{"name": "ecfs", "mcp": true}])`
and verify schemas via `tool_describe`. On the local host, `http://127.0.0.1:8005`
remains available as an immediate fallback if MCP registration stays unavailable.

## 2. Hard guardrails

1. **Strictly read-only.** Never run `CREATE`, `MERGE`, `SET`, `DELETE`, or
   `DETACH DELETE` against Neo4j, and never modify `/mnt/data/_ECFS_/raw/`.
2. **Standard filings only (D74).** Express mass comments have been purged from
   Neo4j and excluded from fetch/load (`W13`). Every `:Filing` node is a
   `kind='standard'` filing by a party with standing.
3. **Production namespaces only.** Query v1 (`Proceeding`, `Filing`, `Filer`,
   `Rulemaking`, `Document`, `RuleSection`, `Statute`, `Bureau`) and v2 (`Issue`,
   `Position`, `Recommendation`, `Argument`). **Ignore** `:FCCDocGraph`,
   `:FCCDocGraphV3`, and any privately archived v3 artifacts unless the owner
   explicitly asks for them.
4. **No hallucinated provenance.** Never invent a `submission_id`, FR citation,
   CFR section, date, or quote. If the warehouse has no record, state that
   explicitly.
5. **Respect member-everywhere semantics (D45).** A party's full footprint is
   solo filings (`FILED_BY`) **plus** joint filings via
   `(party)<-[:JOINT_MEMBER]-(coalition)<-[:FILED_BY]-(f)`. See
   `queries/11-member-everywhere.cypher`.

## 3. Data coverage & known caveats

- **Curated Topic crosswalk (D86, 2026-12-19):** certified `policy_topics` vocabulary (4 topics under `video-market-structure`) and curated `MAPS_TO_TOPIC` edges (`match`, `primary`, `confidence`, `rationale`, `method='curated'`, `review_status='certified'`, reviewer/date/version) cover a priority-docket pilot (5 issues: `25-331:I07`, `25-168:I14`, `25-322:I02/I04/I11`); 247 of 252 pooled Issues remain explicitly unmapped. Use `GET /topic/{topic_id}/positions`; local `Issue` nodes remain docket-scoped evidence anchors and are never merged/deleted.
- **V2 enrichment live for 9 dockets (D85 registry parity, 2026-12-19):** `16-142`, `22-459`, `25-110`, `25-168`, `25-306`, `25-322`, `25-331`, `26-263`, `26-54` — **252** Issues, **42,373** Positions, **83,233** Arguments, **9,777** Recommendations. Detailed per-docket onboarding notes below cover the original five; `docs/DATA_MODEL.md` holds the live counts snapshot and `dockets.yaml` mirrors the enriched set (`W20`).
  - **`25-110` (*PNT*):** **38** Issues, **3,825** Positions, **9,077**
    verbatim-quoted Arguments, and **1,698** canonical Recommendations across
    **265/269** standard party filings (Qdrant `fcc_25_110_trx` = `7,875` points).
  - **`26-263` (*5G Broadcast Television*, XGN/Tyche Petition + `DA-26-1000`):**
    **23** Issues (`source_doc` + `anchor_ref` provenance), **325** Positions
    (`99.4%` valid), **608** Arguments, and **132** Recommendations across
    **29/29** party filings (Qdrant `fcc_26_263_trx` = `473` points).
  - **`25-168` (*5G Broadcast for LPTV*, HC2 Petition + `DA-25-382`):**
    **24** Issues, **365** Positions (`99.2%` valid), **685** Arguments, and
    **126** Recommendations across **50/50** party filings (`3` OCR + `2` DOCX
    salvaged; Qdrant `fcc_25_168_trx` = `713` points).
  - **`25-306` (*Space Modernization*, `FCC-25-69` NPRM):** **35** map-reduce
    Issues, **1,894** Positions (`95.3%` valid), **5,753** Arguments, and
    **1,463** Recommendations across **252/252** party filings (Qdrant
    `fcc_25_306_trx` = `8,437` points).
  - **`25-322` (*Network/Affiliate Public Notice*, `DA-25-961`):** **23**
    Issues, **471** Positions (`95.3%` valid), **1,226** Arguments, and **296**
    Recommendations across **42/42** party filings (Qdrant `fcc_25_322_trx` =
    `972` points).
  - Cross-docket `/filer/{name}/trajectory` rollups span all onboarded
    proceedings (`HC2` `113` pos, `XGN GLOBAL` `112` pos, `NAB` `110` pos,
    `Sinclair` `49` pos, `LPTVBA` `48` pos, `One Ministries` `42` pos, `5GBC`
    `38` pos). Other dockets return empty on v2 endpoints until onboarded via
    `tools/run_docket_pipeline.py`.
  - **Retrieval vector space:** all `*_trx` collections were re-embedded on
    2026-12-14 after the GPU host `stella_server.py` bidirectional-attention fix
    (see `docs/embedding.md` §3B) — dense retrieval and `/search/graphrag`
    depend on that fixed server.
- **Law-firm identity cleaned (P1.1/P1.2):** Blank/junk law-firm noise removed
  (W12), dotted legal suffixes + `PLLC` folded, and 73 verified duplicate/M&A
  firms merged into modern successors (e.g. Dow Lohnes → Cooley LLP), with
  original raw ECFS strings preserved on `REPRESENTED_BY.filer_name_raw`.
- **Standard-filer identity cleaned (P1.3, Tier 1+2 complete):** 14,381 org
  and multi-filing standard `:Filer` nodes verified via Firecrawl (9,280 pages
  captured) and 112 verified duplicate/rebrand/truncation merges applied
  (e.g. Clear Channel/iHeart, NCTA, News Media Alliance, Ion/Paxson, NPR,
  SBC/AT&T, NTCA, Scripps, CTA/CEA). Prolific individual commenters (e.g.
  RF-health filers) still appear in raw filing counts — weight multi-docket
  organizations and represented parties (`REPRESENTED_BY`) accordingly.
- **Certified taxonomy & 47 CFR § 2.106 allocations (P3.A / D75, D87): `51`
  `SpectrumBand`** (`5` macro, `40` Level-2, `6` Level-3 sub-bands/blocks),
  `1,039` Federal/Non-Federal `AllocationSlice`, `29`
  `RadioService`, `955` `AllocationFootnote` (`946` current eCFR + `9` historical
  `fahf.docx`), `77` `RulePart`, `15` `Technology`, and `11`
  `LicensingPhilosophy` nodes are live and pinned by `W14–W16`. Level-3 inline
  children include 470–608 MHz `T-Band`/`512–608` TV sub-bands and Docket
  26-54 SDARS/WCS blocks (`band-sdars-2320-2345`, WCS A/B/C/D blocks).
- **Temporal corporate lineage & FCC agency signals (P3.B / D76):** `11`
  certified `SUCCEEDED_BY` M&A edges (`Sprint→T-Mobile`, `Tribune→Nexstar`,
  `Belo→Gannett→TEGNA`, `DISH→EchoStar`, etc.) plus `1,318` `TOUCHES_BAND` and
  `733` `SIGNALS_PHILOSOPHY` edges carrying verbatim `evidence_span` and
  explicit `review_status` (`certified` vs. `heuristic`).
- **Filing spectrum mention evidence (D88/D89):** `47,830`
  `(:Filing)-[:MENTIONS_SPECTRUM_TERM]->(:SpectrumBand)` edges over 1,617
  filings in all 9 processed dockets (deterministic certified matcher over
  chunks; `numeric_range` / `channel_alias` / `synonym_alias`). Edges carry
  `matched_text`, verbatim `evidence_span`, `chunk_id`, `page`, `confidence`,
  `review_status='heuristic'`, `extractor_version`, and `docket`; the separate
  `metadata_mention` channel (filing/document descriptions) is off by default
  and currently produces no live hits. Query via
  `GET /spectrum/term/{term_id}/filings` (term-generic, expands descendant
  terms, filters `Filing.date_received`, returns filing/evidence grouped by
  docket with coverage notes; unknown term 404). No ULS/holder data and no
  cross-table relative findings.
- **Rule-amendment join trust metadata (W5 resolved D76):** All `438`
  `RuleSection-[:AMENDED_BY]->Document` edges carry `confidence=0.9`,
  `method='ecfr_part_date_exact'`, and `review_status='heuristic'`; all `109`
  ambiguous `(part, date)` joins are recorded explicitly in
  `RuleSection.ambiguous_amendments_json` so ambiguity can be cited honestly.
- **FR ↔ FCC `doc_type` crosswalk (W6 resolved D75):** All `21,101` FR
  `Document` nodes carry dual `fcc_doc_type` (`R&O`, `NPRM`, `FNPRM`, `NOI`,
  `PN`, `MO&O / Recon`, `Procedural`, `Effective Date`, `Correction`,
  `Sunshine`, `Admin Notice`) without altering raw `Document.doc_type`.

## 4. Citation & reporting rules (interactive + daily cron)

- Every filing reference must include **`submission_id`**, **`docket`**,
  **`date_submission`** (UTC), and raw/canonical filer name.
- Every rule or agency-action reference must include **`47 CFR <section>`** or
  Federal Register **`citation`** / **`fr_document_number`**.
- Every quoted claim (from Qdrant chunks or v2 `Argument` nodes) must include
  **`doc_id`**, **`page`**, and **`chunk_id`**.
- Daily cron reports should lead with deltas since the prior run (new standard
  filings in priority dockets, notable filers/counsel, new FR/eCFR actions) and
  flag any `ecfs-research.service` health or `validate_graph.py` failure loudly.
