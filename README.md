# ECFS Knowledge Graph & Research Warehouse

Local ETL, enrichment, and warehousing substrate (Neo4j + Qdrant + append-only
raw cache) for the FCC policy and rulemaking universe — built to power a
purpose-built **Hermes research agent** and **automated daily policy reports**.

## Architecture at a glance (3 tiers)

1. **Tier 1 — Warehouse (v1, Neo4j + raw cache, 100% of tracked dockets):**
   Proceedings, standard filing metadata (Express mass comments excluded
   end-to-end per D74/W13), filers, law firms, bureaus, and the Federal
   Register / eCFR truth spine (`Rulemaking` → `Document` → `RuleSection` /
   `Statute`). Scales to 100k–1M+ filings; drives daily cron reports and the
   read-only Research API (`:8005`).
2. **Tier 2 — Semantic Retrieval (Qdrant, 100k+ filings):**
   Paragraph/citation-anchored filing chunks embedded on TRX50 GPU (`*_trx`
   collections; bidirectional-attention stella server — see
   [`docs/embedding.md`](docs/embedding.md) §3B). Full text stays in Qdrant and
   disk caches, never duplicated as graph nodes.
3. **Tier 3 — Structured Policy Enrichment (v2, priority dockets):**
   NOI/NPRM or composite `Petition + Public Notice` question spine (`Issue`,
   `D53`/`D80`) → extracted `Position` (stance), canonical `Recommendation`, and
   verbatim-quoted `Argument` nodes attached directly to v1 `Filing` and `Filer`.
   *(Experimental v3 deep document-graph extraction is preserved in
   [`archive/v3/`](archive/v3/README.md) for future surgical revival.)*

**Core principle:** **FR + eCFR are Sources of Truth; the sausage is made at
the FCC.** Raw caches are append-only, fetch is decoupled from load, every
loader is idempotent (`MERGE`), and failures are loud.

## Documentation index

| Doc | Role |
|---|---|
| [`docs/CHECKPOINT.md`](docs/CHECKPOINT.md) | **Start here** — current state on `master`, verified baseline, active handoff |
| [`docs/NORTH_STAR.md`](docs/NORTH_STAR.md) | Active Regulatory Radar North Star brief (Taxonomy, Ontology & Knowledge Graph Axes 1–3) |
| [`docs/HERMES_AGENT_CONTRACT.md`](docs/HERMES_AGENT_CONTRACT.md) | Read-only consumption contract & citation rules for Hermes research agents and daily cron reports |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Prioritized engineering roadmap (P1 identity, P2 v2 enrichment, P3.A–C North Star Radar, P4 surgical v3) |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System map, fetch/ETL discipline, services & timers, validation gates, recovery |
| [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) | Node/edge ontology, keying & normalization specs, live counts snapshot, known caveats |
| [`docs/IDENTITY_EVIDENCE_MODEL.md`](docs/IDENTITY_EVIDENCE_MODEL.md) | ECFS identity failure classes, normalizer evidence, temporal lineage (§5.4) |
| [`docs/PLAN_TOPIC_CROSSWALK_AND_BAND_MENTIONS.md`](docs/PLAN_TOPIC_CROSSWALK_AND_BAND_MENTIONS.md) | Locked plan (D85) — curated Topic crosswalk (Issue #1) + certified spectrum band/block mention evidence |
| [`docs/embedding.md`](docs/embedding.md) | Qdrant collections, TRX50 GPU embedding/reranking topology & bidirectional-attention fix (§3B) |
| [`docs/PROGRESS.md`](docs/PROGRESS.md) | Historical implementation ledger (tasks 0–12 + D1–D83 milestones) |
| [`NOTES.md`](NOTES.md) | Append-only decision log (`D1`–`D83`) |
| [`dockets.yaml`](dockets.yaml) | Declarative registry of daily-synced and V2-enriched dockets (`D80`) |
| [`taxonomy/`](taxonomy/) | Certified v1.0 cross-docket YAML taxonomy (`fr_doc_types`, `spectrum_bands`, `services_technologies`, `licensing_philosophy`, `corporate_lineage`) |
| [`queries/`](queries/) | 20 saved Cypher queries (v1 metadata, v2 positions/issues/Topic crosswalk, spectrum term filings, longitudinal Filer & FCC band trajectories) |
| [`archive/v3/README.md`](archive/v3/README.md) | Archived v3 deep-graph pipeline, `sandbox/`, and revival notes |

## Repository & storage layout

| Path | Contents |
|---|---|
| `lib/` | Core libraries: `config`, `fetch`, `graph`, `normalize`, `er`, `secrets`, `text_hash`, `llm`, `extract_schema`, `candidates`, `cluster`, `windowed`, `taxonomy`, `obqc`, `brave_search`, `anchor_docs`, `manifest`, `pipeline_state` |
| `taxonomy/` | Human- & Hermes-governed certified YAML vocabularies + `REVIEW_PROTOCOL.md` |
| `fetch/` | Resumable ECFS/FR/eCFR workers (incl. `fetch_ecfr_allocations.py`) + `etl_daily.sh` / `etl_weekly.sh` |
| `load/` | Idempotent Neo4j loaders (incl. `load_taxonomy.py`, `load_topics.py`, `load_band_mentions.py`, `load_lineage.py`, `load_agency_signals.py`, `load_enrichment.py`) + read-only FastAPI `research_api.py` (`:8005`) + `backup_db.sh` |
| `tools/` | End-to-end orchestrator (`run_docket_pipeline.py`), validation (`validate_graph.py`), § 2.106 DOCX parser (`parse_allocation_docs.py`), radar digest (`radar_digest.py`), salvage (`ocr_salvage.py`, `docx_salvage.py`), pilot sampler (`select_pilot_sids.py`), ER/identity, and v2 chunk/index/extract/eval tooling |
| `tests/` | Automated test suite (`252` offline unit/regression tests + live `:8005` & loader suites) |
| `archive/v3/` | Quarantined v3 deep-graph pipeline, early `load_doc_graph.py`, `sandbox/`, and triage reports |
| `/mnt/data/_ECFS_/` | Separate data volume: `raw/` (append-only, incl. `allocations/` & `ecfr_allocations/`), `chunks/`, `neo4j/`, `backups/`, `logs/`, `enrichment/`, `identity/`, `gold/` |

## Services & schedules

| Unit | Port / schedule | Role |
|---|---|---|
| `neo4j-ecfs.service` | `127.0.0.1:7474/7687` | Neo4j 5.26 Community + GDS 2.20 |
| `ecfs-research.service` | `127.0.0.1:8005` | Read-only Research API (12 endpoints incl. OBQC, trajectories & GraphRAG) |
| `ecfs-etl-daily.timer` | `05:30` daily | Resumable filings walk + FR sync + load + `validate_graph.py` |
| `ecfs-radar-daily.timer` | `06:30` daily | Daily regulatory-radar digest (`tools/radar_daily.sh` → `/mnt/data/_ECFS_/reports/`, D81) |
| `ecfs-etl-weekly.timer` | `Mon 04:30` | Proceedings refresh + eCFR sync + truth-spine reload |
| `ecfs-backup.timer` | `03:30` daily | `neo4j-admin database dump` (keep 14) |

## Quickstart & verification

```bash
# Offline unit tests (no Neo4j or network required)
venv/bin/python -m pytest -q --ignore=tests/test_loaders.py --ignore=tests/test_service.py

# Live Research API smoke tests (:8005)
venv/bin/python -m pytest tests/test_service.py -q

# Live Neo4j graph invariants (20 checks: W1–W19)
venv/bin/python tools/validate_graph.py

# Active Regulatory-Radar Digest (P3.2)
venv/bin/python tools/radar_digest.py --days 7

# Onboard a new docket (pauses at human review gates by default; add --auto for zero-pause end-to-end)
venv/bin/python tools/run_docket_pipeline.py <docket> --enroll
venv/bin/python tools/run_docket_pipeline.py <docket> --enroll --auto

# Autonomous delta sync for already-onboarded dockets (ECFS monitor)
venv/bin/python tools/run_docket_pipeline.py <docket> --incremental

# Refresh live node/edge counts in docs/DATA_MODEL.md
venv/bin/python tools/sync_doc_counts.py
```

Secrets (`NEO4J_PASSWORD`, `ECFS_API_KEY`, `BEDROCK_API_KEY`, plus lazy-resolved
`brave_api` and `firecrawl`) live in `pass` (`lib/secrets.py` / `lib/brave_search.py`),
never in `.env`. Before modifying any ECFS fetcher, read `NOTES.md` D1, D5, D25,
and D26 (Akamai headers, date-filter syntax, pacing, and watermark walk).
