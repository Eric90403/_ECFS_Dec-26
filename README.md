# ECFS Knowledge Graph & Research Warehouse

Local ETL, enrichment, and warehousing substrate (Neo4j + Qdrant + append-only
raw cache) for the FCC policy and rulemaking universe — built to power a
purpose-built **Hermes research agent** and **automated daily policy reports**.

## Description (Plain-English Explainer)

**What is this project?**
Think of it as a **personal FCC intelligence system and regulatory radar** — built to turn the FCC's public filing system (ECFS), the Federal Register, and Title 47 of the Code of Federal Regulations into a structured, searchable database that tracks *who actually wants what, how their arguments evolve, and how the FCC's policy philosophy is shifting over time.*

Anyone who follows FCC proceedings knows the pain: ECFS works fine as a filing dropbox, but it is terrible for answering real policy questions. Mass form-letter "Express" comments drown out real filings; the same company appears under a dozen different spellings (or under old pre-merger names like Sprint or Tribune); attachments are buried inside scanned PDFs; and while AI chat-bots (GPT or Gemini) have become wonderful resources for quick queries, you can't be certain that you've thrown a net over all of the arguments and positions. This platform takes the guesswork out of the equation. 

This repo automates that work in **three layers**:

1. **A Clean Filing & Rulebook Ledger (Layer 1 — Broad Coverage)**
   - Automatically pulls standard party filings from ECFS (stripping out mass form-letter Express spam completely), docket-less FCC Bureau/EDOCS releases (via `api2.fcc.gov` Bureau RSS, Daily Digest, and ULS `fileNumber` lookup), official Federal Register notices, eCFR rule text, and the FCC's own U.S. Table of Frequency Allocations (§ 2.106).
   - Cleans up messy filer and law-firm names without erasing the original ECFS text, tracks joint industry coalitions separately from solo filings, and maps corporate mergers and rebrands with effective dates (e.g., Sprint → T-Mobile, Tribune → Nexstar, DISH → EchoStar) so you can see both historical and combined footprints.
   - Maps Federal Register labels ("Proposed Rule", "Final Rule") and EDOCS release types into real FCC vocabulary (`NPRM`, `FNPRM`, `NOI`, `R&O`, `MO&O / Recon`, `Public Notice`).
   - Currently tracks **20,514 proceedings**, **76,361 standard filings**, **33,711 filers**, **21,703 official documents** (Federal Register, ECFS staff uploads, and docket-less EDOCS Bureau releases), and **1,039 § 2.106 spectrum allocation slices**.

2. **Concept Search Over Filing Text (Layer 2 — Semantic Retrieval)**
   - Splits filing PDFs and Word docs (including scanned PDFs rescued via OCR) into page-numbered passages and indexes them by meaning — so you can search for ideas like *"non-terrestrial satellite sharing below 1 GHz"* rather than guessing exact keywords.

3. **Issue-by-Issue Stance & Quote Tracking (Layer 3 — Deep Analysis on Priority Dockets)**
   - Reads the FCC's anchor document (the NOI, NPRM, or Petition + Public Notice) to build a structured list of every policy question the Commission asked.
   - Uses an AI pipeline (Mistral 5 Nano, with strict truncation & verbatim-quote validation) to read every party filing on those dockets and extract each filer's **stance** (support, oppose, conditional, mixed), **specific remedy requested**, and **supporting arguments** — with a strict rule that every claim must carry a **verbatim quote, exact filing ID, and page number** (no unsupported AI summaries).
   - Currently deeply analyzed across **13 priority dockets** — including 5G Broadcast / LPTV (`26-263`, `25-168`), NextGen TV / ATSC 3.0 (`16-142`), Quadrennial Review (`22-459`), Nexstar/TEGNA (`25-331`), Network–Affiliate dynamics (`25-322`), PNT (`25-110`), NextNav Lower 900 MHz (`24-240`), 900 MHz Broadband (`24-99`, `17-200`), Space Modernization (`25-306`), 2.3 GHz / Weird Space Stuff (`26-54`), and Mountain Communications § 214 (`25-240`) — producing **455 issues, 17,446 stances, 37,458 page-cited quotes, and 11,338 canonical recommendations**.

**What does it actually produce?**
- **Automated daily radar digests** watching priority dockets and docket-less FCC Bureau releases (`WTB`, `SB`, `OET`, `AU`) for new filings, stance shifts, coalition changes, and FCC actions.
- **Longitudinal tracking** of how a company's position changes across filing stages or mergers, and how the FCC's licensing philosophy (exclusive vs. shared, primary vs. secondary) shifts in a given spectrum band over time.
- **A read-only Research API (`:8005`) and Streamable HTTP MCP Server (`:8006`)** — exposing 19 read-only tools and 4 discovery resources with per-user Bearer token auth, rate limits, and audit logging ([`docs/MCP_SERVER.md`](docs/MCP_SERVER.md)) so AI research assistants (Hermes, Claude Code, Cursor, VS Code) can draft grounded policy briefs with exact filing IDs, page numbers, Federal Register citations, and canonical EDOCS `DA`/`FCC`/`DOC` numbers.

*(Note for friends looking at the GitHub link: this repo contains the software, data rules, curated spectrum/policy vocabularies, and query templates — not the multi-gigabyte database of downloaded filings itself, which runs locally on dedicated hardware.)*

## Architecture at a glance (3 tiers)

1. **Tier 1 — Warehouse (v1, Neo4j + raw cache, 100% of tracked dockets):**
   Proceedings, standard filing metadata (Express mass comments excluded
   end-to-end per D74/W13), filers, law firms, bureaus, and the Federal
   Register / eCFR truth spine (`Rulemaking` → `Document` → `RuleSection` /
   `Statute`). Scales to 100k–1M+ filings; drives daily cron reports and the
   read-only Research API (`:8005`).
2. **Tier 2 — Semantic Retrieval (Qdrant, 100k+ filings):**
   Paragraph/citation-anchored filing chunks embedded on a dedicated GPU host (`*_trx`
   collections; bidirectional-attention stella server — see
   [`docs/embedding.md`](docs/embedding.md) §3B). Full text stays in Qdrant and
   disk caches, never duplicated as graph nodes.
3. **Tier 3 — Structured Policy Enrichment (v2, priority dockets):**
   NOI/NPRM or composite `Petition + Public Notice` question spine (`Issue`,
   `D53`/`D80`) → extracted `Position` (stance), canonical `Recommendation`, and
   verbatim-quoted `Argument` nodes attached directly to v1 `Filing` and `Filer`.
   *(Experimental v3 deep document-graph extraction has been removed from the
   public repo and is kept only in a private archive.)*

**Core principle:** **FR + eCFR are Sources of Truth; the sausage is made at
the FCC.** Raw caches are append-only, fetch is decoupled from load, every
loader is idempotent (`MERGE`), and failures are loud.

## Documentation index

| Doc | Role |
|---|---|
| [`docs/CHECKPOINT.md`](docs/CHECKPOINT.md) | **Start here** — current state on `master`, verified baseline, active handoff |
| [`docs/NORTH_STAR.md`](docs/NORTH_STAR.md) | Active Regulatory Radar North Star brief (Taxonomy, Ontology & Knowledge Graph Axes 1–3) |
| [`docs/HERMES_AGENT_CONTRACT.md`](docs/HERMES_AGENT_CONTRACT.md) | Read-only consumption contract & citation rules for Hermes research agents and daily cron reports |
| [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md) | Read-only Streamable HTTP MCP sidecar (`:8006`), auth/rate-limit model, token CLI & client configs |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Prioritized engineering roadmap (P1 identity, P2 v2 enrichment, P3.A–C North Star Radar, P4 surgical v3) |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System map, fetch/ETL discipline, services & timers, validation gates, recovery |
| [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) | Node/edge ontology, keying & normalization specs, live counts snapshot, known caveats |
| [`docs/IDENTITY_EVIDENCE_MODEL.md`](docs/IDENTITY_EVIDENCE_MODEL.md) | ECFS identity failure classes, normalizer evidence, temporal lineage (§5.4) |
| [`docs/PLAN_TOPIC_CROSSWALK_AND_BAND_MENTIONS.md`](docs/PLAN_TOPIC_CROSSWALK_AND_BAND_MENTIONS.md) | Locked plan (D85) — curated Topic crosswalk (Issue #1) + certified spectrum band/block mention evidence |
| [`docs/embedding.md`](docs/embedding.md) | Qdrant collections, GPU-host embedding/reranking topology & bidirectional-attention fix (§3B) |
| [`docs/PROGRESS.md`](docs/PROGRESS.md) | Historical implementation ledger (tasks 0–12 + D1–D91 milestones) |
| [`NOTES.md`](NOTES.md) | Append-only decision log (`D1`–`D91`) |
| [`dockets.yaml`](dockets.yaml) | Declarative registry of daily-synced and V2-enriched dockets (`D80`) |
| [`taxonomy/`](taxonomy/) | Certified cross-docket YAML taxonomy (`fr_doc_types`, `spectrum_bands`, `services_technologies`, `licensing_philosophy`, `corporate_lineage`, `policy_topics`, `issue_topic_map`) |
| [`queries/`](queries/) | 20 saved Cypher queries (v1 metadata, v2 positions/issues/Topic crosswalk, spectrum term filings, longitudinal Filer & FCC band trajectories) |

## Repository & storage layout

| Path | Contents |
|---|---|
| `lib/` | Core libraries: `config`, `fetch`, `edocs`, `graph`, `normalize`, `er`, `secrets`, `text_hash`, `llm`, `extract_schema`, `candidates`, `cluster`, `windowed`, `taxonomy`, `topics`, `spectrum_match`, `registry`, `rf_health_filter`, `obqc`, `brave_search`, `anchor_docs`, `manifest`, `pipeline_state`, `mcp_auth` |
| `taxonomy/` | Human- & Hermes-governed certified YAML vocabularies + `REVIEW_PROTOCOL.md` |
| `fetch/` | Resumable ECFS/EDOCS/FR/eCFR workers (incl. `fetch_edocs.py` & `fetch_ecfr_allocations.py`) + `etl_daily.sh` / `etl_weekly.sh` |
| `load/` | Idempotent Neo4j loaders (incl. `load_edocs.py`, `load_taxonomy.py`, `load_topics.py`, `load_band_mentions.py`, `load_lineage.py`, `load_agency_signals.py`, `load_enrichment.py`) + read-only FastAPI `research_api.py` (`:8005`) + Streamable HTTP MCP sidecar `mcp_server.py` (`:8006`) + `backup_db.sh` |
| `tools/` | End-to-end orchestrator (`run_docket_pipeline.py`), bulk re-enrichment (`reenrich_dockets.py`) & truncation healer (`heal_truncated_windows.py`), validation (`validate_graph.py`), § 2.106 DOCX parser (`parse_allocation_docs.py`), radar digest (`radar_digest.py`), MCP token CLI (`mcp_tokens.py`), salvage (`ocr_salvage.py`, `docx_salvage.py`), pilot sampler (`select_pilot_sids.py`), ER/identity, and v2 chunk/index/extract/eval tooling |
| `tests/` | Automated test suite (`362` offline unit/regression tests + `13` live `:8005`/`:8006` smoke tests + loader idempotency suite) |
| `/mnt/data/_ECFS_/` | Separate data volume (`ECFS_DATA_ROOT`): `raw/` (append-only, incl. `edocs/`, `allocations/` & `ecfr_allocations/`), `chunks/`, `neo4j/`, `backups/`, `logs/`, `enrichment/`, `identity/`, `gold/` |

## Services & schedules

| Unit | Port / schedule | Role |
|---|---|---|
| `neo4j-ecfs.service` | `127.0.0.1:7474/7687` | Neo4j 5.26 Community + GDS 2.20 |
| `ecfs-research.service` | `127.0.0.1:8005` | Read-only Research API (18 research routes + `/health`, incl. EDOCS lookup, OBQC, trajectories, topic census & GraphRAG) |
| `ecfs-mcp.service` | `127.0.0.1:8006` | Read-only Streamable HTTP MCP sidecar (19 tools, 4 resources, Bearer auth & audit log; see [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md)) |
| `ecfs-etl-daily.timer` | `05:30` daily | Resumable filings walk + FR sync + `load_filings` + EDOCS Bureau RSS/Daily Digest sync & load (`D91`) + `validate_graph.py` |
| `ecfs-radar-daily.timer` | `06:30` daily | Daily regulatory-radar digest (`tools/radar_daily.sh` → `/mnt/data/_ECFS_/reports/`, D81/D91) |
| `ecfs-etl-weekly.timer` | `Mon 04:30` | Proceedings refresh + eCFR sync + truth-spine reload |
| `ecfs-backup.timer` | `03:30` daily | `neo4j-admin database dump` (keep 14) |

## Quickstart & verification

```bash
# Optional local environment (Python 3.10+; install system tools curl, pdftotext, pandoc)
python -m venv venv
venv/bin/pip install -r requirements.txt

# Offline unit tests (no Neo4j or network required)
venv/bin/python -m pytest -q --ignore=tests/test_loaders.py --ignore=tests/test_service.py --ignore=tests/test_mcp_service.py

# Live Research API (:8005) and MCP sidecar (:8006) smoke tests
venv/bin/python -m pytest tests/test_service.py tests/test_mcp_service.py -q

# Live Neo4j graph invariants (24 checks: W1–W23)
venv/bin/python tools/validate_graph.py

# Sync docket-less FCC Bureau/EDOCS releases (Bureau RSS + Daily Digest + ULS fileNumber lookup)
venv/bin/python fetch/fetch_edocs.py --daily
venv/bin/python load/load_edocs.py

# Active Regulatory-Radar Digest (P3.2 / D91)
venv/bin/python tools/radar_digest.py --days 7

# Onboard a new docket (pauses at human review gates by default; add --auto for zero-pause end-to-end)
venv/bin/python tools/run_docket_pipeline.py <docket> --enroll
venv/bin/python tools/run_docket_pipeline.py <docket> --enroll --auto

# Autonomous delta sync for already-onboarded dockets (ECFS monitor)
venv/bin/python tools/run_docket_pipeline.py <docket> --incremental

# Re-enrich existing dockets (OpenRouter mistralai/mistral-5-nano default, or --backend local for :8011 vLLM)
./tools/reenrich_dockets.py --dockets <docket>

# Refresh live node/edge counts in docs/DATA_MODEL.md
venv/bin/python tools/sync_doc_counts.py
```

Secrets (`NEO4J_PASSWORD`, `ECFS_API_KEY`, `BEDROCK_API_KEY`, plus lazy-resolved
`brave_api`, `firecrawl`, and `openrouter/hermes`) live in `pass` (`lib/secrets.py` / `lib/brave_search.py`),
never in `.env`. Before modifying any ECFS fetcher, read `NOTES.md` D1, D5, D25,
and D26 (Akamai headers, date-filter syntax, pacing, and watermark walk).

Non-secret endpoint/path overrides (`ECFS_LLM_URL`, `ECFS_EMBED_URL`,
`ECFS_RERANK_URL`, `ECFS_QDRANT_URL`, etc.) are documented in `.env.example`;
defaults point at localhost.

## License

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](LICENSE)

**MIT + No Capture License (`MITNC-1.1`)** (`SPDX-License-Identifier: LicenseRef-MITNC-1.1`, source-available) — see [`LICENSE`](LICENSE).
