# Hermes Research Agent Contract (Draft)

Status: **draft** (pre-P1/P2; refactor once Filer/Law-Firm identity cleanup and
v2 `25-110` enrichment load are complete).

This document is the read-only consumption contract for Hermes research agents
and automated daily cron reports querying the ECFS warehouse. For schema and
system internals, see `DATA_MODEL.md` and `ARCHITECTURE.md` (do not duplicate
them here).

---

## 1. Access surfaces & routing (prefer top to bottom)

| Need | Surface | Endpoint / Path |
|---|---|---|
| Docket overview, top filers, docs, rulemakings | Research API (`:8005`) | `GET /docket/{bureau_id}/dossier` |
| Rulemaking history, dockets, stakeholders, counsel | Research API (`:8005`) | `GET /rulemaking/{key}/dossier` (`rin:` or `fronly:`) |
| Filer activity, counsel, joint coalitions | Research API (`:8005`) | `GET /filer/{name}/profile` |
| 47 CFR rule amendment chain + current text | Research API (`:8005`) | `GET /rule/{section}/history` (e.g. `73.3572`) |
| Co-filing communities + shared counsel | Research API (`:8005`) | `GET /coalition/{seed}?community_size=40` |
| Extracted stances, recommendations, quotes *(v2)* | Research API (`:8005`) | `GET /docket/{id}/positions`, `/filer/{name}/positions`, `/issue/{id}/landscape` |
| Full-text / technical concept search | Qdrant (`:6333`) | `*_trx` collections (e.g. `fcc_25_110_trx`, `fcc_docs_trx`) + TRX50 reranker (`:8004`) |
| Custom relational questions | Neo4j (`bolt://127.0.0.1:7687`) | Read-only sessions; start from `queries/*.cypher` |

Base URL: `http://127.0.0.1:8005` (`GET /health` verifies Neo4j connectivity).

## 2. Hard guardrails

1. **Strictly read-only.** Never run `CREATE`, `MERGE`, `SET`, `DELETE`, or
   `DETACH DELETE` against Neo4j, and never modify `/mnt/data/_ECFS_/raw/`.
2. **Standard filings by default (D36).** Always filter `Filing {kind:'standard'}`
   for party/stakeholder analysis. Mass comments (`kind:'express'`) are surfaced
   only as `Campaign` aggregates or when explicitly requested.
3. **Production namespaces only.** Query v1 (`Proceeding`, `Filing`, `Filer`,
   `Rulemaking`, `Document`, `RuleSection`, `Statute`, `Bureau`) and v2 (`Issue`,
   `Position`, `Recommendation`, `Argument`). **Ignore** `:FCCDocGraph`,
   `:FCCDocGraphV3`, and everything under `archive/v3/` unless the owner
   explicitly asks for archived v3 `25-110` artifacts.
4. **No hallucinated provenance.** Never invent a `submission_id`, FR citation,
   CFR section, date, or quote. If the warehouse has no record, state that
   explicitly.
5. **Respect member-everywhere semantics (D45).** A party's full footprint is
   solo filings (`FILED_BY`) **plus** joint filings via
   `(party)<-[:JOINT_MEMBER]-(coalition)<-[:FILED_BY]-(f)`. See
   `queries/11-member-everywhere.cypher`.

## 3. Current data caveats (pre-P1/P2)

- **V2 enrichment not yet loaded in Neo4j:** `/docket/{id}/positions`,
  `/filer/{name}/positions`, and `/issue/{id}/landscape` return empty until P2
  loads `25-110`.
- **Filer & law-firm identity cleanup in progress (W12):** `research_api.py`
  filters blank `norm_key=''` law firms, but some ECFS address/fragment noise
  and unmerged firm renames remain until P1 finishes.
- **Heuristic rule-amendment join (W5):** `RuleSection-[:AMENDED_BY]->Document`
  joins on `(part, publication_date)`; 109 ambiguous cases were skipped rather
  than guessed.
- **FR vs. FCC `doc_type` vocabulary (W6):** Federal Register documents use FR
  types (`Proposed Rule`, `Rule`, `Notice`), not FCC titles (`NPRM`, `R&O`).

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
