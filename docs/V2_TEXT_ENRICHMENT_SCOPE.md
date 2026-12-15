# V2 text-enrichment scope — pilot: WT Docket 25-110 (PNT / GPS alternatives)

> **Historical scope note (D52; completed & superseded by D54–D83).** Current
> operations run on TRX50 (`100.80.65.112:8003/8004/8009`) via unified
> `/home/eric/_ECFS_/venv` and `tools/run_docket_pipeline.py`; active Qdrant
> collections are `fcc_docs_trx` (`3,230` pts), `fcc_25_110_trx` (`7,875` pts),
> `fcc_26_263_trx` (`473` pts), `fcc_25_168_trx` (`713` pts),
> `fcc_25_306_trx` (`8,437` pts), and `fcc_25_322_trx` (`972` pts), all
> re-embedded 2026-12-14 in the bidirectional Stella space. See
> `docs/CHECKPOINT.md` and `docs/embedding.md`.

**Status: COMPLETE (Phases 0–2 + full V2 enrichment live for `25-110` [D79], `26-263` [D80], `25-168` [D80/D81], `25-306` [D82], and `25-322` [D83]; original 2026-12-04 pilot discovery note preserved below).**

## 0. Decision log (owner, 2026-12-04)

1. Pilot docket: **25-110 confirmed** (16-142 remains the scale target).
2. **Standard-only is the default for everything** — standing policy; v2
   excludes express filings unless separately approved.
3. Qdrant: **new collection per docket** (`fcc_dockets_25_110`).
4. Schema: discovery done (§3); evidence-based proposal (§5) — **awaiting
   owner sign-off**.
5. **Eval samples + owner approval before any scale-up** — hard phase gate.

## 1. Pilot docket (measured, not estimated)

**WT Docket No. 25-110 — "Promoting the Development of Positioning,
Navigation, and Timing Technologies and Solutions"** (Wireless
Telecommunications Bureau; NOI adopted 2025-03-27, FCC-25-20A1; comments
closed 2025-05-13; **NPRM drafted and at OMB since 2026-03-02** — RIN
3060-AM01, "Pending Review"; docket active through 2026-12-03).

- **Population (ECFS API, measured 2026-12-04): 274 filings — 270 standard
  + 4 express.** Owner's "400+" estimate corrected; the cross-listed
  NextNav petition docket **WT 24-240 holds 2,057 filings** (the other half
  of the record — future expansion candidate, not pilot scope).
- Date range 2025-03-06 → 2026-12-03. Types: NOTICE 101, COMMENT 96,
  LETTER 37, REPLY COMM 27, + tail.
- Graph state: 8 incidental cross-filed filings (all cross-listed with
  16-142, two from Dec-2026); zero FR-spine links (opening PN = FR ID
  286620). Docket never walked → Phase 0 proves the ingestion chain.
- **Heterogeneity warning**: filings carry `flag_migrated_from_rips` (RIPS
  era; those records lack `date_submission`) — the D43 two-pass walk +
  filingstatus reconciliation is mandatory, not optional.

## 2. LLM endpoint (migrated 2026-12-04)

- **Model**: `qwen4-35b-a3b-fp8-abliterated` (Qwen4-35B-MoE, FP8; was `qwen4-35b-a3b-fp8`), vLLM TP2 at
  `http://100.80.65.112:8009/v1` (TRX50 via Tailscale), OpenAI-compatible,
  **max_model_len 1,048,576**.
- **Smoke test (2026-12-04)**: `GET /v1/models` ✓; chat completion ✓ —
  `content` clean; **thinking ON by default**, reasoning in a separate
  `reasoning` field. The old qwen38 pitfall (content=null unless
  `enable_thinking=false`) is **obsolete**.
- **Reasoning policy (owner directive): xhigh reasoning for any call that
  requires reasoning** — extraction judgment, entity-link adjudication, QA,
  summarization run with thinking on; budget `max_tokens` generously
  (reasoning tokens count against completion; 16k+ for reasoning-heavy
  calls). Bulk classification may use
  `chat_template_kwargs: {"enable_thinking": false}` if throughput demands
  (verify `content` non-null first).
- 1M context → whole-document extraction viable (fewer calls, better
  cross-section coherence); chunk-level calls remain necessary for citation
  grounding.
- Docs updated 2026-12-04: `local-vector-db` skill, agent memory, user
  profile. Repo had no stale endpoint refs.

## 3. Discovery findings (2026-12-04)

Corpus: **7 documents downloaded + text-extracted** into
`raw/probe/2026-12-04-v2-discovery/` — the NOI (FCC-25-20A1, 27pp) plus
the six filings cited in the Mar-2026 coalition letter (Critical-Infra
ex parte, 3C/Sturza report, Neology letter + study, RFID ex parte, NTIA
ex parte). Fetch route: D50 plural binaries via `lib/fetch` (full pinned
headers; bare curl trips the Akamai header gate — D1).

### 3.1 The defining dispute: NextNav / Lower 900 MHz

NextNav's petition (WT 24-240) proposes PNT-over-5G (5G NR PRS DL-TDOA)
built on a **Lower 900 MHz band (902-928 MHz) license swap** — 14 MHz of
partial-country licenses for a nationwide 15 MHz, repack 26→11 MHz.
Near-unanimous incumbent opposition: tolling (IBTTA, E-ZPass Group,
Neology, Kapsch, TransCore), RFID (Avery Dennison, RAIN Alliance),
unlicensed IoT (LoRa Alliance, Wi-SUN, Wi-Fi Alliance, Connected Devices
for America Coalition), critical infrastructure (Ecobee, Itron,
Landis+Gyr). The record is "dueling technical studies": Neology's
coexistence study vs NextNav's rebuttal; Sturza/3C Systems ("Not
Legitimate GPS Backup"); Brattle economic reports for NextNav. The
coalition letter urges the NPRM proceed "without the distraction of the
NextNav proposal."

### 3.2 BPS — the 16-142 bridge (owner query grounded)

**BPS = Broadcast Positioning System**: ATSC 3.0 broadcast infrastructure
transmitting precise timing from deployed TV towers. NAB: "reliable,
complementary service to GPS," working "even if GPS is hacked, jammed, or
spoofed"; TDOA positioning from multiple stations; UHF TV band "210 MHz of
spectrum over 35 6-MHz channels"; ATSC 3.0 reaches ~76% of US households
across 78 markets (early 2025). **NAB + Sinclair Broadcast + UrsaNav
demonstrated a combined BPS-eLoran system** — "nationwide backup to GPS"
using "10 eLoran towers and the bulk of the nation's TV stations running
on ATSC 3.0." → Owner's example query "who has run experiments on BPS?"
is answerable from this record, and the 25-110 ↔ 16-142 bridge is real.

### 3.3 Technology vocabulary (corpus counts)

terrestrial (77), eLORAN (~95; 2007 national-GPS-backup selection via
DOT/DHS→NPEC; UK/FR/CN/KR/SA usage), 5G NR/PRS (~55), NextNav (~60),
Iridium STL LEO-PNT (37; 66 sats, L-band **1616-1626 MHz**, "about 1,000
times stronger than GPS"), inertial (14), BeiDou/Galileo/GLONASS (~33 —
foreign-dependence risk; "foreign" ×29), WAAS (10), atomic clocks (8;
chip-scale/quantum/optical), Xona (9; SpaceWERX contract), Trustpoint (9;
commercial LEO GNSS planned), Honeywell (7), Starlink (4), eConf (3),
TWSTT/TWSTFT, Time-over-Fiber, INS/Q-INS, MARAD PNT Pilot Project,
NextNav DHS trial (Aug 2021, "world's first GPS-free PNT network").
NTIA inventory characterizes ~50 alternatives in development (per
coalition letter). SpaceX appears via an advisor bio (Teledesic;
Microsoft/Google/SpaceX/Facebook/Viasat) — the deeper SpaceX/PNT thread
(direct-to-device timing) is a discovery-mode target, not yet a party.

### 3.4 Band entities (SpectrumBand justification)

- **Lower 900 MHz (902-928)** — the dispute's center of gravity: 38
  "lower 900" mentions + 14 specific incumbent channel frequencies
  (902/904/904.5/907/908.25/909.25/909.75/915.75/916.25/917.25/918/
  921.75/927.75/928 — tolling, RFID, FHSS channel plans) + repack
  proposals (26→11 MHz, 14→15 MHz swap).
- **L-band 1616-1626 MHz** — Iridium STL paging-channel PNT.
- **UHF TV band** — BPS (35 × 6-MHz channels, 210 MHz).
- **LF 100/110 kHz** — eLORAN.
- **GPS L-band signals** — the vulnerability being complemented
  (qualitative: jamming/spoofing/interference).

### 3.5 Issue taxonomy (corpus counts)

timing (154), interference (62), resilience/resiliency (~99), coverage
(35), foreign dependence (29), jamming (24), critical infrastructure (24),
utilities (24), synchronization (16), spoofing (14), public safety (13),
911 (9), grid (6), financial (5), supply chain (3), precision agriculture,
device-replacement cost, license-swap legality, test beds/field tests
(evidence standard: NextNav "required to demonstrate through actual field
tests").

### 3.6 Party landscape (measured top filers)

NextNav Inc. (26), Security Industry Association (12), Wi-Fi Alliance
(11), Connected Devices for America Coalition (11), GPS Innovation
Alliance (8), IBTTA (7), Avery Dennison (7), Neology (7), LoRa Alliance
(7), E-ZPass Group (7), Wi-SUN Alliance (6), NAB (5), Iridium (5),
oneNav (5), RAIN Alliance (5), Castanet 5G (4), Alliance for Automotive
Innovation (4). Many are already in the 198k-Filer graph corpus → entity
linking should converge, not explode.

## 4. Pipeline phases

**Phase 0 — Ingestion — DONE (2026-12-04, validated 8/8):** backup
(neo4j-20261204-161538.dump) → `V2_PILOT_DOCKETS` scope-add (daily ETL
covers it via --starter) → walk: **274 records, VERIFIED COMPLETE == agg
274** (D43 RIPS fallback not needed — no gap on the submission pass) →
load: **+266 Filings (274 − 8 incidentals, merged idempotently), +125
Filers, +447 FILED_IN** → 25-110 = **270 standard + 4 express**. FR
context: meeting notice fr:2025-05142 (90 FR 13750) in graph; its
`docket_ids` placeholder ('FR ID 286620') correctly unlinked (D27); the
establishing Opening PN is an FCC agency doc, not FR; an FR-rulemaking
link arrives with the NPRM (OMB-pending since 2026-03-02).

**Phase 1 — Text fetch** (~2-6h unattended): **standard filings only
(Decision 2)** — 270 attachments via D50 route (`lib/fetch.save`, full
headers, paced; bare curl trips Akamai); `pdftotext -layout`; store under
`raw/ecfs-filing-text/25-110/`; quarantine error rows (D29 pattern).

**Phase 2 — Chunk + embed** (1-2h setup + 2.2-4.5h unattended): chunker
precedent (FR/eCFR chunks_meta; `fcc_docs` doctrine) → Qdrant collection
**`fcc_dockets_25_110`** (Decision 3); Stella-1024 :8003 (1024-dim Cosine
— 4096 MRL A/B settled, don't re-litigate); qdrant-client ONLY for writes.
**Graph holds pointers only — text never enters Neo4j properties.**

### Phase 2 detail — chunking design

Doctrine (proven on fcc_docs, 1,329 chunks, MRR 0.73→0.80 +rerank):
chunk = the **citable unit**; never split mid-atom; >260 words →
sentence-aligned split, ~25-word overlap, `chunk_i`; every chunk
self-cites; structure mapped BEFORE splitting; metadata = pure regex, no
LLM; eval gold sets grep-derived only.

**Per-document class detection** (deterministic pre-pass — discovery
corpus proved heterogeneity: NOI = 74 numbered paras + roman heads; 4 of 7
docs are unnumbered letters/prose; Neology study = sparse sections + 46
table rows):

| Class | Docs | Atom rule |
|---|---|---|
| `fcc_paragraphed` | Commission docs only (NOI/NPRM/R&O/staff dirs — numbered paragraphs). **Owner correction 2026-12-04: comments, replies, ex parte do NOT carry paragraph numbers** | proven paragraph machine: sequence-counter `^(N)\.` tracking, roman section map, footnotes attach to citing para |
| `letter`/prose | comments, replies, ex parte, cover letters — the majority class (owner: no paragraph numbers) | blank-line prose paras (~40-word floor); header block (date/Re:/docket/filer) → payload + breadcrumbs; self-cite "Ex Parte Letter from X, WT 25-110 (date), p. N" |
| `report` | technical/economic studies | sequence-validated numbered sections where present; para atoms elsewhere; `has_table` flag on table-dense regions |

Page tracking: pdftotext form feeds verified (27/35/20pp match) → `page`
in payload for page-level citations. RIPS-era degraded text → low-signal
quarantine (D29 pattern), don't embed garbage.

**Payload** = proven metadata-v1 + docket joins: `submission_id` (→ graph
Filing), `chunk_i`, `page`, `region`, `section_path`, `para_no`,
`bureau_id`, `doc_type`, `date_received`, `filer_raw`/`filer_norm` (→
Filer), regex metadata incl. **`mhz`** (standard schema field — the
SpectrumBand bridge: enumerative "every chunk citing 902-928 / Lower 900"
queries embedding search can't do), `dockets`, `dates`, `money`,
statutes/rules, `xrefs`, `has_table`.

**Volume/cost**: 270 std filings ≈ 4-8k chunks; CPU stella ~0.5
chunks/s → 2.2-4.5h unattended embedding.

**Decoupling**: chunks serve retrieval (Phase 2); extraction (Phase 3)
uses whole-document calls on the 1M context — chunk quality affects
recall, not extraction fidelity.

**Eval** (never report unmeasured): grep-derived gold from discovery
vocabulary ("Broadcast Positioning System", "902-928", "eLoran",
"DL-TDOA", "UrsaNav"…); recall@10/@30 + MRR dense vs +rerank; fcc_docs
baselines (0.73/0.80) are reference, measured per-corpus; no hybrid
default.

**Phase 3 — Extraction** (~0.5-1 day, mostly unattended): vLLM :8009
whole-document calls (1M ctx) + chunk-level calls for citation grounding.
Schema per §5. xhigh-reasoning calls: entity disambiguation, position
extraction, QA pass over extraction output.

**Phase 4 — Entity link + write** (~0.5-1 day): extracted names →
`lib/normalize` + alias table (D51 machinery); known parties → existing
Filer nodes; unknown → candidates + REVIEW queue (D24 precision bar;
fuzzy never auto-merged). Write typed edges; extend `validate_graph.py`:
**W9** provenance triple on every extracted edge; **W10** no text-mined
edge re-assigns a structural fact (D27 extended).

**Phase 5 — Query surface + eval** (~1 day): research API (:8005) hybrid
endpoints (Qdrant recall → graph traversal → reranker); GDS discovery on
the enriched subgraph. **Eval samples → owner approval gate (Decision 5)**
before any scale-up (16-142, 24-240, or corpus-wide).

## 5. Schema (evidence-grounded — awaiting sign-off)

**Nodes**

| Label | Properties | Evidence |
|---|---|---|
| `Technology` | `tech_class`: space_based / terrestrial / independent / two_way; `aliases` | NTIA taxonomy §3.3; e.g. BPS (ATSC 3.0 timing), eLORAN, NextNav PNT (5G NR PRS), Iridium STL, Xona, INS, Q-INS, atomic clocks, TWSTT |
| `SpectrumBand` | `name`, `range` (e.g. "902-928 MHz"), `status`, incumbent classes | §3.4 — the band-plan dispute is the docket's center |
| `Issue` | `name`, `category` | §3.5 taxonomy |
| `Experiment` | `name`, `date`, `sponsor`, `outcome`; backed by Document node (D50 binary, `doc_source='ecfs-attachment'`) | DHS trial, MARAD pilot, SpaceWERX→Xona, BPS-eLoran demo, Neology vs NextNav studies |
| Organization / Person | — | **→ existing `Filer` nodes** via entity linking (no new labels) |

**Edges** (every one carries `{source_document, extractor: model+version,
method, confidence}`)

| Edge | Shape | Grounding example |
|---|---|---|
| `MENTIONS` | (Document/Filing) → (Technology/Issue/Experiment/Filer) | "NTIA's inventory notes a combined BPS and eLoran concept" |
| `POSITIONS` | (Filer) → (Technology/Issue): supports / opposes / raises / questions | IBTTA opposes NextNav Lower-900 proposal; NextNav supports its petition |
| `EXPERIMENT_ON` | (Filer/Person) → (Technology/Experiment) | NAB+Sinclair+UrsaNav → BPS-eLoran demonstration; NextNav → DHS trial |
| `USES_BAND` | (Technology) → (SpectrumBand) | Iridium STL → L-band 1616-1626; NextNav 5G → Lower 900 |
| `INTERFERES_WITH` | (Technology) → (SpectrumBand/Filer): direction + severity | 5G NR ↔ Part 15 FHSS/tolling in Lower 900 |
| `CITES` | (Document) → (Document/RuleSection/Statute) | existing D27 pattern |
| `DISCUSSES` | (Filing) → (Issue) | low-confidence default, REVIEW-gated |

**The bridge**: `Technology` ATSC 3.0/BPS links the 25-110 record to the
16-142 `Proceeding` — multi-docket traversal proven inside the pilot.

**Extensibility caveat**: schema grounded in 7 docs; the 274-filing
population will add vocabulary. Keep the schema open (new labels/edge
types allowed via REVIEW, never auto-inferred into structure).

## 6. Query patterns to prove

1. **"Who has run experiments on BPS?"** → `EXPERIMENT_ON` over
   `Technology:BPS` → NAB, Sinclair Broadcast, UrsaNav (BPS-eLoran demo)
   + analogous DHS/MARAD/SpaceWERX rows; vector-recall fallback for
   synonyms.
2. **"OOBE issues in Comment & Ex Parte filings re: X"** → structural
   filters (`kind='standard'`, `type IN ['COMMENT','EX PARTE']`) + vector
   recall + grouping by filer/docket. Pilot analogue: the Lower-900
   5G-vs-Part-15 interference record (OOBE/radio-astronomy vocabulary
   arrives with the fuller corpus).
3. **Discovery — "get acquainted with 25-110 / PNT / SpaceX"** → dossier
   endpoints + community detection + technology clusters + timeline (the
   NextNav dispute is the docket's narrative spine).

## 7. Growth management

- Typed, provenance-tagged edges are **linear in mentions**: 270 docs ×
  5-50 mentions = ~1.5k-13k edges — trivial vs the current 1.23M.
- **Never materialize untyped co-mention pairs** (N² per doc → 10M-1B at
  corpus scale — *the* real exponential). Co-mention computed at query
  time over MENTIONS within a document.
- **Entity convergence**: extracted orgs/people resolve onto existing
  Filer nodes (measured top filers already live in the 198k corpus);
  new nodes only for Technology/SpectrumBand/Issue/Experiment.
- **Hub discipline**: traversals typed + directional + LIMIT; hub-heavy
  discovery via GDS.
- **Text lives in Qdrant + raw disk**; Neo4j holds pointers.
- **Extraction compute is the bottleneck** at corpus scale (391k docs =
  multi-day vLLM campaign; resumable watermarks, single worker). Pilot
  (270 docs) fits in hours.

## 8. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Extraction precision on technical-legal text | Owner ground-truth eval (N=50) before scale; confidence thresholds; REVIEW gates |
| Vocabulary drift (7-doc schema vs 274-filing corpus) | Open schema via REVIEW; re-ground at Phase 5 eval |
| Entity-link errors compound | D24 precision bar; fuzzy never auto-merged |
| RIPS-era record heterogeneity | D43 two-pass walk + reconciliation (mandatory) |
| TRX50 availability (Tailscale single box) | Resumable/watermarked pipeline; retry discipline |
| Akamai rate limits | D25 pacing via `lib/fetch` (proven today: full headers + cooldowns) |
| Reasoning-token cost | `max_tokens` budgeting; verified thinking-off option for bulk |
| Scope creep before pilot proven | Hard gate: owner sign-off on eval samples (Decision 5) |

## 9. Rollback & discipline

- Backup before every phase (`load/backup_db.sh`, readiness poll).
- Graph writes additive; extracted edges deletable by provenance tag;
  pre-pilot graph untouched except ingestion (standard ETL path).
- `validate_graph.py` after every phase (+ W9/W10 in pilot).
- NOTES.md decision entry at each phase gate.

## 10. Open items

- **Phase 1 go** — owner (text fetch, 270 standard attachments).
- Resolved 2026-12-04: pilot docket (25-110), standard-only default,
  Qdrant per-docket collection, eval-approval gate, schema sign-off,
  Phase 0 executed + validated.

## 11. Effort summary

| Phase | Agent time | Unattended |
|---|---|---|
| 0 Ingestion | 1-2h | walk ~1h |
| 1 Text fetch (270 std) | 1h setup | 2-6h |
| 2 Chunk + embed | 1-2h setup | 2.2-4.5h (4-8k chunks @ CPU stella ~0.5/s) |
| 3 Extraction | 0.5-1 day | inference hours |
| 4 Link + write | 0.5-1 day | REVIEW queue |
| 5 Query surface + eval | ~1 day | — |
| **Total** | **~3-5 days** | mostly unattended |
