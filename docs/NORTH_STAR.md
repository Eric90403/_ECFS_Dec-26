# ECFS Knowledge Graph — Taxonomy, Ontology & Knowledge Graph Best Practices (North Star Brief)

**Date:** 2026-12-13  
**Status:** **IMPLEMENTED & LIVE ON `master` (`D75`–`D91`, 2026-12-26)** — Axes 1–3 (`P3.A` certified taxonomy & `47 CFR § 2.106` slices + W6 crosswalk; `P3.B` W5 trust metadata + corporate lineage + agency band/philosophy signals; `P3.C` OBQC + `:8005` trajectories & GraphRAG + `:8006` MCP sidecar + `radar_digest.py`; Topic crosswalk & spectrum mention evidence; docket-less FCC Bureau/EDOCS ingestion `D91` on `:8005`/`:8006`; full Mistral 5 Nano V2 enrichment across **13 dockets** via `tools/run_docket_pipeline.py`) are live and pinned by `24/24` invariants in `tools/validate_graph.py`. See `docs/CHECKPOINT.md` for current counts; architectural brief preserved below.  
**Audience:** Owner (Eric) & coding agent  

---

## 1. North Star: An Active Regulatory Radar

The core mission of this project is **not** to build a passive archive of FCC filings. It is to build an **active regulatory radar** that detects strategic shifts in spectrum policy, licensing philosophy, and industry alignment early—grounded strictly in primary-source filings, FCC orders, Federal Register notices, and 47 CFR rules.

### What the system must be able to detect and answer
1. **Subtle shifts in FCC licensing philosophy by band and service:**
   - Moving between **shared / unlicensed use** and **privately / exclusively licensed** frameworks.
   - Shifting a service's status between **Primary** and **Secondary** allocation, or changing interference-protection assumptions.
   - **Benchmark North Star query:**
     > *"How has the FCC's stance on sub-1 GHz bands changed over the past decade?"*
     >
     > A strong answer should surface longitudinal primary-source evidence showing how the FCC has increasingly valued **LEO** and **MSS** spectrum allocations as network architecture evolves toward **Non-Terrestrial Networks (NTNs)**—linking across dockets, bands, and agency orders over time.
2. **Strategic Filer stance shifts and coalition realignments:**
   - **Filers—not law firms—are the strategic center of gravity.** Companies embed internal regulatory affairs and policy teams directly inside spectrum strategy and network strategy. Outside law firms help craft arguments and represent parties, so counsel (`REPRESENTED_BY`) is useful supporting context, **not** the gravitational center of the graph.
   - The high-value signal is detecting **when a Filer flips or softens its stance on an issue** (e.g., between an NOI/NPRM and an FNPRM, or across related dockets), when a Filer enters or exits a coalition, or when previously opposed parties begin converging on the same technical or licensing remedy.

Every taxonomy, ontology, and knowledge graph design choice below should be evaluated against whether it moves us closer to answering these questions reliably and audibly.

---

## 2. Context Check: Where NVIDIA Auto-Ontology Fits (and Doesn't)

**NVIDIA Auto-Ontology** (part of NVIDIA's Agent Knowledge Foundation) is an open-source framework for building a **metadata-driven semantic layer over relational databases**. It inspects database schemas, column profiles, and SQL query history, then drafts a shared map of business terms, synonyms, table joins, and approved SQL metric formulas so AI agents can write accurate queries without guessing.

- **What it confirms:** Even NVIDIA explicitly notes that the *"Auto"* only covers the first draft—human domain experts must still edit and **certify** business logic that schemas do not capture.
- **Why our problem is different:** ECFS is not a clean corporate SQL warehouse with foreign keys. It is a public filing log with **no filer IDs**, combined with unstructured PDFs, Federal Register records, and 47 CFR statutory/rule text.
- **What we should borrow from it:** Explicit **certification status** (distinguishing verified facts from heuristic or unreviewed drafts), **lineage back to source**, and **serving governed definitions to agents through deterministic tools**.

---

## 3. How the Three Axes Fit Together

Using Neo4j's framework and standard knowledge-engineering practice:

- **Taxonomy** = the **controlled vocabulary and groupings** (what categories exist, how they nest, and which synonyms resolve to one official term).
- **Ontology** = the **rulebook of meaning** (what kinds of things exist, how they are allowed to connect, how time works, and what counts as valid).
- **Knowledge Graph** = the **live, connected database of real facts** built from those rules, tied to verbatim source evidence and exposed to agents through reliable retrieval tools.

Below is how best practice across **Neo4j** (*Going Meta*, `graphrag.com`, *Contextual Organizational Knowledge*), **Juan Sequeda & Dean Allemang** (data.world), **Heather Hedden** (*The Accidental Taxonomist*, ISO 25964), and **Zep/Graphiti** (temporal knowledge graphs) maps onto our current build.

---

## 4. Axis 1 — Taxonomy (Controlled Vocabularies, Synonyms & Hierarchies)

### Best-practice principles
- **Synonyms and definitions matter more to AI than deep trees.** Heather Hedden emphasizes that for RAG and agentic search, a taxonomy's biggest leverage is explicit **preferred terms + alternative labels (synonyms)**, plain-English definitions, and simple broader/narrower links that expand or narrow queries cleanly.
- **Keep hierarchies shallow (≤3 levels deep).** Neo4j's *Going Meta* ontology guidance caps hierarchy depth at three levels. Deep trees are brittle and hurt extraction accuracy; extra specificity belongs in examples or annotations, not deeper branches.
- **AI drafts; humans govern.** Let LLMs propose candidate terms from filings, but never let an automated pipeline silently invent or mutate core regulatory categories.

### What ECFS already gets right
- **Owner-reviewed NOI issue spine (`25-110`):** 38 `Issue` nodes anchored to NOI paragraphs (`noi_para`) and verbatim quotes, reviewed by the owner before extraction.
- **Controlled stance and argument vocabularies:** Fixed enums (`support / oppose / conditional / mixed / neutral / unclear`) and typed `arg_type` values prevent label sprawl.
- **Audited party alias discipline:** `aliases.csv`, pinned `normalize_name()`, and Firecrawl-backed merges (112 standard filers, 73 law firms) maintain preferred canonical names while preserving raw ECFS strings on edges (`filer_name_raw`).

### Best-practice upgrades to build next
1. **Crosswalk mismatched government document vocabularies (open `W6`):** Federal Register uses `Proposed Rule / Rule / Notice`, while FCC practice uses `NPRM / FNPRM / NOI / R&O / PN`. Don't overwrite the source field—add an explicit **vocabulary mapping / synonym ring** so an agent searching for "NPRMs" or "R&Os" matches FR documents deterministically.
2. **A shallow (≤3-level), cross-docket regulatory taxonomy wired to our North Star:** Today `Issue` nodes are docket-scoped (`25-110:I01`), while `Technology`, `SpectrumBand`, and `Experiment` sit at `0`. To answer longitudinal queries like *"sub-1 GHz bands over the past decade"*, introduce a compact, human-curated taxonomy covering three facets:
   - **Spectrum Bands & Rollups:** specific bands (`600 MHz`, `700 MHz`, `800 MHz`, `902–928 MHz`, `L-band`, `C-band`, etc.) grouped under clean parent buckets (`Sub-1 GHz`, `Lower Mid-Band`, `Upper Mid-Band`, `mmWave`) with explicit MHz bounds so range queries roll up automatically.
   - **Services & Technologies:** controlled preferred terms + synonyms (e.g., `NTN` / `Non-Terrestrial Networks` linked to `LEO`, `MSS`, `D2D / SCS`; plus `Terrestrial Mobile`, `PNT`, `Unlicensed / Wi-Fi`, `Broadcast / ATSC 3.0`).
   - **Licensing & Allocation Philosophy:** controlled policy tags that directly capture FCC shifts—`Exclusive / Private License`, `Shared Use`, `Unlicensed`, `Primary Allocation`, `Secondary Allocation`, `Dynamic Spectrum Sharing`, `Interference Protection Standard`.
3. **Plain-English scope notes on every taxonomy term and `Issue`:** Include a one-sentence definition and a "does *not* include" boundary note. Both Hedden and Neo4j show this substantially reduces LLM tagging drift.

---

## 5. Axis 2 — Ontology (Entities, Relationships, Rules & Time)

### Best-practice principles
- **Lead with competency questions; stay minimal.** Neo4j's core rule: never add a node label or relationship that cannot be traced directly to a real analyst question and real data.
- **Plain-English schema + hard post-validation beats heavyweight formal logic.** Neo4j's *Going Meta* evaluations showed plain-English schema descriptions perform as well as or better than formal OWL/Turtle for LLM extraction. Reliability comes from **deterministic structural validation afterward** (schema constraints + Cypher validation reports flagging every violation).
- **Treat time as a first-class rule (bi-temporal modeling).** Following Zep/Graphiti and Sequeda/Allemang, track **when a fact or relationship was true in the real world** separately from **when our system ingested it**. When corporate structure, allocations, or stances change, **supersede with effective dates** rather than overwriting history or baking mergers into mashed-up names.
- **Make trust and certification explicit.** Agents must be able to distinguish primary-source facts from heuristic joins and unreviewed AI extractions.

### What ECFS already gets right
- **Clean, standard-only domain core:** Express mass comments purged end-to-end (`D74`); clear separation between `Proceeding`, `Rulemaking`, `Document`, `RuleSection`, `Statute`, `Filer`, `Bureau`, and v2 policy nodes (`Issue`, `Position`, `Recommendation`, `Argument`).
- **Automated structural enforcement:** `tools/validate_graph.py` enforces **14 hard invariants** nightly (no blank law firms, no staff pseudo-filers, no orphan arguments without verbatim quote/page/chunk). This implements Neo4j's SHACL-to-Cypher validation best practice in production.
- **Asymmetric coalition modeling (`JOINT_MEMBER`):** Captures that a joint filing rolls up to each member Filer's footprint without polluting a coalition with members' solo filings—exact domain logic generic tools cannot infer.
- **Separation of retrieval candidates from asserted positions:** `DISCUSSES` (vector match) is strictly separated from `HAS_POSITION` (extracted stance).

### Best-practice upgrades to build next
1. **Center the policy ontology on Filers *and* FCC Agency Actions over time:**
   - **Filer stance history:** Ensure every `Position` is cleanly date-anchored to its filing's `date_submission` and docket stage (NOI, NPRM, Comments, Reply, Ex Parte, FNPRM) so querying *"when did Filer X flip or soften its stance on Topic Y?"* is a single deterministic traversal.
   - **FCC licensing-philosophy baseline:** Today v2 models *Filer* positions (`Filing -> Position`), while FCC agency documents (`Document` / `Rulemaking` / `RuleSection`) carry metadata and rule text without structured licensing-philosophy assertions. To answer *"How has the FCC's stance on sub-1 GHz bands changed?"*, model lightweight, provenance-backed **Agency Policy / Allocation Signals** on FCC actions (NOI, NPRM, FNPRM, R&O) linking `Document -> SpectrumBand / Service / LicensingPhilosophy` with `effective_date` and verbatim quotes.
   - **Right-size Law Firms:** Keep `REPRESENTED_BY` clean and accurate for counsel context, but treat `Filer` (corporate/industry strategy) and `Document/Rulemaking` (FCC policy trajectory) as the primary analytical hubs.
2. **Temporal corporate lineage (`docs/IDENTITY_EVIDENCE_MODEL.md` §5.4):** Add dated lineage edges—`FORMERLY_KNOWN_AS` and `SUCCEEDED_BY` with `effective_date` and `evidence_url`—so the graph supports both modern rollups (*"T-Mobile's total footprint"*) and point-in-time history (*"what Sprint argued in 2015"*).
3. **Explicit trust/certification metadata on all derived links:** Implement the evidence ladder (`ecfs_exact_in_docket` → `web_registry` → `asserted_human`) and close `W5` (`AMENDED_BY` heuristic joins) by tagging every inferred edge with `confidence`, `method`, and `review_status` (`certified` / `heuristic` / `unreviewed`). This lets agents cite certainty honestly—or say *"the record is ambiguous"*—instead of over-claiming (a key accuracy driver in Sequeda & Allemang's benchmarks).
4. **Single canonical identity space before any v3 revival (`P4`):** Any future surgical revival of the privately archived v3 pipeline must resolve party mentions directly into v1 `:Filer`, never into a second disconnected entity namespace.

---

## 6. Axis 3 — Knowledge Graph (Architecture, Provenance & Agent Access)

### Best-practice principles
- **Split the Lexical Graph (chunks/vectors) from the Domain Graph (structured facts).** Neo4j's `graphrag.com` canonical pattern: keep dense text and embeddings for semantic discovery and verbatim grounding; keep the graph lean, typed, and relational for multi-hop reasoning, longitudinal tracking, and aggregation—linked by stable IDs (`doc_id`, `page`, `chunk_id`).
- **"Let agents think; let deterministic tools act."** Expose curated, parameterized graph endpoints (`Cypher Templates`) as the primary agent interface instead of letting agents improvise free-form Cypher. When ad-hoc queries are needed, validate them against the ontology first.
- **Provenance on every extracted node and edge.** Every AI-extracted claim must link back to exact document, page, chunk, verbatim quote, extractor model, and version so batches can be audited and re-run cleanly.

### What ECFS already gets right
- **Hybrid Neo4j + Qdrant (`*_trx`) split:** Neo4j stays lean and structured while Qdrant + reranker handles full-text semantic search, linked by `doc_id` and `chunk_id`. We already rejected v3's mistake of materializing every paragraph and one-off quantity as a Neo4j node.
- **Tool-first agent contract:** The read-only Research API (`:8005`) plus `docs/HERMES_AGENT_CONTRACT.md` already enforces curated tools first, read-only Cypher second, and strict citation rules.
- **Quote-first, anti-hallucination extraction (`extract-v4`):** Mandatory verbatim conclusion spans, verbatim evidence spans, page provenance, and circular-evidence validation (`D70`).

### Best-practice upgrades to build next
1. **Ontology-checked Cypher validator (Sequeda & Allemang's OBQC pattern):** For custom agent Cypher queries (when `:8005` endpoints don't cover a question), add a lightweight pre-execution check against `DATA_MODEL.md` that validates node labels, relationship types/directions, and property names—returning a concrete repair hint instead of letting Neo4j silently return 0 rows on a mistyped label or edge.
2. **One-step Graph-Enhanced Vector Search (Qdrant ↔ Neo4j bridge):** Add a combined Research API endpoint that runs semantic search in Qdrant (e.g., *"sub-1 GHz LEO/MSS primary vs secondary allocation"*) and immediately traverses Neo4j to attach canonical `Filer` identity, `Proceeding`, `Rulemaking`, `Date`, `SpectrumBand`, and prior `Position` history in one structured response.
3. **Active regulatory-radar change detection (for `P3.2` daily/periodic digests):** Build deterministic delta queries over the graph to surface:
   - **Filer stance shifts:** a Filer changing stance on the same `Issue` or policy theme across filing stages (e.g., NPRM → FNPRM) or across dockets.
   - **Coalition realignments:** new Filers entering or leaving a coalition (`JOINT_MEMBER` / co-filing GDS communities), or unusual convergence between historic rivals.
   - **FCC licensing-philosophy drift:** new FCC `Document` / `Rulemaking` / `RuleSection` actions introducing shared vs. exclusive licensing language, Primary vs. Secondary allocation changes, or new service entrants (e.g., LEO / MSS / NTN) in a tracked spectrum band.

---

## 7. Priority Roadmap — The 3 Highest-Leverage Moves From Today

Our foundation is already stronger than most production AI graph builds (clean entity resolution with raw provenance preserved, 14/14 automated graph invariants, quote-first extraction, and a clean Neo4j/Qdrant split). Before scaling extraction across more dockets or reviving v3, these three targeted moves deliver the highest leverage toward the **active regulatory radar** North Star:

1. **Taxonomy:** Add the **FR ↔ FCC document-type crosswalk (`W6`)** and a shallow (≤3-level) **cross-docket vocabulary for Spectrum Bands (with sub-1 GHz / mid-band rollups), Services/Technologies (incl. LEO / MSS / NTN), and Licensing Philosophy (exclusive vs. shared, Primary vs. Secondary)**—so queries connect insights *across* dockets and decades, not just inside `25-110`.
2. **Ontology:** Center longitudinal modeling on **Filer stance trajectories + FCC agency licensing-philosophy signals over time**, add **dated corporate lineage (`FORMERLY_KNOWN_AS` / `SUCCEEDED_BY`)**, and stamp **explicit trust/certification metadata** on inferred links (`W5` and web-verified merges). Keep Law Firm as helpful counsel context, not the hub.
3. **Knowledge Graph:** Keep the **`:8005` curated tool surface** as the primary agent interface, build one **combined Qdrant + Neo4j GraphRAG endpoint**, add an **ontology pre-check for ad-hoc Cypher**, and wire **regulatory-radar delta queries** (Filer stance flips, coalition shifts, and band-level FCC policy drift) into `P3.2`.

---

## 8. Key Reference Anchors

- **Neo4j Knowledge Base:** *Going Meta* (Jesús Barrasa — competency-question minimal ontologies, ≤3-level hierarchies, plain-language schemas + SHACL-to-Cypher validation); *GraphRAG Patterns Catalog* (`graphrag.com` — Lexical vs. Domain Graph, Graph-Enhanced Vector Search, Cypher Templates); *Agentic AI & Contextual Organizational Knowledge* ("let agents think, let deterministic tools act").
- **Juan Sequeda & Dean Allemang (data.world):** *Increasing the Accuracy of LLM Question-Answering Systems with Ontologies* (ISWC 2024) & *Knowledge Graphs as a Source of Trust for LLM-Powered Enterprise QA* (*J. Web Semantics*, 2025) — Ontology-Based Query Checking (OBQC) and honest "unknown" responses.
- **Heather Hedden (*The Accidental Taxonomist*):** Controlled vocabularies, synonym rings, scope notes, and human-in-the-loop taxonomy governance for RAG/GraphRAG (ISO 25964 / ANSI Z39.19).
- **Zep / Graphiti:** Bi-temporal knowledge graphs (valid time vs. ingestion time; invalidation/supersession instead of overwriting; episode-level provenance).
- **NVIDIA Auto-Ontology:** Relational metadata-to-semantic-layer framing, human certification workflow, and deterministic agent tool serving.
