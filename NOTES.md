# ECFS Knowledge Graph v1 — NOTES.md

Project: local Neo4j knowledge graph of the FCC policy universe (proceedings,
filings, filers, rulemakings, rule sections, statutes, bureaus) with a
Federal Register / eCFR truth spine, daily ETL, read-only research API.

Plan: `<plan-path>` (source of truth).
Code: `~/_ECFS_/` (this dir). Raw cache + Neo4j DB + backups: `/mnt/data/_ECFS_/`.
Raw caches are append-only and never re-fetched by any loader step.

Every decision gets a number. New decisions append; do not rewrite history.

---

## Task-0 empirical probe (2026-11-28, from client host)

All findings below were verified live from this host with curl, responses saved
under `raw/probe/2026-11-28/`. **D1**–**D13**.

**D1 — Akamai header gate on all fcc.gov hosts.** `ecfsapi.fcc.gov`,
`www.fcc.gov`, `publicapi.fcc.gov`, `docs.fcc.gov` reject any request that does
not carry the full browser header set: Chrome UA + `Accept` + `Accept-Language`
+ `Accept-Encoding` (send `--compressed` in curl). Chrome UA alone is NOT
enough (403 Access Denied from `errors.edgesuite.net`). Python urllib with the
same headers is also denied → **all fetchers must use curl or a client whose
TLS+headers match the tested profile**. The pinned fetch client is
`lib/fetch.py` (curl subprocess, full headers, gzip, Akamai-deny detector).
Planning-session 403s were this gate, not a network block.

**D2 — ECFS base hosts.** Keyless gateway: `https://ecfsapi.fcc.gov` (no API
key, no `/v2` prefix). Keyed gateway: `https://publicapi.fcc.gov/ecfs` with
`api_key=` query param. The `/v2/...` paths return
`{"message":"Missing Authentication Token"}` (dead routes — the v2 prefix from
older scrapers is gone). `Reid-n0rc/fcc-ecfs-mcp` dist confirms
`https://publicapi.fcc.gov/ecfs` as the official keyed base.

**D3 — DEMO_KEY works.** `publicapi.fcc.gov/ecfs/...?api_key=DEMO_KEY`
returns 200. Rate-limited (api.data.gov DEMO defaults: 30 req/h / 1000/day).
Good for schema pinning; production still uses Eric's registered key
(fcc.gov/ecfs/help/public_api → api.data.gov). Fallback ladder in the plan
simplifies: keyless ecfsapi works today from client host, so even a missing key does
not block ingestion (but keyless has slightly throttled/limited filters — see
D5).

**D4 — Keyed vs keyless response parity.** For `filings` search and
`/filing/{id}`, the keyed and keyless responses carry the SAME schema (field
diff: none observed). The plan's expectation of richer keyed fields
(`rule_parts[]`, `contact_email`, addresses) is WRONG for today's API — see
D6.

**D5 — Filter/paging syntax (pinned).**
- Works: `proceedings.name=17-108`, `filers.name=<exact full name>`, `q=<free text>`,
  `submissiontype.description=COMMENT`, `sort=date_received,ASC`,
  `limit=` (100 seen working; MCP caps 100), `offset=`.
- Date ranges: `date_submission=[gte]2023-01-01T00:00:00.000Z[lte]2023-03-01T00:00:00.000Z`
  and the same shape on `date_received` work (single param, bracket-encode `[` `]`).
- BROKEN: `date_received[since]=…` / `[until]=…` and `date_received_since=`
  return bare `Failed to get filing` (20 bytes, HTTP 200) — a silent failure
  mode. The MCP client's date params are shaped for a different era; our
  fetchers use ONLY the `[gte]/[lte]` range syntax.
- `express_comment=0` is not a functioning server-side filter (returned staff
  R&O when expected commenter filings). Filter express/standard client-side via
  the `express_comment` field.
- No total-count field in search responses; counts come from `aggregations`
  (see D7) and `type=downloadplan` buckets (D8).

**D6 — Filing schema (pinned live; raw samples in raw/probe/2026-11-28/).**
Search-result record keys:
`submissiontype{id,description,short,abbreviation,type}, id_submission,
documents[{filename,src,description}], attachments, bureaus[], lawfirms[],
filers[{name}], authors[{name}], proceedings[{name,id_proceeding,description,
bureau_code,bureau_name,dates…}], express_comment (0/1), is_staff_upload,
date_received/date_submission/date_disseminated/date_last_modified (ISO 8601
Z), filingstatus{id,description}, viewingstatus, total_page_count,
file_number, report_number, entity, presented_to, exparte_or_late_filed,
exparte_or_late_filed, _index (filings.YYYY.M date partition)`.
Staff/FCC-issued docs additionally: `id_edocs`, `delegated_authority_number`
(e.g. FCC-26-14), `fcc_record`, `reg_flex_analysis`, `small_business_impact`,
`bureaus[{code,name,edocs_bureau_code}]`.
Express text: `text_data` present ONLY on the single-record endpoint
`/filing/{id_submission}` (confirmed live: express filing 26110084303 →
`text_data:"1099s\nCOPYA..."`); search responses omit it → campaign
hashing requires a per-filing detail fetch (or accept text only at detail
stage). **Absent everywhere:** `rule_parts[]`, `contact_email`, address
fields, `disposition` (D4 corollary) → v1 ADDRESSES edges must come from
`chunks_meta.jsonl` signals (plan task 8 already names this source) and
express/standard `description` field when present; contact-based ER
corroboration is unavailable — corroboration uses lawfirm + co-docket
overlap instead (plan §ER layer 4 adjusted).

**D7 — Aggregations.** Search responses include `aggregations`:
`express_comment` buckets (exact express/standard counts per query),
`bureaus_description`, `submissiontype.description` (live enum sample for
17-108: COMMENT 23,980,207; COMPLAINT; NOTICE OF EXPARTE; OPPOSITION; LETTER;
REPLY TO COMMENTS; …), `filers.name`-style buckets (per-docket top filers).
17-108 totals measured: 23,952,024 express + 13,614 standard. Aggregations are
the validation source for per-docket counts (plan validation §).

**D8 — downloadplan works keyless.**
`/filings?type=downloadplan&proceedings.name=02-278` → `{download_plan:{buckets:[{key_as_string:"[gte]…[lte]…",doc_count,suggested_api_call:[urls on publicapi with api_key echoed]}]}}`. Buckets adapt; large buckets emit multiple calls with
`limit=10000&offset=…`. Sum of doc_count = docket filing count. The echoed
key in suggested_api_call must be replaced (and never logged) — use our own
client (D1) with `[gte]/[lte]` + `sort=date_submission,ASC` + limit ≤ 10000
paging. 02-278 (robocall campaign docket, plan validation target) bucketed
fine.

**D9 — Proceedings endpoint.** `/proceedings?limit=1` (keyless) → full
docket record: `name, id_proceeding, description, description_display,
id_bureau (often blank), flag_rulemaking_or_docket (R/D), flag_exparte_allowed,
sunshine_start_date/end_date, date_proceeding_created, date_closed (2099 =
open), date_nprm/date_reporting_and_order/…, filed_by (FCC staff contact),
face_card_id, flag_archived, location, callsign…`. `?name=17-108` filters
exact docket. No total; page with offset. Aggregations also present here.

**D10 — documents + inbox.** `/documents?id_submission=X` → attachment
metadata: `file_name, file_description, page_count, native_app_byte_size,
ocr_flag, parseStatus (QUEUE seen), flag_migrated_from_rips,
transmission_start/end_date, id_document, edocs_link,
location:https://www.fcc.gov/ecfs/document/{id}/{n}`. `/inbox` → list of
non-docketed inboxes (INBOX-1.2 Petition for Declaratory Ruling, INBOX-1.3
Petition for Waiver, pole-attachment 224 complaint inboxes, …) with
id_proceeding/name/description/date_closed.

**D11 — Document binaries: docs.fcc.gov is open; ecfs web still 403.**
- FCC-issued attachments: `https://docs.fcc.gov/public/attachments/FCC-25-64A1.txt`
  and `.pdf` fetch 200 with browser headers (range requests OK: 206). `.txt`
  versions exist for most orders/PNs — plain text, no headless Chrome needed.
  Same for `DOC-xxxxxxA1.txt`.
- Individual filings: `https://www.fcc.gov/ecfs/document/{id_submission}/{n}`
  still 403s non-browser clients (matches MCP README). v2 Chrome work only.
  **[D50 supersedes "v2 Chrome work only" — the plural `/ecfs/documents/{sid}/{n}`
  binary route is open to pinned-UA curl, no browser needed (D50). The empirical
  claim above stands; do not build fetchers on the D10 `location` field (viewer path).]**

**D12 — EDOCS access.** `apps.fcc.gov/edocs_public` (the legacy path) is
503/degraded from here. Working fallback: `www.fcc.gov/edocs/search-results?edocs_query=<term>`
— server-rendered HTML with `<article>` cards carrying DOC-ids (parseable).
Best v1 path avoids EDOCS entirely: ECFS filings search returns FCC-issued
documents themselves (`is_staff_upload=1` + `id_edocs` + docs.fcc.gov URLs)
→ edocs-sync sources Document nodes from ECFS filings by submissiontype
(R&O/PN/NOTICE/…), with EDOCS HTML as cross-check only. No official EDOCS API
exists (plan statement verified empirically).

**D13 — FR + eCFR truth spine (live from client host).**
- FR API fully open: `https://www.federalregister.gov/api/v1/documents.json?conditions[agencies][]=federal-communications-commission&conditions[term]="Quadrennial Regulatory Review"` → 70 hits. Per-doc record carries `docket_ids` as TEXT STRINGS (`"MB Docket No. 22-459"`, `"FCC 25-64"`, `"FR ID 317689"`) — needs parsing; `cfr_references` [{title:47, part:"73"}]; `regulation_id_numbers` often EMPTY for FCC docs (verified on the 2022 QRR NPRM). Consequence (decision): Rulemaking nodes key on RIN when present, else on the FR doc-cluster (use the FR `docket_ids` group + FCC doc number); never fabricate a RIN. `search_after_cursor` paging in responses.
- eCFR API: `GET /api/versioner/v1/titles.json` (title 47 latest_issue_date), `GET /api/versioner/v1/full/{date}/title-47.xml?section=73.3572` (requires Accept-Encoding compression header; returns DIV8 section XML), `GET /api/versioner/v1/versions/title-47.json?section=73.3572` (per-section amendment history: date, amendment_date, issue_date, removed, part, name — the AMENDED_BY chain source). The `/ams/{date}/...` endpoint 404s — do not use. Amendment events join to FR docs by amendment_date ↔ FR publication_date + CFR part.
- QRR empirically resolved (first component): FCC 25-64 NPRM, FR 2025-11-17
  (90 FR 51291, comments closed 2026-01-16), **MB Docket No. 22-459**,
  title "2022 Quadrennial Regulatory Review—Review of the Commission's
  Broadcast Ownership Rules…". Full QRR docket set (there are more, incl. the
  original 2018/2024 rounds) resolves at truth-spine ingest via FR query, not
  from memory.

---

**D14 — Neo4j provisioning (2026-11-28).** Neo4j 5.26.0 Community +
GDS 2.20.0 (bare `.jar` into plugins — note GDS 2026.x line targets Neo4j
2026.x releases; the 2.20.0 line matches Neo4j 5.26; the `.jar.zip` asset does
not exist for 2.20.0, only bare `.jar` and `.zip`). JDK: Temurin 21
(adoptium API), both under `/mnt/data/_ECFS_/opt/`. Data at
`/mnt/data/_ECFS_/neo4j/data`, logs `/mnt/data/_ECFS_/logs/neo4j`, bind
127.0.0.1 only, heap 3g + pagecache 2g. Two provisioning gotchas: conf must
NOT set both G1 and ZGC (Neo4j 5 default GC is ZGC; adding UseG1GC →
"Multiple garbage collectors selected" crash loop), and `neo4j-admin dbms
set-initial-password` must run BEFORE first DB start. Unit:
`~/.config/systemd/user/neo4j-ecfs.service` (console mode, Restart=on-failure,
enabled). Credentials in `~/_ECFS_/.env` (gitignored).

## Implementation decisions (2026-11-28 session)

**D15 — Truth-spine keying.** Empirically, most FCC FR docs carry NO RIN
(D13; e.g. the 2022 QRR NPRM). Rulemaking nodes: `rin:<RIN>` when a FR doc
has one; otherwise per-doc `fronly:<fr document_number>` holding COMPRISES to
its dockets. Clustering no-RIN docs (legacy-child lineage) is v2; edges stay
provenance-tagged and never title-parsed. FR `docket_ids` strings parse as
`<bureau> Docket No. NN-NNN`; `FCC NN-NN` / `FR ID` strings are skipped.

**D16 — ECFS filings API coverage caveat.** Keyless search covers current
+filing-history indexes but per-docket counts from `aggregations.express_comment`
are the truth (e.g. 03-185 = 627; 12-268 = 13,937; 02-278 = 112,168). The
watermark walk with block-drain reproduces agg counts exactly (03-185 627 ✓,
12-268 13,937 ✓, 02-278 112,169 = agg 112,168 + 1 non-disseminated record).
ECFS APIs serve HTTP 200 text bodies for some errors ("Failed to get filing",
"Parameters incorrectly formatted.") — `lib/fetch.py` raises on non-JSON.

**D17 — FR API fields quirk.** `fields[]` must be sent as REPEATED params
built from a list of tuples; a dict overwrites and the API silently returns
one field. Deep paging past FR's 10,000-result cap needs the response's
`next_page_url` (search_after_cursor embedded) — our fetch follows it. FR's
own count for FCC docs is exactly 10,000 (the API cap); full FCC FR history
exceeds this → future syncs should add publication-date windows.

**D18 — eCFR join normalization.** FR `cfr_references[].part` and eCFR
`part` values mix string/int in JSON → AMENDED_BY joins compare via
`toString()` in Cypher. eCFR baseline retro-date 2016-12-15 is not an FR
event and is excluded. Validated: 73.3572 AMENDED_BY chain now includes
82 FR 18240 (FCC-17-29 R&O) plus 5 later amendments.

**D19 — Filing-ADDRESSES deferred.** No `rule_parts[]`/contact/address
fields exist in today's ECFS API (D6). chunks_meta.jsonl rule/statute
signals attach to FCC DOCUMENTS, not filings → they become
`Document-CITES→RuleSection/Statute` edges (loaded), and Filing-ADDRESSES
stays a v2 item (needs PDF OCR). Plan validation item "ADDRESSES populated
from rule_parts[]" is superseded by this decision.

**D20 — Express campaign grind design.** Express `text_data` is detail-
endpoint-only (D6) → campaigns hash via a sharded background grinder
(`fetch/fetch_express_text.py --shard i N`, 4 shards ≈ 13 rec/s; 02-278's
104,310 express ≈ 2.2 h). Appendix-only raw cache; loaders re-apply hashes
idempotently on each run. Sub-threshold groups stay individual by design;
recompute is pure Cypher (`load/compute_campaigns.py`).

**D21 — Backup procedure.** Community edition has no online dump and no
STOP DATABASE command → `load/backup_db.sh` stops the neo4j-ecfs.service
unit, dumps, restarts (03:30 daily timer; keep 14 dumps). Verified:
11.5 MB dump at 09:38.

**D22 — Starter docket set (v1).** Top-10 by filing count from the API's
`proceedings_name` aggregation + the 7 /mnt/data corpus dockets; >1M
monsters 17-108 (23.95M) and 14-28 (2.19M) DEFERRED per plan task 5
(campaign hashing for those needs ~24M detail fetches — revisit after v1
grind proves out). Starter list in `fetch/fetch_filings_docket.py`.

**D23 — Known loader fix discipline.** Session bug log (kept for reuse
rationale): (a) `[gte]` needs paired `[lte]`; (b) watermark normalization to
UTC (records mix -04:00/-05:00 offsets; query API compares UTC); (c)
identical-timestamp blocks (comment deadlines) need offset drain inside an
exact [ts,ts] window or records drop silently; (d) FR repeated-fields dict
overwrite; (e) closed-session loader flush crashes hidden by 2>/dev/null —
never pipe loader stderr to /dev/null when validating.

**D25 — Akamai rate limiting + pacing (2026-11-28).** ~5 concurrent
fetch processes (4 express shards + 2 summary walkers + manual probes) tripped
Akamai into sustained 403-denial mode (transient: the identical request
succeeds after ~90s quiet). Backoff + single-worker rules adopted:
(a) `lib/fetch.py` paces ALL requests through a process-global token bucket
(PACE_SECONDS=0.5, ≈2 req/s per process) and treats denials as retryable with
escalating 60/120/240/600/900s cooldowns — never a fast retry;
(b) ONE summary walker and ONE express worker run at a time, never both at
full tilt; dockets proceed sequentially (`--starter` list);
(c) v2 walk switched to date_SUBMISSION (D26). Re-learn the planning-session
lesson: silent parallelism against a rate-limited endpoint wastes hours.

**D26 — Walk field: date_submission, not date_received.** ES caps
offset+limit ≤ 10,000 ("Parameters incorrectly formatted." text body past
it — D16 family). Comment-deadline batches share ONE identical
date_received timestamp (16-106: >10k-record block at 2016-05-23T04:00Z), so
a date_received walk cannot drain those blocks by offset. date_submission is
distinct per filing → identical-ts blocks stay small and the cap never binds
on the watermark walk. Fallback drain cascade for pathological blocks:
offset paging → date_disseminated watermark → loud failure. Validated:
24-626 v2 walk = 20/20 unique vs agg; 03-185 kept its complete date_received
walk (627 = agg).

**D24 — ER v1 blocking tuned against the 30-pair precision bar.** First
candidate sample scored ~67% obvious-same (junk keys: bare 'ATTORNEY AT LAW',
street addresses, single-token first names, coalition blobs). Added
`is_junk` filter (single-char initials, <8-char single tokens, >=9-token
blobs, generic phrases), single-token pairs require ratio ≥ 95, and
corroboration scoring (shared lawfirm ×20 + shared docket ×5, name ratio ×0.4
— contact/address fields unavailable per D6). Current queue: 200-570
candidates depending on Filer-set size; top-30 sample ≈ 70% obvious-same +
~15% plausible-same (same-surname typo variants stay queued — they are what
the REVIEW queue exists for). Target ≥90% revisit after all starter dockets
load (more corroboration available). Eric reviews via
`queries/09-er-review-queue.cypher`; approvals append to `aliases.csv`.

**D27 — Workspace names are DOCUMENT ids, not dockets (category fix).**
`/mnt/data/docs/fcc-*` dirs are named for their FCC document (FCC-14-50,
DA-15-1183, DA-17-314, …), not an ECFS docket — `proceedings?name=15-1183`
returns empty because DA-15-1183 is a Public Notice, not a docket. Its real
dockets (from the doc headers): DA-15-1183 → AU 14-252, GN 12-268, WT
12-269; DA-17-314 → 14-252, 12-268, 12-269, MB 16-306; FCC-14-191 → 14-252 +
12-268; FCC-15-78 → 14-252/12-268/12-269; FCC-14-50 → 12-268/12-269;
FCC-17-29 → 03-185/15-137/12-268. Consequences: (a) starter docket list
gains AU 14-252 (9,194 filings) and WT 12-269 (9,352) — the auction-procedure
proceedings the corpus work is actually anchored on; (b)
`load_truth_spine.WORKSPACE_DOC/WORKSPACE_DOCKETS` now carry the corrected
doc ids and header-derived docket lists, and every workspace document gets
IN_PROCEEDING edges (chunks_meta `dockets` fields are noisy text signals,
never used as assignments); (c) fcc-15-1183's 47 rule-section signals +
10 statute cites wired (were skipped before the fix).

**D28 — FR complete history via year windows.** The unfiltered FCC FR query
caps at exactly 10,000 docs; the real history is 21,101 (1994→2026, ~400-1000
per year). `fetch_fr.py` walks one window per year, each with its own
next_page_url cursor chain. All 21,101 loaded (7,807 Rulemakings). First
pass at 10k was NOT a failure to notice silently — it counted exactly at the
cap, which is the tell.

**D29 — Express error rows quarantined.** The Akamai burst (D25) left 3,433
`"error"` rows inside `raw/ecfs-filing-text/2026-11-28.jsonl` (3,431 Akamai
denials, 1 HTTP 400, 1 non-JSON). Repair: error markers moved to
`2026-11-28.errors.jsonl` (sidecar), main JSONL now holds 14,332 pure source
rows; `fetch_express_text.py` writes errors to the sidecar permanently, and
quarantined ids re-fetch naturally (done-ledger ignores error rows). All
14,332 text hashes loaded; campaigns stay empty until the grind reaches the
2014-2015 deadline waves (chronological walk — expected, not a failure).

**D30 — Reconciliation truth source.** Per-docket counts reconcile against
`aggregations.filingstatus_description` (total) as primary truth;
`express_comment` buckets give the split but drop edge-case records (02-278:
filingstatus 112,169 = walk total exactly; express buckets sum 112,168 —
one filing falls out of the express/std buckets). All complete dockets
reconcile exactly: 03-185, 12-268, 12-269, 14-252, 14-191, 15-78, 24-626,
15-137, 17-314, 02-278 (+15-1183 = 0 by D27).

**D31 — Sequential workers don't fail-fast.** A transient HTTP 400 on one
docket killed the whole `--starter` pass (exit 2 at 18-152). main() now
records per-docket failures and continues; failed dockets re-walk from their
watermark on the next run (resumable by design).

**D32 — Bureau layer + staff are not party filers (W1/W2 fix).** Bureau
nodes (27, incl. legacy bureaus) MERGEd from `proceedings[].bureau_code/name`
on filing records; `(Proceeding)-[:ADMINISTERED_BY {source:'ecfr'}]->(Bureau)`
covers the 417 dockets that appear in filing records — Tier-1-only dockets
get bureau at EDOCS enrichment (v2). Staff uploads (`is_staff_upload=1`)
stopped creating FILED_BY edges (a Bureau is not a party); their bureau
links persist as `Filing.bureaus` property. One-time prune: 4,137 staff
FILED_BY edges deleted, 1,124 evidence-less Filers removed (re-derivable
from raw any time; the 1,602 with genuine filings kept them). Loader
(`load/load_filings.py`) enforces both rules permanently; `load_bureaus.py`
is idempotent.

**D33 — eCFR full section text (W3 fix).** `fetch_ecfr.py` stored only the
first 5,000 chars of each section (73.622/2.106 are far longer) — data loss
in the raw cache itself. Same-day repair: truncation removed, sections
refetched (161 texts, max 465,926 chars), spine reloaded. Cache discipline
exception documented here: same-day lossy-fetch repair overwrites the
lossy file; history after the fact is immutable.

**D34 — Invariants as code.** `tools/validate_graph.py` (8 checks: bureau
layer, staff-FILED_BY zero, orphan-Filer zero, full-section-text,
schema 9+constraints/17 indexes, raw-ids subset-of-graph on completed
dockets, hash determinism) runs at the end of every daily ETL — FAIL lines
abort the run loudly. Design lesson applied from the owner: per-docket
graph counts legitimately exceed a docket raw file (cross-listings), so
offline reconciliation checks set-containment, not equality; API-agg
equality stays the online D30 check.

**D35 — Transient ECFS API degradation (2026-11-28).** The backend
intermittently answers VALID queries with "Parameters incorrectly formatted"
(sometimes HTTP 400, sometimes HTTP 200 + text) — observed in bursts around
11:37–11:55 PST; the identical URL succeeds before/after. First fetch()
treated 4xx as fatal, so one blip killed a docket pass (worker log: 18-152
and 16-106 failed twice). Fix: degradation bodies are retryable in fetch()
— "Parameters incorrectly formatted" → 30/60/120/240/300s ladder;
"Failed to get filing" (also the legit missing-id response) → short
10/20/30s ladder. Akamai denials keep the 60→900s cooldown ladder. In
combination with D31 (pass continues past per-docket failures) and
watermark resume, a degraded window now costs minutes, not a docket.

**D36 — Express omission is a query-layer rule (owner directive).** Express
filings are excluded from ALL analytical queries; they exist in the graph
for specialized express analysis only (Campaign aggregates, kind-split
counts). Verified in code: every party-analysis path in
`load/research_api.py` (stakeholders, top_standard_filers, filer_profile,
coalition GDS projection) and all of `queries/01..10` filter
`kind='standard'`; express data flows exclusively through
`compute_campaigns.py`. Standard filings = parties with standing.

**D37 — CFR-backed docket priority (owner strategy; derive, don't guess).**
Top-N-by-volume was the wrong prioritization (netted Wireline/Consumer mega-
dockets). The Media Bureau broadcast/cable universe (TV, radio, MVPD,
network) is defined by 47 CFR parts 73/74/76/78/79; dockets are backed into
priority from the truth spine via `tools/priority_dockets.py`
rank = FR docs citing MB-parts per docket + rulemaking cluster size + MB
administration + rulemaking flag. Top results (empirically): 12-268 (done),
99-25 (Low Power Radio), 87-268 (Advanced TV/HDTV inquiry), 97-80 (Telecom
Act commercial availability), 03-185 (done), 05-231 (captioning), 16-142
(ATSC 3.0), 98-120 (digital must-carry), 00-67 (cable/CE compatibility),
05-311 (franchising), 13-249 (AM revitalization) — sizes probed: std counts
mostly 10²-10³ per docket, ~35k standard filings for the top-25 universe.
Historical lineage visible (87-268 → 92-260 → 96-... → 16-142).

**D38 — Express detail fetches are OUT OF SCOPE (owner correction).** The
plan's express text_data grind + Campaign aggregation over it was a scope
error by the owner ("I shouldn't have included it"). Actions: fetch/express
fetchers deleted (`fetch_express_text.py`, `express_grind.sh`); campaign
recompute disabled in `etl_daily.sh` (`compute_campaigns.py` stays as an
on-demand tool for the 14,332 already-cached express texts); already-fetched
express raw rows stay (append-only cache). Express METADATA stays in scope
(summary records are part of docket ingest; `kind='express'` Filing nodes
index the filings for specialized express analysis — D36). Nothing in the
build fetches express text going forward.

**D39 — MB/broadcast priority list (owner-directed re-derivation).** Volume
ranking was the wrong priority metric (D37 finding); the owner set the
final ranking: Tier 1 = broadcast ownership limits + Quadrennial Reviews
(current QRR 22-459 — Dec 17, 2026 Open Meeting on the calendar, agenda not
yet published — plus lineage 18-349, 14-50, 09-182, 02-277, 07-294, 01-235,
04-256, 00-244, 99-360; 06-121 already queued); Tier 2 = TV technical
(87-268, 16-142, 98-120, 00-167, 00-39, 01-75, 93-177); Tier 3 = cable/MVPD
(05-311, 92-260, 92-264, 00-96). Owner amendment (same evening): REMOVED
from the list entirely — 95-184 (inside wiring), 11-43, 11-154, 95-176 (part
79 accessibility set). De-emphasized per owner: 13-249 (AM), 05-231
(captioning), 97-80 (nav devices), 00-67 (Plug & Play), 99-25 (LPFM).
Docket-number traps resolved: 14-50 = 2014 QRR docket (NOT the FCC-14-50
incentive-auction document, NOT 14-57 = Comcast/TWC merger, NOT 14-28 =
Open Internet monster). `MB_PRIORITY_DOCKETS` in
`fetch/fetch_filings_docket.py` + `--priority` flag; sizes probed (largest
std: 92-264 17,123; QRR dockets all ≤3,530 std).

**D40 — Queue reorder: MB priority jumps the bureau-blind volume tail
(owner challenge, 2026-11-28).** The starter queue's top-N-by-volume remnant
(16-42 mid-walk at 78k, 96-45, 15-149, 26-131, 14-57) was paused and the
worker restarted with `--priority` (22 MB dockets: ownership/QRR tier incl.
06-121 moved up from the starter tail). Selection provenance acknowledged:
the volume-ranked dockets were chosen raw (18-152 = CG net-neutrativity
comments, 16-106 = WC CPNI privacy, 96-45 = CC universal service, 14-57 =
Comcast/TWC merger, 15-149 = TWC/Comcast castings transfer, 26-131 = ?) —
bureau-blind by design of the plan's task-5 wording ("6 existing +
computed top-N"), before the owner's CFR-backed strategy (D37–D39) existed.
The volume tail resumes (from watermarks) after the MB pass, or gets dropped
on owner call. 16-42 is MB (navigation devices) — resumes later regardless.

**D41 — Owner-directed scope purge (2026-11-28, supersedes the append-only
rule for this one action).** "Wireline/Consumer/merger dockets with no MB
relevance" purged from queue, raw cache AND graph: 18-152 (CG net-neutrality,
309,209), 16-106 (WC CPNI privacy, 289,579), 96-45 (CC universal service,
partial), 02-278 (CG TCPA, 112,169 — the plan's campaign spot-check target,
retired with D38), 14-57 + 15-149 (Comcast/TWC merger dockets). Raw caches
rm'd (~750 MB + the 02-278-only express text cache + error sidecar); graph
purge via `tools/purge_dockets.py` (batched, re-runnable): 536k Filing nodes
deleted (all-docket-purged memberships only — cross-listed filings with a
kept docket survive; Tier-1 Proceeding nodes never deleted), 305,210 orphan
Filers pruned, 208 ecfs Documents removed. FR spine (21,101), Rulemakings,
RuleSections, Statutes, CITES, AMENDED_BY untouched. Kept-but-flagged for
owner ruling: 16-42 (MB nav devices — the de-emphasized topic) and 26-131
(MB Disney/ABC early license renewals) stay queued per the letter of the
purge rule. Post-purge: VALIDATION PASSED (8/8); kept-docket spot checks
exact (12-268 13,937; 03-185 627; 14-252 9,194; 12-269 9,352).
hash-determinism check now N/A when no cached express texts exist (D38).

**D41 addendum — 16-42 + 26-131 purged (owner order, same night).** The two
flagged MB-administered volume picks are out: 16-42 (navigation devices —
the de-emphasized topic) and 26-131 (Disney/ABC early license renewals — an
applications docket, not a policy rulemaking). Queue lists cleaned (starter
now 9 corpus dockets), raw caches rm'd (16-42: 415 MB; 26-131: unstarted),
graph purge re-run (282,222 filings deleted, 242,802 orphan Filers pruned).
Scope after D41+addendum: 9 corpus/auction dockets + 22 MB-priority dockets
(31 kept total, per purge tool); graph: 37,477 Filings, 13,498 Filers;
VALIDATION PASSED post-purge (8/8). Kept spot checks exact: 12-268 13,937;
03-185 627; 14-252 9,194; 12-269 9,352; 22-459 2,243 (against its raw).

**D42 — ER review workflow + post-purge re-block (2026-11-28 night).** The
owner asked for review instructions; built the worksheet flow:
`tools/export_review_queue.py` → `review_queue_open.csv` (open pairs,
score-desc, decision + canonical_name columns) → owner marks `same`/`diff`/
blank → `tools/apply_review_decisions.py` (same → aliases.csv row + alias
merge + pair approved; diff → pair status rejected, never re-queued at top;
blank stays open). Blocking re-scoped post-purge: only Filers backing ≥1
STANDARD filing (D36 alignment; express-name individuals were drowning the
queue). Old pre-purge queue cleared; fresh block on 9,792 standard-backed
Filers → 807 open pairs (453 at score ≥60). Owner workload estimate: top 450
at 10–20s/pair ≈ 1.5–2.5 h, or top-100 first pass.

**D43 — Self-verifying walks (2026-11-29, closes the undercount class).**
The date_submission walk (D26) silently excluded records with NULL
date_submission — an RIPS-era artifact (1992-1998 imports). Four MB dockets
completed short: 92-260 100/537, 93-177 117/181, 98-120 1,887/2,040,
92-264 19,996/20,234 — and 87-268 had been mis-reported as reconciled at
609/3,881 (the claim lacked an agg probe; lesson: never report a
reconciliation that was not run). Fix in `fetch_filings_docket.py`:
`fetch_docket` now orchestrates a SELF-VERIFYING walk — walk date_submission
→ unique raw ids vs `filingstatus` agg (D30) → if short, rewalk
`date_received` (FALLBACK_FIELD; null-date_received modern records are
conversely invisible to it; the two passes UNION to full coverage, loader
MERGEs dups) → still short → raise. `done:true` in state now means
verified==agg. Intra-block drain cascade generalized (D26 addendum):
DRAIN_FALLBACKS = [date_submission, date_disseminated, date_received] —
92-264's 10k-record 2005-07-26 midnight block (null disseminated) drains on
date_submission. D35 ladders strengthened after a window burned the old
8-attempt limit: RETRY_LIMIT=16, DEGRADE_SOFT 30→600s (≈22 min tolerance).
All five dockets now VERIFIED COMPLETE and loaded: 92-260 537, 93-177 181,
98-120 2,040, 87-268 3,881 (92-264 rewalk resumable in background — its
missing tail is ~238 null-date_submission records).

**D44 — ETL observability (2026-11-29 morning, post-completion audit).** The
05:30 daily run spent 2+ hours in step 1 with EMPTY logs — Python
block-buffers redirected stdout, so ladder stalls (degradation windows;
06-121's rewalk alone burned 1h17m) were invisible mid-run. Fixes:
`PYTHONUNBUFFERED=1` in both ETL scripts; `fetch_docket` prints a flushed
per-docket start line ("walk <field> from wm <watermark>") so the current
docket is always identifiable; etl_daily.sh discriminates the fetch step's
exit codes — rc=2 (some dockets failed ladders) logs a WARN and CONTINUES to
load+validate (D31 doctrine at the ETL level: one bad docket must not skip
the load of everything else); other rc = fatal. Scope confirmation:
`--starter` has included the 22 MB-priority dockets since D39, so the daily
sync covers all 31 in-scope dockets — no scope gap. Also: 00-96's state
lacked the `agg` field (completed pre-D43); re-verified 459==459. All 31
dockets verified complete as of 2026-11-29 07:20 PST.

**D45 — Coalition filers: decompose, never merge (owner design session).**
Example: `MICROSOFT` vs `MICROSOFT CORPORATION AND GOOGLE` — same Microsoft,
different parties-of-record (a joint filing is a distinct filer). Review
decision vocabulary gains `coalition`: pair is diff (never merge) BUT the
AND-joined side decomposes into `JOINT_MEMBER` edges to member parties.
Guards: fragments must normalize (suffix-drop) to existing party Filers
with ≥3 standard filings — "AT AND T" (AT&T) and "COMPUTER AND
COMMUNICATIONS INDUSTRY ASSOCIATION" (CCIA) are single entities, fragments
"AT"/"T"/"COMPUTER" are not parties → no decomposition, listed loudly.
Coalition-vs-coalition with EQUAL member sets (`GOOGLE INC AND MICROSOFT` vs
`MICROSOFT CORPORATION AND GOOGLE`) = `same` — same joint party, member-set
equality decides, not string order. Undecomposable coalitions (members never
filed solo, e.g. APTS/CPB/PBS) stay whole nodes — analysis traverses them as
filers-of-record. Members' profiles: solo FILED_BY + joint via JOINT_MEMBER.

**D46 — Round-1 ER review applied + audited (2026-11-29 evening).** Eric's
807-pair worksheet applied: same=181 (aliases.csv rows; NAB aggregated to
946 filings), diff=528, coalition=97 → 29 JOINT_MEMBER edges across 15
coalitions (the Microsoft asymmetry live). Applier output "applied 165/186"
= 165 rows had live source nodes; 21 inert (source already merged or absent
from the scoped graph — e.g. the CTIA rows: CTIA's filings live under
norm_key CTIA THE WIRELESS ASSOCIATION, the seeds pointed at nothing).
UNDECOMPOSED 25: 23 stay whole correctly (fragments APTS/CPB/PBS/NTCA/
"free access" are not established solo filers); 2 fixed by D46 splitter
refinement — `split_coalition_raw` splits RAW names (commas preserved) on
`\s*,\s*(?:and\s+)?|\s+and\s+` (case-insensitive), recovering 3-party
lists the normalized norm_key flattens (GOOGLE INC BROADCOM CORPORATION AND
MICROSOFT → GOOGLE + BROADCOM + MICROSOFT wired). AT&T/CCIA guards held.
**Misstep caught and repaired:** the post-merge re-block deleted ALL
REVIEW_PAIR edges — which would have erased the 578 rejected verdicts.
All decisions were recovered from the marked worksheet (applier never
consumes it; archived as review_queue_round1_marked.csv): 580 rejected
restored, ESA empty shell (self-referential seed row manufactured a Filer
with no filings) pruned + seed row removed. Post-merge blocking found
2,098 new open candidates (round 2, score-sorted; 949 at score ≥ 60).
Validation 8/8 PASS. Rule going forward: re-block NEVER deletes rejected
pairs (block_candidates MERGE ON CREATE preserves them — the manual
`DELETE r` before re-blocking was the mistake).

**D47 — Round-2/3 ER review COMPLETE (owner, 2026-11-29 evening).** Full
2,098-pair worksheet labeled by Eric (496 same / 1,364 diff / 238 coalition —
307 hand-marked + rules-derived prefill audited by class, D46/D47 tooling:
propagate_review_rules.py). Applied via apply_review_decisions.py (retargeted
to review_queue_round3.csv): pair ledger approved=19 / rejected=1,862 /
open=0 (approved edges survive only where both nodes persist; merged sources
DETACH DELETEd), alias rows 598 (410 live targets; remainder inert —
canonical strings are display names, normalizing to targets that predate or
postdate the scoped graph). JOINT_MEMBER: 43 edges across 22 coalitions
(Microsoft verified: solo 117 + 2 coalitions). Post-apply W2 caught 8
merge-shell Filers (canonical_name-only nodes with zero filings — ESA seed
re-manufactured by an alias row, 5 Hubbard/Scripps "canonical" shortcuts,
etc.): pruned, VALIDATION PASSED 8/8. ER layer v1 is now FULLY OWNER-
ADJUDICATED: 580+1,864 = 2,444+ pair decisions on record; queue empty.
Rounds archived: review_queue_round1_marked.csv, review_queue_round3.csv.

**D48 — Test gate (2026-11-29 evening).** pytest suite in tests/: test_unit
(8 — normalization specs incl. the D48 control-char finding), test_service
(7 — every research API endpoint incl. 404s), test_loaders (3 — loader
re-run is a graph no-op, staff FILED_BY zero, express hash re-derivation).
Full suite 18/18 PASS + validation 8/8. The suite found one real defect:
normalize_text STRIPPED control chars (tab/newline) instead of folding to
spaces — "A<TAB>B" hashed equal to "AB" (collision). Fixed: Cc/Cf fold to
one space; NORM_VERSION bumped 1→2 (all Filer/filing norm_version fields
re-derive on next load; no express text hashes survive D38 so no re-hash
backlog). Also traced the 05:30 ETL "FAIL at filings-fetch: 2": 92-264's
verification probe hit a 22-min degradation window (16 attempts) and the
timer ran the PRE-D44 script (warn+continue landed later that morning) so
the run aborted at step 1; data was already complete (30/31 VERIFIED in
that log); current script handles exactly this class. Gate going forward:
tests/ + tools/validate_graph.py green before any load is trusted.

**D49 — Owner-supplied document intake (2026-11-29 night, Dec 17 draft R&O).**
Drafts released on the FCC open-meeting page are NOT on ECFS and reach the FR
spine only AFTER adoption — so the Dec 17, 2026 QRR draft R&O (22-459) enters
via a new provenance class: owner-supplied. `load/load_owner_docs.py`: copies
the file byte-identical into `raw/owner-docs/<event>/` (manifest.csv sidecar
with file/docket/doc-number/title/date/status), extracts text when pdftotext
exists, MERGEs Document {document_key: 'owner:<doc-number|stem>',
doc_source:'owner', status:'DRAFT', doc_type, provenance:'owner-supplied'} +
IN_PROCEEDING {source:'owner'}. status='DRAFT' marks it un-adopted; when
the adopted R&O hits FR, the spine supersedes it (key namespaces differ by
design; a SAME-AS/ADOPTED_AS link is a v2 decision if Eric wants it).
Intake: drop the PDF in raw/owner-docs/2026-12-17-openmeeting/ and run the
loader (or pass the path + metadata on CLI).

**D49 addendum — the Dec 17 draft is the FULL ORDER TEXT (owner correction).**
The dropped PDF (DOC-427549A1_DRAFT, 74 pages) is not just the fact sheet:
page 1 = Fact Sheet, then the complete draft REPORT AND ORDER (FCC-CIRC
2612-03, "Adopted: [ ] / Released: [ ]" bracketed — draft markers), 129
numbered paragraphs, TABLE OF CONTENTS, then APPENDIX A (Final Rules —
amends § 73.3555 (a),(b) + Notes 6/7/11: the Local Radio Ownership Rule text,
45+-station markets get up to 8 commercial stations, 30-44 markets relaxed),
APPENDIX B (RFA Analysis), APPENDIX C (RIA). Substantive: modifies Local
Radio Ownership Rule + Local Television Ownership Rule, retains Dual
Network Rule (big-four prohibition). Graph corrected: doc_type=DRAFT R&O,
title/structure/pages recorded; AMENDS {status:'DRAFT'} -> 47 CFR 73.3555
(only the radio rule is amended in Appendix A; the TV rule changes ride in
the body text, not Appendix A amendments — 73.3622 appears nowhere, the
TV ownership rule is in § 73.3622-era numbering only pre-2020s; verify
against eCFR at adoption); CITES rewired from the order text (8 sections +
7 statutes), provenance labels corrected from 'fact-sheet text' to
'draft R&O text'. The /rule/73.3555/history endpoint now shows the draft
in the amendment chain alongside the adopted FR cites.

**D50 — Filer-uploaded document binaries: the plural `/ecfs/documents/` route
(2026-12-04, weekly-brief session).** The weekly filings brief needed the
actual PDFs of the week's three standard submissions (NAB ex parte
26110085771, Connoisseur ex parte 26110085783, OMI comment 26110085885 —
cross-filed across 16-142 / 25-110 / 22-459). D11's conclusion holds for the
*viewer* path — `www.fcc.gov/ecfs/document/{id_submission}/{n}` (singular)
still 403s curl AND headless Chromium — but it misses the binary route: the
plural `https://www.fcc.gov/ecfs/documents/{id_submission}/{n}` serves the
filer-uploaded attachment (`Content-Type: application/pdf`) to the pinned
Chrome UA + `Accept: application/pdf` — no cookies, no JS challenge, no API
key. Discovery path: Akamai rejected every curl/headless variant; the browser
harness's CDP trace (`Network.enable` → navigate → `drain_events()`) exposed
the viewer's own binary fetches (`/ecfs/documents/26110085771/1`, 200
application/pdf), and curl with lib/fetch.py's pinned headers reproduced it on
all three (3.27 MB / 1.20 MB / 0.12 MB; `file` = PDF 1.7; `pdftotext -layout`
extracted full text). Related: `text_data` on the single-record endpoint is
null for standard filings — content lives in the attachment; the SPA's
`/ecfs/file/download/{id_document}` rewrite serves the SPA shell to non-JS
clients. **Implication:** v1 briefs/digests can pull filing texts with the
pinned client — no headless Chrome needed. Read D11's "ecfs web still 403 /
v2 Chrome work only" as: viewer path 403, plural binary route open.

**D51 — Round-3 ER applied to the graph; alias mechanics fixed
(2026-12-04, Hermes session).** D47's "round-2/3 review fully applied"
committed the *table*, not the *graph*: 571 alias nodes were still alive at
first apply. The round-3 owner decisions (496 same / 1,364 diff / 238
coalition) are now fully applied, after fixing three tool defects the
remaining 27 split pairs exposed:

1. `add_alias` always aliased `nk_b` — a silent no-op whenever the owner's
   canonical normalized back to `nk_b` itself (what stranded CHIDLREN NOW,
   AMERICAN CABLE ASSOCAITION, …). Fix: `alias_side()` picks the side(s) ≠
   `normalize(canonical)`; `add_alias` returns added/kept/conflict and warns
   loudly on conflict (curated table wins; edit by hand).
2. `apply_aliases.py` processed rows one-at-a-time with an unconditional
   canonical MERGE: alias cycles oscillated (delete/recreate) and empty
   canonicals respawned every run (W2 violations — the "ESA zombie"). Fix:
   `plan_merges()` — pure cycle-safe planner (union-find; survivor = most-
   evidence existing node, ties lexicographic; survivor is ALWAYS an existing
   node, so nothing is ever spawned; zero-evidence components pruned as
   shells; self-referential rows display-only). Edges move with
   `filer_name_raw` preserved (old DELETE+CREATE dropped it); parallel
   duplicates are not recreated (they die with the member node).
3. The loader MERGEd Filer by raw norm_key, so the next ETL run resurrected
   merged-away alias-key nodes. Fix: `alias_target()` resolves through the
   table at load time, and every apply run normalizes aliases.csv so each row
   one-hop-resolves to a living survivor (dead intermediate targets had made
   `test_loader_rerun_is_noop` fail — 38 resurrected nodes).

Also: `backup_db.sh`'s fixed 5s post-restart sleep left callers hitting
connection-refused on 7687 (first apply attempt died that way); replaced with
a readiness poll (verified ~12s). `aliases.csv`: +16 rows (typo-side aliases
for the 27-pair fix), then 44 rows re-pointed by normalization. Verification:
38/38 tests (16 new, tests/test_er_merge.py), validate 8/8, loader
idempotent. Worked example: ANTENNA MAN LLC — LCC variant merged, all 6
filings under one node; submission 1060663787156 still carries a legacy
parallel edge pair whose raw names the old tool dropped. Found, NOT fixed
(separate jobs): 3,959 parallel duplicate FILED_BY pairs (pre-D51; the new
guard prevents new ones) and ~7.5k FILED_BY edges with NULL
`filer_name_raw`, part of it old-tool redirect losses — recoverable from the
raw jsonl.

**D51 addendum — display-name hygiene (same session).** 645 of 198,552
`Filer.canonical_name` values cleaned of objective artifacts: double
spaces, trailing `?`/` .`, backslash-escaped quotes. The six known typo
displays (Media Genearl / Promeheus / Newspaper Assocation / Comcast
Corporatiion / Associaiton / Representatin) match their raw ECFS evidence
exactly — the filers filed under the misspellings — so correcting them to
real-world spellings is an owner decision, not evidence-driven; the 392
display/raw mismatch candidates are in `docs/DISPLAY_NAME_CANDIDATES.csv`
(style-only differences left alone).

**D51 addendum 2 — spelling fixes, duplicate sweep, provenance scope
(2026-12-04 evening).** Owner approved the six typo-display fixes (Media
General / Prometheus / Newspaper Association / Comcast Corporation /
Broadband Service Providers Association / Institute for Public
Representation); nine objective common-word fixes also applied (Johhnson,
Commpetition, PUblic, Ministies, Boradcasting, Corportation, Cmpanies,
Coundation, Utilty). Entity-name spellings (Maranatha / Weigel / Pulitzer /
Tribune / Chelsey / Sherjan / Nexstar L.LC.) left for owner. Dedup sweep:
4,361 distinct parallel edges deleted (3,959 FILED_BY + 573 REPRESENTED_BY
pairs, all both-NULL; triangles double-listed in the plan) → 0 parallel
pairs remain, FILED_IN clean; NULL-raw FILED_BY edges 7,499 → 3,711.
Provenance repair fully scoped in `docs/PROVENANCE_REPAIR_SCOPE.md`: 3,711 +
573 edges, 100% repairable from raw (0 conflicts, 0 missing, property-only
writes) — **awaiting owner approval, not executed**.

**D51 addendum 3 — provenance repair EXECUTED (2026-12-04 ~15:38 PST).**
Owner approval; ran per the scope doc: pre-run backup
(`neo4j-20261204-153711.dump`), raw map 391,556 ids / 0 conflicts,
FILED_BY 3,711/3,711 + REPRESENTED_BY 573/573 repaired, NULL-raw edges
0/0 remaining, spot-check 10/10. Validation 8/8, tests 38/38. DATA_MODEL
count snapshot refreshed via `tools/sync_doc_counts.py`. Round-3 ER
workstream closed.

**D51 addendum 4 — owner-approved entity-name spellings applied
(2026-12-04).** Maranatha (×2), Weigel, Pulitzer (×2), Tribune, Nexstar
L.L.C. display fixes landed (keys untouched — display-only). `CHELSEY
BROADCASTING` / `SHERJAN BROADCASTING C0` left as-is — owner unsure;
reminder parked in the ecfs-knowledge-graph skill + PROGRESS deferred.

**D52 — V2 text-enrichment pilot scoped on WT 25-110; discovery complete
(2026-12-04).** Owner decisions: 25-110 pilot (16-142 = scale target);
**standard-only is the default for everything** (standing policy — v2
excludes express unless separately approved); Qdrant collection per docket;
eval samples + owner approval gate before scale-up. Measured population:
**274 filings (270 standard + 4 express**, 2025-03-06 → 2026-12-03) —
owner's 400+ estimate corrected; cross-listed NextNav petition docket
WT 24-240 = 2,057 filings (future expansion). Discovery corpus: 7 docs
downloaded + extracted (`raw/probe/2026-12-04-v2-discovery/`: NOI
FCC-25-20A1 + six filings cited in the Mar-2026 coalition letter; D50
route via `lib/fetch` — bare curl trips the Akamai header gate, D1).
Key findings: **BPS = Broadcast Positioning System (ATSC 3.0 tower timing
— the 16-142 bridge; NAB+Sinclair+UrsaNav demonstrated a combined
BPS-eLoran system)**; defining dispute = NextNav's PNT-over-5G Lower
900 MHz (902-928) license swap vs tolling/RFID/IoT/critical-infrastructure
incumbents ("dueling technical studies": Neology study vs NextNav
rebuttal, Sturza/3C, Brattle); LEO PNT (Iridium STL 1616-1626 MHz "1,000×
stronger than GPS," Xona+SpaceWERX, Trustpoint); eLORAN (~95 mentions;
2007 national-backup selection); foreign-dependence risk
(BeiDou/Galileo/GLONASS). Evidence-grounded schema (Technology /
SpectrumBand / Issue / Experiment nodes; MENTIONS / POSITIONS /
EXPERIMENT_ON / USES_BAND / INTERFERES_WITH edges; provenance triples;
W9/W10 invariants) in `docs/V2_TEXT_ENRICHMENT_SCOPE.md` — awaiting owner
sign-off. NPRM at OMB since 2026-03-02 (RIN 3060-AM01). Endpoint
migration: qwen4-35b-a3b-fp8 @ GPU host:8009 (1M ctx, TP2; thinking on by
default, reasoning in separate field; xhigh-reasoning directive for
reasoning-heavy calls) — smoke-tested 2026-12-04.

**D52 addendum — Phase 0 executed (2026-12-04).** Backup first
(`neo4j-20261204-161538.dump`); 25-110 added to fetch scope
(`V2_PILOT_DOCKETS`, included in `--starter` so the daily ETL keeps it
fresh); walk: **274 records, VERIFIED COMPLETE — 274 unique raw ids == agg
274** (D30/D43; the RIPS fallback pass wasn't needed — no gap on the
submission pass); load: Filings 391,556 → 391,822 (**+266 = 274 − 8
incidental**, cross-filed filings merged idempotently), Filers +125,
FILED_IN +447 (cross-listings verbatim). 25-110 now **270 standard + 4
express**. FR context: meeting notice `fr:2025-05142` (90 FR 13750,
2025-03-26) in graph; its `docket_ids` placeholder ('FR ID 286620')
correctly unlinked (D27); the establishing Opening PN is an FCC agency
document, not FR; an FR-rulemaking link arrives with the NPRM (OMB-pending
since 2026-03-02). Validation 8/8 (W7 now covers 25-110). Owner class
correction recorded in the scope doc: Commission docs are
numbered-paragraph; **comments/replies/ex parte are prose** — chunker
class table updated accordingly.

**D52 addendum 2 — Phase 1 campaign launched (2026-12-04).**
`fetch/fetch_filing_texts.py`: D50 attachment fetcher for one docket's
standard filings (D52 standard-only policy) — state/manifest/quarantine per
campaign doctrine, resumable via `.state.json`. Test batch 5/5 filings, 0
quarantined (NAB BPS ex parte ×2 + the 36pp Preciwave comment extracted
clean — BPS ex parte already in hand). Full 270-filing campaign running
background (`proc_da1987e2542f`), log
`/mnt/data/_ECFS_/logs/text-fetch-25-110.log`; `manifest.jsonl` is the
Phase 2/3 worklist (sid, attachment, file_name, bytes, text_chars, pages,
filer_raw, type, date_received, status).

**D52 addendum 3 — Phase 1 campaign complete (2026-12-04).** 270/270
standard filings processed: **264 with text** (287 attachments, ~5.67M
chars, 3,034 pages, 233 MB at `raw/ecfs-filing-text/25-110/`), **6
quarantined** (scanned-image PDFs, no text layer, 2–22pp — OCR follow-up;
tesseract needs sudo, not installed). Salvage: 3 mislabeled docx
(magic-check quarantine) recovered via `pandoc -f docx` — NDEM final
comment + CARMEN+ UTC comment ×2. The two CARMEN+ sids (10425287673958,
1042507892653) are **byte-identical duplicate uploads** (same filer, same
timestamp 2025-04-28T15:00:49.653Z; "Kassas"/"NCAT" filenames are ECFS-side
mislabels — content is the CARMEN+/NC A&T comment). Cross-docket thread:
Neology PNT research (1032083551421) + follow-up (10320835606077) sit under
a docket **not yet ingested** (absent from graph and all walks) — candidate
for the next pilot docket or a targeted fetch. `manifest.jsonl` (287 ok
rows) = the Phase 2/3 worklist.

**D52 addendum 4 — OCR salvage complete; Phase 1 closed at 270/270 (2026-12-04).**
The 6 scanned-image quarantines recovered via tesseract 5.5.0 (eng+osd
traineddata): `tools/ocr_salvage.py` rasterizes each page with `pdftoppm`
(300 DPI PNG), OCRs with tesseract LSTM (`--psm 3 --oem 1`), and rejoins
with form-feed separators so the output stays homogeneous with the
pdftotext corpus. Re-runnable, dry-run capable; touches only `low-signal`
quarantines (the docx/magic-check quarantine stays pandoc's job) and flips
manifest+state with a `salvage` marker. **Phase 1 final: 270/270 filings,
293/293 attachments ok — 284 native pdftotext + 3 pandoc-docx + 6 OCR;
5,753,942 chars, 3,074 pages, 233 MB; quarantine empty.** Quality note:
letterhead/stamp regions OCR noisy (inherent to stylized logos), body text
clean; `salvage: ocr` flags these so Phase 2/3 extraction can weight them
with appropriate confidence. Notable recoveries: a 22-page **NTIA → Chairman
Carr letter (2026-03-04)** on protecting GPS L1 (1575.42 MHz) from MSS
Direct-to-Device (1610–1660.5 MHz) — an interagency PNT/spectrum document
squarely in the docket's subject; an RLS/NextNav public-safety support
letter; an Inovonics ex parte. Phase 2 (chunking + per-docket Qdrant
collection) is now unblocked.

**D52 addendum 5 — Phase 2 chunking + footnote handling (2026-12-05).**
`tools/chunk_filing_texts.py` chunks the 293 Phase-1 filings into **8,883
chunks** (285 prose / 8 numbered; numbered = ≥5 sequential `N.` paragraph
heads at density ≥0.8, everything else prose). Prose path: blank-line
paragraph blocks, merge-forward under a 40-word floor, split at 260 words /
25-word overlap on paragraph boundaries; form-feed page breaks preserved for
page-true provenance. **Footnotes handled in two passes** (owner directive
2026-12-05, "handle them gracefully"). (1) *Extraction*: a standalone
number-only line is footnote text only if its 8-line lookahead carries a
**document-citation marker** (`FCC \d`, `DA \d`, `<XX> Docket`, `Dkt.`, `¶`,
`(year)`, `\d+ FCC Rcd`, `Petition for Rulemaking`, `In re`, `Id.`, `Cf.`…);
loose signals ("at N", bare caps) were rejected — they let letterhead and
addresses through. Footnotes land as structured `{page: {N: text}}` in
`chunks_meta.jsonl` for graph citation-linking (D40): **1,372 footnotes across
141 filings, 94% matching legal-citation patterns** (`Id. § 90.353(c)`,
`See Comments of NAVSYS at 1`, `Reply Comments of Motorola Solutions, WT
Docket No. 24-240`…). (2) *Marker stripping*: inline reference digits welded
to prose (`nationwide.1 As licensee`), true superscripts, `[N]` brackets —
stripped behind a protect-mask for decimals/ranges/fractions/ordinals. The
load-bearing fix: stripping must run **after** paragraph merging, not only
before — merging fuses a footnote digit sitting at a paragraph end with the
next paragraph's first word, re-creating a weld (`…"46\n\nMore Is More:` →
`…"46 More Is More:`) that the body pass cannot see. Two-pass strip (body +
final pieces) → **2,574 markers stripped, 0 residual weld artifacts** (was 51).
Footnote text stays in the chunk body (BM25/keyword-searchable) *and* in
metadata (graph handle); metadata false-positives (1 letterhead) can never
reach the vectors. Class policy confirmed by data: prose is the workhorse
(285/293); the heavy Commission paragraph machine has no test case here (0
`FCC-25-*` attachments — the NOI was fetched separately, not as a filing row).
Known residual: 48 chunks ≤2 words are document-structure labels (`Attachment
2`, `Appendix B`, 12× `Noted` from one Net Insight running header) — filter
sub-3-word chunks at index time rather than mangling the chunk record.

**D52 addendum 6 — Phase 2 indexing: per-docket vector collection (2026-12-05).**
`tools/index_chunks_qdrant.py` indexes `chunks.jsonl` into a per-docket Qdrant
collection `fcc_25_110` (1024-dim Cosine; stella_en_1.5B_v5 on local :8003,
documents embedded **raw** — the `S2P` instruction prefix is query-side only).
Payload carries full provenance for the graph joins: doc_id/docket/filer/
type/date_received/class/para_no/chunk_i/page/breadcrumbs/self_cite/salvage/
n_footnotes/text, with keyword + integer field indexes. Sub-2-word chunks are
filtered at index time (24 dropped → 8,859 to index); 2-word structure labels
(`Attachment 2`) are kept as harmless anchors — a refinement of addendum 5's
sub-3-word suggestion. Crash-resumable via a per-collection state file
(`last_i`); upserts are idempotent by chunk id.

**Bug found + fixed during the first full run.** `load_state` returns -1 when
no state file exists, and the start logic let that -1 leak into
`range(-1, total, 16)` → the first batch `to_index[-1:15]` was **empty** →
stella 400 `{"error":"Empty input"}`. The `--limit 30` smoke test passed only
because `--fresh` forces `start=0`; both full runs (no `--fresh`) hit the -1
path. Fix: `elif start < 0: start = 0`. Also added: embed retry/backoff
(6 attempts, 10s·n sleep) and **HTTP error-body capture** — the bare
`HTTPError` string was hiding `{"error":"Empty input"}`; the body capture is
what finally surfaced the real cause.

**GPU host embedding probe (owner authorized 2026-12-05).** GPU host `:8003` serves
the same `stella_en_1.5B_v5` (the only responder among ports 8001–8008) and is
~2× faster (1.34 vs 0.67 ch/s). But same-text vectors are **incompatible** with
the proven local stella (cosine min 0.60 / mean 0.77 / max 0.92); local
reproduces the stored `fcc_docs` vector at cosine 1.0 while TRX gives only
0.904. Mixing vector spaces would corrupt retrieval against the existing
collections → **index on local stella**; the GPU host speed is not worth the
incompatibility. (GPU host stella remains unpatched/broken for vector work — see
memory.)

**D52 addendum 7 — chunker attachment bug found by eval sampling; fixed +
re-indexed (2026-12-05).** Eval samples on `fcc_25_110` surfaced exact-duplicate
chunks occupying top-5 slots (RAIN Alliance pairs). Root cause: the chunker
iterated manifest rows (one per *attachment*, 293 rows) but read `txts[0]` —
always the filing's *first* attachment. For the 18 multi-attachment filings the
first attachment was chunked N times (**483 within-doc duplicate groups**, ~788
excess chunks) and **26 attachments were never chunked at all** — including 5 of
the 6 CARMEN+/Kassas attachments, IBTTA's Lower 900 MHz comments, and the
Wi-SUN report. Fix: select the `{n}_`-prefixed txt matching the manifest row's
attachment number (fetch names every file `{n}_<safe_name>.txt`; verified
267/267 dirs), with a single-file fallback. Re-chunked: **8,905 chunks** (was
8,883); within-doc dup groups **483 → 51** (legitimate repeated headers only);
all 293 attachments now represented. Re-indexed without a full re-embed: reused
7,711 unchanged vectors by text hash, embedded only **702 new unique texts**
(the 26 recovered attachments), rebuilt `fcc_25_110` → **8,879 points, green**
(was 8,859). Eval impact: Kassas query now returns the actual CARMEN+ comment
(#1–2, previously absent); IBTTA Lower 900 MHz comment now #1 (previously
missing); RAIN duplicate slots eliminated; result diversity improved.

**D53 — V2 graph-enrichment tooling + issue spine (2026-12-05).**
Handoff from Hermes verified against all five V2 code snapshots (byte-for-byte
matches). The untracked plan is committed (`040eaa8`). The four scratch
orchestration scripts were productionized: `tools/eval_samples.py` (JSON eval
report + configurable docket/collection), `tools/probe_embed.py`, and
`tools/index_chunks_qdrant.py --reuse-vectors` (scroll old collection, embed
only unseen unique text, rebuild; caches under DATA_ROOT, no `.hermes`
paths). The old scratch scripts stay in the handoff as provenance. Added
regression tests for the two load-bearing V2 fixes: a two-attachment filing
must produce chunks from both attachments without duplicates, and a missing
index state must start at 0 with a non-empty first batch (plus resume/reuse
tests). Baseline 38 + 52 new V2 tests passing.

Open Q1-Q6 resolved:
1. `Position` node (not direct Filer→Issue edge); 2. NOI question-level issue
spine, emergent topics held for review; 3. short labels + verbatim quotes in
Neo4j, full text stays in DATA_ROOT/Qdrant; 4. keep all filings/passages at
index time, dedupe is a query/canonicalization layer; 5. 25-filing stratified
gold set (expand only on gate miss); 6. six-label stance taxonomy including
`conditional`/`unclear`.

NOI issue extraction: `tools/extract_issues.py` produced 38 issues from
FCC-25-20A1 (`DATA_ROOT/enrichment/25-110/issues.json` +
`issue_spans.jsonl`; in-repo snapshot `docs/V2_ISSUE_SPINE_25_110.md`).
Quote validation handles PDF hyphenation/whitespace only. Five LLM quotes
that were non-contiguous, footnote-contaminated, or crossed page headers were
replaced with exact local spans; all 38 issue quotes now validate. No
emergent filing topic is auto-added to the spine.

Graph layer: `lib/extract_schema.py` (six stances, 19 argument types,
strict quote/page/chunk validation), `lib/llm.py` (OpenAI-compatible chat +
embedding + robust JSON extraction), `lib/candidates.py` (similarity retrieval
with round-robin issue coverage), `lib/cluster.py`; config paths/endpoints +
`docket_collection()`. Tools: `extract_positions.py` (resumable state,
per-issue candidate selection, one repair pass on validation failures, valid
position indices), `canonicalize_recommendations.py` (exact dedupe +
issue-local semantic clustering/medoid + alias map),
`prepare_gold.py`/`evaluate_extraction.py` (precision/recall/F1,
recommendation match, argument quote validity), and `load_enrichment.py`
(stable IDs, idempotent MERGE, validation-clean positions only,
`--replace-docket` for re-extraction). `validate_graph.py` adds W9
position provenance, W10 argument provenance, W11 recommendation/issue
consistency. Query files 12-16 and read-only API surfaces
`/docket/{id}/positions`, `/filer/{name}/positions`,
`/issue/{issue_id}/landscape` complete the F phase code.

Smoke: one filing extracted 7-10 positions with zero validation errors after
the repair path (LLM rerun variance noted). A 25-filing stratified pilot
(2 multi-attachment, 2 OCR, top filers/types) is running. This is the B/C/D/E/F
code checkpoint, not a claim that the owner gold gate or full 267-filing load
has completed.

**D54 — GPU embedding endpoint migration for production corpora
(2026-12-05).**

GPU host's stella service is now GPU0/bf16 and the reranker is GPU1/bf16. Both
remain bound to the Tailscale IP only. Measured client-side GPU embedding
throughput for 64/128/256/512 FCC texts: 1.95s/1.68s/3.26s/6.05s; reranker:
50 docs 0.35s, 200 docs 1.03s, while 500 docs OOM on the shared GPU. The
reranker limit is therefore 200 until mini-batching or more VRAM exists.

The old scratch re-indexer had been changed to "resume" by skipping existing
IDs, which preserves the old CPU vectors rather than replacing them. Both
production collections were therefore deleted and rebuilt from their
untouched sources:
- `fcc_docs` -> `fcc_docs_trx`: 3,230 points, 25 payload indexes, same IDs.
- `fcc_25_110` -> `fcc_25_110_trx`: 8,879 points (from 8,905 chunks; 26
  sub-2-word noise chunks excluded), 11 payload indexes, same IDs.
`fcc_docs_4k` (4096-dim experiment) and `ws-*` (editor workspace index) are
not part of the production 1024-dim migration. CPU baselines `fcc_docs` and
`fcc_25_110` remain intact for A/B only.

The GPU server now pads each request to a multiple of its internal 32-item
batch and discards padding vectors, eliminating partial-tail drift. Because
bf16 still has small batch/composition numerical variance, validation uses
cosine rather than exact vector equality. Post-rebuild checks: counts/status
green, source/target ID sets equal, eval_samples on `fcc_25_110_trx`
completed with the GPU embedder + GPU reranker.

Config defaults now use `http://<GPU_HOST>:8003/v1/embeddings` and
`:8004/v1/rerank`; `docket_collection()` adds `_trx` by default
(`ECFS_COLLECTION_SUFFIX` overrides; `ECFS_DOCS_COLLECTION` names the
production docs collection). Existing pilot extraction outputs were produced
with the pre-migration local candidate collection and should be regenerated
on `fcc_25_110_trx` when Phase C resumes.

**D55 — GPU host-only inference topology; client host local services retired
(2026-12-05).**

For current operations, client host is a client and data host only. Embedding and
reranking run on GPU host (`<GPU_HOST>:8003` and `:8004`). The legacy
`stella-embeddings.service` and `bge-reranker.service` user units on client host
are stopped, disabled, and have no listeners. Kilo's codebase indexing uses
the GPU host embedder; ECFS tools use GPU host for embeddings and reranking. The
Kilo workspace index is `ws-b8326ca7ee123120` (1,174 points, 77/77 files,
complete). The Qdrant server on client host:6333 is vector storage only, not
inference.

Active ECFS collections are `fcc_docs_trx` and `fcc_25_110_trx`; the CPU
collections `fcc_docs` and `fcc_25_110` are retained as inert A/B baselines
with no active inference path. `fcc_docs_4k` is a separate 4096-dim
experiment. D52-D54 references to local client host endpoints describe the
historical pre-migration setup and are superseded by this note.

**D56 — CPU baseline `fcc_25_110` purged (owner order, 2026-12-05).**
The 25-110 CPU baseline collection was deleted from Qdrant (DELETE
/collections/fcc_25_110 → ok). Active collection remains `fcc_25_110_trx`
(8,879 points, green); the CPU/GPU A/B for 25-110 is closed. `fcc_docs`
(the docs CPU baseline) and `fcc_docs_4k` are untouched. Supersedes the
retention clauses in D54/D55 for this one collection.

**D57 — Vision, control model, augmentation protocol (owner alignment,
2026-12-05).** Owner-directed, binds future sessions. (a) **Audience and
control**: the knowledge base serves AI agents — principally Hermes — and
the owner, never a public product. Hermes is a consumer with READ-ONLY access
and NO change rights over code, schema, graph, or raw caches; all mutations
happen through the opencode channel with owner approval and a numbered
decision. Enforcement: Hermes reads via the read-only research API (:8005)
only; bolt credentials stay withheld. Neo4j Community supports only the
single `neo4j` admin user — `GRANT ROLE`/`GRANT READ` are Enterprise-only
(verified live: "Unsupported administration command") — so DB-level
read-only users are impossible here; revisit only if the deployment moves to
Enterprise. Owner's current view: Hermes is being deprecated; this model is
the containment until then. (b) **Augmentation protocol**: the graph is a
platform, not a single-feature product. The V2 Issue/Position/Argument layer
is ONE augmentation. Every new question becomes a NEW augmentation with the
same lifecycle: scope doc → numbered decision → new provenance-tagged
labels/edges (never structural edges, D27) → W-invariant checks → pilot →
gold/eval gate → owner-approved scale. Known future dimensions include a
SpectrumBand / frequency-block semantic layer and the US Table of Frequency
Allocations; the list is open-ended. (c) **Strategy**: the Media Bureau
broadcast universe remains the strategic center. Prototype first — 25-110
end-to-end (data + code) must clear the C5 gold gate and Phase G owner
review BEFORE any expansion to 16-142, 24-240, corpus-wide, or other
bureaus.

**D58 — Secrets moved to the pass store; .env is non-secret (2026-12-05).**
`NEO4J_PASSWORD` and `ECFS_API_KEY` moved from `~/_ECFS_/.env` into pass:
`ecfs/neo4j_password` and `ecfs/api_key` (the latter empty — the FCC key is
still pending, D3). `.env` now holds only non-secret config (NEO4J_URI,
NEO4J_USER); `lib/secrets.py` injects pass secrets into os.environ at
runtime for the Neo4j consumers only (`lib/graph.py`,
`load/research_api.py`); `load/backup_db.sh` calls `pass show` directly.
Fetch-only paths never require gpg at import. Supersedes D14's "credentials
in .env" line. Verified: python driver path (391,822 filings read),
`ecfs-research.service` restarted headless and healthy (/health ok),
backup PW retrieval OK, tests 95/95. Operational note: unattended timers
(03:30/05:30) depend on gpg-agent serving the passphrase without a TTY —
worked on restart; if a timer run ever fails with a pinentry error, extend
the gpg-agent cache TTL or use gpg-preset-passphrase. The ECFS keyed-API
path is still unwired; when built, resolve the key via `lib/secrets`.

**D58 addendum — FCC key migrated and verified (2026-12-05).** Eric
migrated his registered api.data.gov key to `ecfs/api_key` (40 chars).
Verified live against the keyed gateway with the D1 header set:
`proceedings?name=17-108` → 200 JSON (key not echoed in body);
`filings?proceedings.name=03-185&limit=1` → 200 JSON, real record
(106032940727464). Fetchers remain on the keyless gateway (D3) — the keyed
path is still unwired; wire it through `lib/secrets` when needed.

**D59 — Keyed ECFS path wired (2026-12-05).** Fetchers now use the
registered-key gateway by default: `config.ecfs_url(path)` selects
`publicapi.fcc.gov/ecfs` + `api_key` when `ECFS_USE_KEYED != "0"` (default)
and the key resolves (env `ECFS_API_KEY` override, else pass `ecfs/api_key`,
lazy — no gpg at import); otherwise the keyless gateway (D3 fallback).
`config.ECFS_BASE` is retired; all five URL builders now call `ecfs_url`.
`lib/fetch.py` redacts `api_key=` from every FetchError message/url (D8: the
key must never be logged) and treats HTTP 429 as retryable with 60s steps
(keyed quota measured live: x-ratelimit-limit 500/hour — ample for
incremental ETL and the ~205-page weekly proceedings walk; a full monster
rewalk could still cap, retries span it). Fallback for emergencies:
`ECFS_USE_KEYED=0` forces keyless. Verified: keyed + keyless both return
17-108 through the pinned client; tests 99/99 (tests/test_keyed_path.py).
Keyed and keyless response schemas are identical (D4 parity re-confirmed).

**D60 — ARG_TYPES gains `assumption_challenged` (owner, gold-review finding,
2026-12-05).** Reviewing pilot gold surfaced a taxonomy gap: an argument that
denies the reliability of a premise/projection in the record or another
party's reasoning (an undercut — e.g. "the business case assumes devices
operate in low-GPS-use areas, but there is no certainty that will be the
case") fits none of the 20 extract-v1 types: not interference (asserts no
interference), not disputed_information (disputes no stated fact), not
conflicting_interests (no clash of stakes). Owner selected the name from
candidates; `concept_challenged` held back (overlaps lacks_clarity /
disputed_information — revisit only if gold notes cluster on
framing/definition challenges). Amendment: ARG_TYPES +`assumption_challenged`
(21 types), EXTRACTOR_VERSION extract-v1 → extract-v2, extraction prompt
gains a gloss line for the new type. Gold labels may use it immediately;
pilot predictions remain extract-v1, so eval will count the class as
recall misses — an honest measurement, not a defect. Phase G full run uses
extract-v2. Tests 99/99 (schema + version assertions updated).

**D61 — ARG_TYPES gains `recommendation` (owner, gold-review finding,
2026-12-05).** Second taxonomy gap from the pilot gold review: arguments
whose claim IS a proposed action/showing/procedure (e.g. NTIA: condition
1610-1660 MHz authorizations on specified showings) had no type — the schema
parks the bottom-line ask in position.recommendation (single-valued), but
filings propose multiple discrete actions per issue, each with its own
supporting quote. Amendment: ARG_TYPES +`recommendation` (22 types, still
extract-v2 — v2 has not been deployed to any run yet), prompt gloss pins the
boundary: only when the claim names an action to take, never for arguments
that merely support an ask. Design note for Phase D/E: when loading
extract-v2 extractions, `recommendation`-typed argument claims should feed
Recommendation-node canonicalization alongside position.recommendation
(currently reasons-only); revisit at the Phase G load.

**D62 — Quote-first arguments (owner, supersedes the claim layer,
2026-12-05).** Gold review caught claim drift: the LLM's paraphrased
`claim` asserted mechanisms and judgments beyond its verbatim quote (NextNav
Part 15 example: quote said only "this model does not reflect how Part 15
technologies are typically deployed"; the claim added a topology mechanism
and an "overstating interference" judgment). The claim was the one stored
artifact where interpretation was the fact — contrary to the project's
provenance doctrine. Decision: arguments become QUOTE-FIRST (extract-v3):

- `Argument = {arg_type, quote (verbatim span), page, chunk_id}`. No `claim`,
  no model self-reported `confidence` (uncalibrated decoration — dropped).
- Span policy: LLM SELECTS which sentence(s) carry the argument, constrained
  to sentence boundaries; boundary + subset checks are mechanical
  (validate: span ⊆ chunk, starts at sentence start, ends at terminal
  punctuation). LLM selects, code verifies.
- `position.recommendation` likewise becomes a quoted span object
  {quote, page, chunk_id} — the filer's own words for the proposed action.
- Canonicalization (Phase D, at load time): stella span embeddings for
  recall + bge-reranker cross-encoder pair scoring for precision, clustered
  within stance; purity validated against owner-labeled same/diff pairs
  (ER review-queue pattern reused). Same-family discipline (D54).
- Summaries (Phase F): EXTRACTIVE quote mosaics — representative verbatim
  spans per argument cluster, by stance, with filer lists and counts. No
  stored synthesized prose; interpretation belongs to the consumer
  (Hermes/owner) at read time.
- Any future LLM judge = triage only: versioned rubric in-repo, agreement
  measured against owner gold each run, demoted on drift. Humans adjudicate.

Round-1 pilot gold worksheets (claim-shaped) are archived to
`/mnt/data/_ECFS_/gold/25-110-round1-claims/` (owner-reviewed files
preserved per D47 discipline); fresh quote-first worksheets regenerated
after extract-v3 re-extraction.

**D63 — Arguments get a verbatim claim span (owner, supersedes D62 shape,
2026-12-05).** Owner review of extract-v3 output observed that the extracted
spans are premises/evidence (measurements, standards, technical findings
supporting an issue) while the argument they support is never stated — the
conclusion was lost when the paraphrased `claim` field was removed (D62).
Amendment (extract-v4), keeping quote-first discipline:
- `Argument = {arg_type, claim_span {quote,page,chunk_id},
  evidence_spans [{quote,page,chunk_id}, ...]}`. The claim_span is the
  filer's own sentence asserting the point (concludes, evaluates, urges,
  warns — not mere data); evidence spans are optional verbatim grounds.
  Every span validated as before (verbatim subset + sentence/line boundary).
- Strict-with-flagging: an argument without a valid claim_span is a
  validation error — never silently dropped; the eval counts how often the
  model cannot find one (span-selection quality signal).
- No paraphrase anywhere: conclusions are quoted, not composed. Old (v1/v2)
  = paraphrased claim + evidence; v3 = evidence only; v4 = verbatim claim
  + optional verbatim evidence.
- Recommendation span unchanged from D62.
- v3 pilot gold worksheets purged (unreviewed, superseded same day);
  round-1 claim worksheets remain archived at
  `gold/25-110-round1-claims/` per D47 discipline.

**D64 — Extraction recall fix (owner-ordered NTIA review, 2026-12-05).**
Owner review of `1030622877502` (NTIA's 42 KB, 81-chunk D2D letter) found
v4b captured 1 position (I08), 2 arguments, 0 recommendations in a filing
with ~6 issue positions, ~12-18 arguments, and 2 explicit recommendation
spans. Two root causes, both confirmed in code: (1) **candidate coverage**
— `top_k=4` per issue × 38 issues, round-robin deduped to 31 of 81 chunks
(the cap of 40 never bound; per-issue k did), so ~62% of the letter never
reached the model; (2) **prompt conservatism** — the KDB-guidance
recommendation chunk (7931) and the "30 dB difference" claim chunk (7918)
were in the candidate set yet emitted nothing; the "only include issues…"
+ "omit" framing let the model conflate "no perfect claim span" with "drop
the position." Fix: candidate selection now passes ALL chunks for filings
≤ cap (default 100) directly (natural order; vector selection only for
longer filings, k=8); prompt now requires including EVERY issue the filing
addresses and states that a position may have zero arguments — never drop
a position to avoid an imperfect span (argument-level strictness
unchanged). Validation/boundary/claim requirements unchanged. Re-extract
pilot; NTIA is the recall spot-check.

**D64 addendum — mode + shape fixes (2026-12-05, same session).** Full
coverage exposed a second failure: the 61K-char NTIA prompt made thinking
mode exhaust the output budget during reasoning (73K chars of reasoning,
empty content). Measured on NTIA: thinking@16k -> empty (parse_error, 0
positions); thinking@32k -> 1 position; **no-thinking -> 10 positions in
22s** — the reasoning path itself under-extracts on a selection task whose
grounding is already mechanical. Decisions: extraction default is
no-thinking with thinking as the parse-failure fallback (max_tokens default
32768); parse failures are now flagged into validation_errors instead of
scoring as zero positions; span SHAPES are hydrated mechanically
(`normalize_extraction_spans`: bare-string claim_span/evidence/recommendation
-> {quote,page,chunk_id} via exact chunk-text match; never invents text);
position vs argument requirements decoupled (a position may have zero
arguments). Result on NTIA: 10 positions / 15 arguments / 3 recommendation
spans (I09, I11, I12, I21, I23, I30, I31, I33, I34, I35), 1 validation
error. Pilot re-extracted with final config; gold worksheets rebuilt after.

**D64 addendum 2 — gold/eval methodology + final pilot state
(2026-12-05).** The pre-existing prefill logic silently dropped positions
with any validation error, which would have hidden model errors from the
eval (precision inflated, recall unmeasurable). Gold prefill now includes
ALL model positions, each carrying `prefill_errors` (per-position
validation output) as reviewer hints; `evaluate_extraction` scores all
model positions (valid_position_indices no longer filters). Validation
remains loud in extraction JSON but is a review aid, never a silent filter.
Final pilot state: 25 files, **320 positions, 501 arguments, 83 positions
carrying prefill_errors (26%), 1 zero-position filing**; NTIA
(1030622877502): **9 positions, 24 arguments, 4 recommendation spans** (was
1 position / 2 arguments / 0 in v4b), incl. I09/I11/I12 positions and the
7931 gather-information ask captured. Remaining error mix after span
snapping: ~96 not-in-source spans (model paraphrase — reviewer deletes/fixes
in gold), ~41 boundary (snapped where mechanically possible). Tests
106/106.

**D65 — Reasoning-effort A/B for extraction (owner directive, 2026-12-05).**
The GPU host vLLM endpoint accepts `reasoning_effort` ∈ {off, low, high,
xhigh} ("medium" → HTTP 400). Measured on the 3-filing test set
(1030622877502 / 100100979276 / 104280476117508): low collapses recall
(NTIA 1 position); no-thinking (D64 default) is fast but under-extracts on
two of three; **xhigh is decisively best** — NTIA 10 positions/30 args/0
errors, oneNav 11/25/0, Neology 15/37/0 (all clean spans, no parse
failures, no fallbacks). A full 25-filing xhigh batch is generated into
`enrichment/25-110-xhigh/` with gold worksheets at
`gold/25-110-xhigh/` for A/B comparison against the current
`gold/25-110/` batch (no-thinking). `lib/llm.chat` gained
`reasoning_effort`; `extract_positions.py` gained `--reasoning-effort`
(primary mode: thinking at that effort, fallback no-thinking on parse
failure) and `--out-dir`; `prepare_gold.py` gained `--extractions-dir`.
Production default stays no-thinking until the owner compares batches;
if xhigh wins, flip the default to `reasoning_effort=xhigh` (the owner's
standing xhigh directive for reasoning calls, V2_TEXT_ENRICHMENT_SCOPE
§2) and regenerate the production extraction set.

**D65 addendum — batch comparison results (2026-12-05).**
Full 25-filing xhigh batch: **243 positions / 499 arguments / 3 flagged
(1%)** / 1 zero-position filing (same thin individual comment as the
no-thinking batch). Current no-thinking batch: **319 positions / 499
arguments / 83 flagged (26%)** / 1 zero. Issue distributions healthy in
both (all 38 issues; no I01 concentration). Neither mode dominates:
xhigh has a long-filing bail mode — four filings (10428207122908 NextNav
155 chunks, 1042865931387 SIA 55, 10428285655685 CARMEN+ 155,
1042846153376 GPSIA 172) collapse to a single generic I01 position —
while no-thinking over-extracts long filings (38 positions, 10-13
flagged) and under-extracts others (Neology 52 chunks -> 1 position).
Equal argument totals (499) suggest both modes find the same underlying
argument content but group it differently. Recommendation: xhigh is the
cleaner gold base; the four long-filing bails need windowed extraction
(or per-filing mode selection) before full review. Owner compares
batches; production default unchanged pending that decision.

**D65 addendum 2 — xhigh is the workflow default (owner decision,
2026-12-05).** Owner reviewed the comparison batches: xhigh output is
"meaningably better" than Thinking=False. `extract_positions.py
--reasoning-effort` now DEFAULTS to `xhigh` (no-thinking remains the
parse-failure fallback; `--reasoning-effort off` for the old path).
Adopted xhigh batch: `enrichment/25-110-xhigh/extractions/` +
`gold/25-110-xhigh/` (25 worksheets). The older default dirs
(`enrichment/25-110/extractions`, `gold/25-110`) remain as the
no-thinking baseline for the owner's side-by-side review.

**D66 — Bedrock Ergo 1.0 A/B (owner request, 2026-12-05; not adopted).**
Wired Amazon Bedrock Converse: `ECFS_LLM_PROVIDER=bedrock`, model
`us.amazon.ergo-1.0` (inference profile; base `amazon.ergo-1.0`), region
us-east-2 from ~/.aws/config, key from pass `aws/bedrock_inference_key`
(via lib/secrets, never logged). `lib/llm.bedrock_payload/chat` handles
the Converse shape (system list, content blocks, inferenceConfig
maxTokens only — Ergo rejects `temperature`); extractor label records
the Bedrock model id; `tests/test_llm.py` covers payload conversion.
Findings: Ergo reasons by default with REDACTED reasoning and no honored
control (all additionalModelRequestFields variants ignored); needs
32K-64K output budget (Neology completed only at 64K: 24 positions, 6
errors) and runs ~3.5-4 min/filing. 3-filing results: NTIA 9/0, oneNav
11/0, Neology 24/6 (vs xhigh 10/0, 11/0, 21/0). Owner declined the full
25-filing batch; Ergo is kept for on-demand A/B only, xhigh Qwen4 stays
the workflow default. Ergo outputs preserved:
`enrichment/25-110-ergo/extractions/` + `gold/25-110-ergo/` (3
worksheets).

**D67 — qwen38-flashnext-nvfp4 A/B on :8007 (owner request,
2026-12-06; not adopted).** Tested `qwen38-flashnext-nvfp4` (vLLM,
GPU host:8007, 256k ctx, 4-way concurrent request capacity) on the same
3-filing set with full-coverage prompts and xhigh reasoning. Wiring:
`ECFS_LLM_URL=:8007`, `ECFS_LLM_MODEL=qwen38-flashnext-nvfp4`,
`ECFS_NO_VECTOR_CALLS=1` + `--cached-vectors-only` (no :8003/:8004 calls
during the batch), `--shard I N` support for concurrent workers, 4
concurrent requests verified against the endpoint. Results:
NTIA 1 position (vs xhigh 6), oneNav 23 (vs 11), Neology 1/1-error (vs
21). Mixed: short-filing over-extraction (23 positions from a 16-chunk
slide deck) and long-filing bail to a single generic position (NTIA I07,
Neology I01) — the same long-context selectivity failure seen with
Qwen4 xhigh, worse here despite 256k ctx. Not adopted; xhigh Qwen4
remains the workflow default (D65 addendum 2). The 4-shard full-docket
run was aborted before any writes; only the 3-filing comparison set was
produced (`enrichment/25-110-qwen38/`, `gold/25-110-qwen38/`). Open
option: windowed extraction for long filings is the remaining lever
across all three configs.

**D68 — Windowed extraction for long filings (EXPERIMENT; owner-approved
design, 2026-12-06).** The long-filing bail (NTIA 81 chunks -> 1 position;
Neology/SIA/GPSIA/CARMEN/NextNav long filings -> 1) is attention
dilution, not context capacity. Implementation in
`tools/extract_positions.py` + `lib/windowed.py`: filings over
`--window-threshold` 50 chunks split into ~20,000-char windows at chunk
boundaries with 2-chunk overlap; each window extracts independently with
the same prompt/issue spine/full visibility within the window;
per-window files (`extractions/<sid>/w###.json`) are resumable and merged
into the filing record. Merge rules: positions merge by (issue_id,
stance) with argument/evidence dedupe; the same issue with different
stances stays as separate positions flagged `stance_conflict` (owner
decision: keep both + flag, never majority-vote); validation re-runs
against the FULL filing text; `windows`/`window_index` provenance
preserved. Windows extract concurrently (`--window-concurrency`, default
8). Test results: NTIA 6->15 positions (1 error), NextNav-155 1->16 (1),
SIA-55 1->22 (0), GPSIA-172 1->52 (0), CARMEN-155 1->38 (43 fabricated
spans flagged; 20/38 positions valid), Neology-52 NOT windowed (49
Qdrant chunks after noise exclusion <= 50 threshold — a threshold
artifact; rerun variance 1-vs-21 on the same config). Citation healing
at merge reassigns a mis-cited span when exactly one filing chunk
contains it (never invents text). Gold for the 6:
`gold/25-110-windowed/`. **Status: EXPERIMENT — not a production
replacement until it beats the single-prompt baseline on reviewed gold.**

**D69 — Retrieval-driven extraction + evaluation hardening (EXPERIMENT;
2026-12-06).** Two parts. (a) Retrieval prototype
(`tools/extract_retrieval.py`): per issue, Qdrant top-k chunks by cached
issue vector, one small prompt per (filing, issue), no embedding/reranker
calls; 6-filing result: 198 positions (87% of all 228 issue-filing
pairs — leading-question bias), 641 arguments. Evidence coverage of
spans found by full-read/windowed extraction: 14% at k=6, 25% at k=12,
38% at k=24, 63% at k=48 — issue names are abstract queries; top-k
either misses the evidence or approaches full-read cost. Verdict (b)
evaluation harness rebuilt BEFORE any score is trusted
(`tools/evaluate_extraction.py`): gold rows filtered to
`review_status == 'reviewed'` only; metrics split into detection
(issue_id), stance (on detected issues), argument-type micro P/R/F1
(on detected issues), recommendation match, span validity/boundary,
zero-error rate; multiple `--extractions-dir` candidates score against
the SAME reviewed rows. Retrieval candidate sets now persist
(`retrieved_chunk_ids` fallback in the merger — a bug had made them
empty). `tools/measure_retrieval_coverage.py` checks reviewed gold
claim/evidence/recommendation chunk ids against each issue's candidate
set. Result on the ONE active reviewed row (oneNav 100100979276, gold
`25-110-xhigh`): claim coverage 69.6% (16/23), evidence 77.8% (7/9),
recommendation 40% (2/5) at k=6; harness sanity on that row: xhigh
1.0/1.0/1.0 (prefill source — circular, not a gate), no-thinking
detection F1 0.167, Ergo 0.909 (arg-type F1 0.458), qwen38 0.647
(arg-type 0.294), RAG 0.462 (arg-type 0.400). **N=1 reviewed row: these
are smoke numbers, not gates.** D68 and D69 remain EXPERIMENTS pending
more reviewed gold; production default stays Qwen4 xhigh. Tests 121/121.

**D70 — Validator flags circular/non-independent evidence (2026-12-07).
Model/schema frozen. `lib/extract_schema.py` gains three deterministic
checks in `validate_position` (helper `_evidence_independence_errors`):
evidence normalize-equal to the same argument's `claim_span` ->
"duplicates claim_span (circular evidence)"; evidence normalize-equal to
the position's `recommendation` -> "duplicates recommendation (circular
evidence)"; evidence normalize-equal to an earlier evidence span in the
same argument -> "duplicate evidence span (circular evidence)".
Comparisons use `norm_quote` and require both normalized quotes non-empty;
non-dict/missing claims are skipped (already flagged missing claim_span);
spans are never removed or mutated (D63 strict-with-flagging preserved).
Motivating counts on `gold/25-110-xhigh` (25 files): 15 claim / 3
recommendation / 1 sibling; reproduced on 100100979276 I01:
`argument[0].evidence_spans[0] duplicates recommendation (circular
evidence)`. Adjacent observation, NOT enforced: `claim_span` ==
`recommendation` occurs in the same file (I29/I30) but involves no
evidence span. Downstream effect: the eval's zero-error rate will shift.
Tests 127/127.

**D71 — Full-filing span snapping (non-destructive; extends D62/D64,
 2026-12-07).** Owner review of `104280476117508` (Neology) found spans
clipped at chunk edges: the chunker is double-spaced-PDF aware only by
accident (blank lines between every body line), so chunks are ~51 words and
~20-27% of model spans start/end mid-sentence. `span_at_boundary` treated
`start == 0` / `end == len(chunk)` as sentence boundaries, so these passed
validation. Decision: snap spans to sentences in the FULL filing, without
re-chunking yet (re-chunk invalidates the two reviewed files' chunk_ids):

- `lib/extract_schema.py`: `snap_span_to_document` expands a mid-sentence
  span outward across chunks; it only joins a boundary when the next text
  looks like a continuation (lowercase start or previous word in a
  continuation set), skips citation/footnote chunks, and leaves
  line-structured (bullet/slide/table) chunks untouched. `norm_quote`-stable
  `find_quote` replaces the old fragile whitespace regex. Cross-chunk spans
  carry `chunk_ids[]` (content chunks in reading order, interleaved citations
  excluded) and `page_end`; `chunk_id` remains the start chunk for backward
  compatibility.
- Validation: `_validate_quote` accepts a `chunk_ids` span when the quote is
  contiguous and sentence-bounded in the joined cited chunks, and keeps the
  legacy single-chunk path. Snapping never heals a wrong citation/page
  (validation still flags those; `lib/windowed.heal_citation` remains the
  explicit repair path).
- `tools/resnap_gold.py`: dry-run by default; `--write` backs up the gold
  directory; `--status` limits writes. Applied to the 23
  `prefill_unreviewed` worksheets only; the two reviewed files are untouched.
- Result on `gold/25-110-xhigh` (25 files, 919 verifiable spans): true
  edge-fragment spans 209 (22.7%) -> 93 (10.1%); Neology 54/113 (47.8%) ->
  6/113 (5.3%). Prose residual is ~2.6%; the remaining ~69 are slide/bullet
  chunks (line boundaries, not prose) deferred to paragraph chunking.
  Non-circular validation errors unchanged (4 -> 4); +10 D70
  circular-evidence flags exposed (claim and evidence were two halves of the
  same sentence).
- Tests: 51 relevant pass (schema/prepare/eval/windowed/extract_positions;
  integration tests excluded). Phase 2 (paragraph chunks: one paragraph,
  merge <40w, split >300w; slide/table/figure chunks preserving newlines)
  remains pending and will regenerate chunks + Qdrant + extractions.

**D72 — Paragraph chunking for prose filings (2026-12-07).** D71 healed
spans but the underlying chunks were still 3-line fragments: the PDFs are
double-spaced (blank line between every body line), so blank-line paragraph
splitting produced ~51-word chunks cut mid-sentence. The prose chunker is
rewritten (`tools/chunk_filing_texts.py`):

- Paragraph recovery uses indentation + terminal punctuation, not blank
  lines; consecutive heading lines start a paragraph (kept as section
  context). Paragraphs are merged to a 40-word floor and split at sentence
  boundaries (max 300 words, overlap 0 so filing text reconstructs exactly
  for D71).
- Cross-page carry: a body paragraph cut by a page break is joined with the
  next page's first body paragraph (e.g. Neology "...would be worse" |
  "for the public...").
- Chunk classes: `body`, `bullet`, `slide`, `table`, `figure`, `footnote`,
  `numbered`. Bullets/slides/tables/figures preserve line breaks (line, not
  prose, is the boundary). Slides are page-level (bullet glyphs anywhere, or
  deck-like pages with no terminal punctuation); footnotes are emitted last
  per page so bibliography never interleaves with body. Citation-only scraps
  ("Id.", "HFR Study at 3.") are dropped.
- `split_long` uses an abbreviation-aware sentence splitter (U.S., No.,
  Inc., D.C., Id., etc.). Defaults: `--max-words 300 --overlap 0`.
- Result on the full 25-110 docket: **7,896 chunks** (was 8,905), body
  chunks median **89 words** (was 59), body chunks starting lowercase
  **10.6%** (was 26.3%), ending non-terminal **11.3%** (was 52.1%),
  mid-sentence boundaries **1.7%** (was 21.1%). Residual non-terminal body
  pieces are TOC/signature/URL blocks and max-length page-spanning sentences.
- Rerun: backed up chunks/extractions/gold
  (`*-preparagraph-20261207-190614`), re-chunked, re-indexed
  `fcc_25_110_trx` with `--reuse-vectors` (7,870 points), re-extracted the
  25 pilot filings xhigh into `enrichment/25-110-paragraph/`, and regenerated
  worksheets at `gold/25-110-paragraph/` (D71 snap runs in `prepare_gold`;
  resnap dry-run is idempotent).
- New gold: **383 positions / 1,349 arguments / 2,387 spans**, only **5
  cross-chunk spans** (paragraph chunks reduced the need), **74 validation
  errors** (mostly not-in-source/paraphrase in the windowed technical
  filings CARMEN+/NextNav reply; 3 circular-evidence), 0-error filings
  dominate. Neology: 27 positions / 60 args / 0 errors (old: 21/54).
  Long-filing windowed extraction now produces real coverage (e.g. NextNav
  31 positions, GPSIA 57) rather than the old 1-position bail. The larger
  argument counts are candidates for owner review, not a quality gate.
- **Recall caveat (max-words=300):** two short filings regressed because
  their paragraph chunks are now large selection units: oneNav Comments
  (`1042804249261`) 12 -> 1 position, CARMEN+ one-pager (`10425287673958`)
  9 -> 1. A `--window-threshold 20` trial on oneNav restored 31 positions /
  95 args, and all 33 validation errors there were boundary-only (D71-
  healable) — so this is selection-unit size, not paragraphing. Test
  re-chunk at `--max-words 150`: oneNav Comments 39 -> 55 chunks (crosses
  the 50-chunk windowing threshold), CARMEN+ one-pager 6 -> 7, Neology
  24 -> 33, docket 7,896 -> 9,634 chunks (body median 82w). Recommended
  retune before adoption; max=300 is the current stored batch.
- Tests 56/56 relevant (chunker regression, schema, prepare, eval, windowed,
  retrieval coverage).

### D73 (2026-12-12) — Codebase audit, 3-tier foundation consolidation, Research API fixes, and v3 archival
- **Purpose confirmed (owner):** ETL, enrichment, and warehousing substrate
  (Neo4j + Qdrant + append-only raw cache) to power a purpose-built Hermes
  research agent and automated daily cron policy reports.
- **Architectural consolidation (Option A):** standardize production on three
  tiers — (1) v1 Neo4j metadata + truth spine + unified identity, (2) Qdrant
  semantic retrieval (`*_trx`), (3) v2 structured policy enrichment
  (`Issue`/`Position`/`Recommendation`/`Argument`) for priority dockets.
- **v3 archived (not deleted):** moved v3 `lib/{entity_registry,roles,web_verify}.py`,
  `load/{load_v3_graph,load_doc_graph}.py`, 15 v3 `tools/*.py`, `sandbox/`,
  `fcc_doc_graph_triage/`, `test_mention_provenance.py`, and 3 v3 docs into
  the private v3 archive (later removed from the public repo) via `git mv`
  (`610b036` + docs commit). `lib/normalize.py`
  (`identity_key`) and `tools/verify_lawfirms.py` remain in production. Known
  v3 defects are documented in that private archive README for future surgical revival.
- **Production bugfixes (`load/research_api.py`, `queries/10-shared-counsel.cypher`):**
  fixed 3 broken `REPRESENTED_BY` Cypher queries (`/rulemaking/{key}/dossier`,
  `/filer/{name}/profile`, `/coalition/{seed}`), removed dead placeholder query,
  filtered blank `Filer {norm_key: '', kind: 'law_firm'}` (logged as W12 in
  `DATA_MODEL.md`), switched GDS projections to per-request UUID names, and
  wrapped `gds.graph.drop` in `try/finally`. Restarted `ecfs-research.service`;
  `tests/test_service.py` 7/7 pass, offline suite 147/147 pass (`pytest.ini`
  scopes discovery to `tests/`).
- **Documentation overhaul:** rewrote `README.md` and `docs/CHECKPOINT.md`,
  added `docs/ROADMAP.md` (P1: `Filing`/`Filer` & law-firm identity quality),
  updated `docs/ARCHITECTURE.md` and `docs/DATA_MODEL.md` (removed stale W1–W3
  notes, refreshed live counts via `tools/sync_doc_counts.py`).

### D74 (2026-12-12) — P2 v2 load (`25-110-paragraph`) & end-to-end Express filing purge
- **V2 `extract-v4` loader compatibility & load (P2):** updated
  `tools/canonicalize_recommendations.py` and `load/load_enrichment.py` to
  handle both legacy flat fields and `extract-v4` span dicts
  (`recommendation.quote`, `claim_span.{quote,page,chunk_id}`). Loaded
  `25-110-paragraph` into Neo4j: 38 Issues, 355 Positions, 1,130 Arguments,
  182 Recommendations; W9–W11 pass against real nodes; `:8005` v2 endpoints live.
- **End-to-end Express filing purge (owner directive, W13):** empirically
  probed ECFS `express_comment=0` (confirmed working on both `/filings` and
  `aggregations=filingstatus_description`). Updated `fetch/fetch_filings_docket.py`
  to pass `express_comment=0`, `load/load_filings.py` to skip `express_comment == 1`
  and drop the retired `ecfs-filing-text` hash block, and `tools/validate_graph.py`
  to reconcile standard filings only and assert `W13 no-express-filings`. Purged
  317,273 express `Filing` nodes and pruned 165,432 orphan express-only `Filer`
  nodes from Neo4j.
- **Hermes contract active:** refactored `docs/HERMES_AGENT_CONTRACT.md` to v1.0.

### D75 (2026-12-13) — North Star Active Regulatory Radar & 47 CFR § 2.106 Allocation Table Anchor
- **North Star codified (`docs/NORTH_STAR.md`, `docs/ROADMAP.md`):** pivot graph
  priorities toward an active regulatory radar tracking (1) longitudinal FCC
  licensing-philosophy shifts (exclusive vs. shared, Primary vs. Secondary,
  federal-to-commercial migration, LEO/MSS/NTN evolution) and (2) strategic
  Filer stance flips and coalition realignments, with Filers and FCC Actions
  as primary hubs (`REPRESENTED_BY` kept as supporting counsel context).
- **U.S. Table of Frequency Allocations (`47 CFR § 2.106`) as ground truth:**
  eCFR XML carries all 1,478 structured footnote paragraphs (`5.###`/`US###`/
  `NG###`/`G###`) and 25 sub-tables, while the allocation grid itself is GIF
  images in eCFR. Paired automated eCFR Title 47 structure JSON + § 2.106 XML
  footnotes (`fetch/fetch_ecfr_allocations.py`) with deterministic `.docx`
  parsers (`tools/parse_allocation_docs.py`) for FCC OET's `fcctable.docx`
  (band-by-band Federal/Non-Federal PRIMARY/Secondary grid + FCC Rule Parts)
  and `fahf.docx` (FCC Allocation History File, joining directly to Neo4j
  `fr:<document_number>`).
- **Hermes-collaborative taxonomy governance (`taxonomy/`):** drafted versioned
  YAML vocabularies (`W6` FR↔FCC crosswalk, ≤3-level `SpectrumBand` with
  `470–608 MHz` UHF TV priority + all commercial & NTIA federal-review bands,
  `Services/Technologies`, `LicensingPhilosophy`) + `taxonomy/REVIEW_PROTOCOL.md`
  so owner + Hermes can review, revise, and certify before Neo4j load.

### D76 (2026-12-13) — Phase B (`P3.B`): W5 Trust Metadata, Temporal Corporate Lineage (§5.4), and FCC Agency Policy Signals
- **W5 closed (`load/load_truth_spine.py`):** stamped `confidence=0.9`,
  `method='ecfr_part_date_exact'`, and `review_status='heuristic'` on all `438`
  `AMENDED_BY` edges; recorded all `109` ambiguous `(part, publication_date)`
  joins explicitly on `RuleSection.ambiguous_amendments_json` +
  `ambiguous_amendment_count` so agents can report ambiguity honestly.
- **Temporal corporate lineage (`taxonomy/corporate_lineage.yaml`, `load/load_lineage.py`):**
  loaded `11` certified `SUCCEEDED_BY` edges (Sprint→T-Mobile, Clearwire→Sprint,
  BellSouth→AT&T, Bright House→Charter, DISH→EchoStar, Tribune→Nexstar,
  Belo→Gannett→TEGNA, Meredith→Gray, CBS/Viacom→ViacomCBS) with
  `effective_date`, `evidence_url`, and trust metadata, plus `3` rebrand
  annotations and trust-metadata backfill on `40` `JOINT_MEMBER` edges (zero W2
  orphan Filers).
- **FCC Agency Policy & Allocation Signals (`load/load_agency_signals.py`):**
  joined `125` `fahf.docx` Allocation History File orders to live FR `Document`
  nodes (`446` `AMENDS_ALLOCATION_FOOTNOTE` edges), bridged footnote amendments
  through `AllocationSlice` to `SpectrumBand` (surfacing the `2024-04-30`
  SCS/D2D R&O via `NG33A` on `band-600mhz`/`band-700mhz`/`band-800-850mhz`/
  `band-pcs`), and scanned substantive FR titles + `19,860` cached FR abstracts
  to create `1,318` `TOUCHES_BAND` and `733` `SIGNALS_PHILOSOPHY` edges (all
  `11/11` philosophy pillars populated; zero Upper C-Band false double-tags;
  guarded D2D against unlicensed Part 15 titles) with mandatory verbatim
  `evidence_span` + trust metadata. Added longitudinal Cypher templates
  (`queries/12-filer-stance-trajectory.cypher`,
  `queries/13-fcc-band-trajectory.cypher`) and pinned **W17–W19** in
  `tools/validate_graph.py` (`20/20` invariants green).

### D77 (2026-12-13) — Phase C (`P3.C / P3.2`): OBQC Cypher Validator, GraphRAG Endpoint & Active Regulatory-Radar Digest
- **OBQC Cypher pre-validator (`lib/obqc.py`, `POST /cypher/validate`):**
  enforces read-only contract, blocks archived `:FCCDocGraphV3` labels, and
  validates production node labels, relationship types, edge directions, and
  bound node property names with closest-match repair hints.
- **Research API (`:8005`, `load/research_api.py`):** added
  `GET /band/{band_id}/trajectory`, `GET /filer/{name}/trajectory` (requiring
  `>=2` distinct filings to flag a longitudinal stance shift), and
  `POST /search/graphrag` (one-step Qdrant `*_trx` dense search + optional BGE
  rerank + Neo4j hydration of canonical `Filer`, `Proceeding`, `Rulemaking`,
  `SpectrumBand`, `LicensingPhilosophy`, and `Position`).
- **Active Regulatory-Radar Digest (`tools/radar_digest.py`, `P3.2`):**
  deterministic Markdown/JSON digest combining `:8005` health, `validate_graph.py`
  status, substantive FCC band/philosophy drift (excluding W6 PRA/Sunshine
  noise), new standard filings, multi-filing Filer stance shifts, and coalition
  activity. Updated `docs/HERMES_AGENT_CONTRACT.md` & `docs/ROADMAP.md`.

### D78 (2026-12-13) — Firecrawl credit audit, Brave Search adoption, and scrape guardrails
- **Root-cause audit of 100k Firecrawl exhaustion (period ending `2026-12-20`):**
  normal monthly Hermes spend was `2.4k–4.8k` credits; December hit `100,381`
  almost entirely from P1.3 (`tools/verify_filers.py`: `14,381` searches =
  `28,762` cr + `9,505` scraped pages = `~65k+` cr). Three compounding leaks:
  (1) `tools/synthesize_filers.py` only reads `search.jsonl` URLs and **never
  consumes `pages/*.md`** (`0` of `112` P1.3 merges used scraped text; `77/94`
  web merges matched Wikipedia URLs); (2) `pages.json` contained `367` unique
  `.pdf` URLs (`98.5 MB`), billed at `+1 cr/PDF page`, plus `815` demoted
  social/people-search URLs (`656` LinkedIn, etc.) escalating under default
  `proxy="auto"` (`+4 cr/page` stealth); (3) `94.9%` (`10,500/11,069`) of Tier
  2 filers were private citizens yielding only `7` merges (5 of which were orgs
  missed by `ORG_RE`).
- **P1.3 rescoped:** cancelled remaining Tier 2 bulk scrapes and Tier 3
  single-filing individual searches (`18,049`). Future identity verification
  scopes strictly to organizations (`ORG_RE` OR `REPRESENTED_BY` counsel OR
  high-filing non-person filers) and skips junk/person-name patterns by default.
- **Layered web-information stack:**
  1. **Zero-cost primary APIs:** deterministic `identity_key()`, Wikipedia
     MediaWiki API (`en.wikipedia.org/w/api.php` for `0`-credit page/lineage
     text), SEC EDGAR, and direct FCC/FR/eCFR fetches.
  2. **Brave Search API (`lib/brave_search.py`, `pass brave_api`):** live at
     `20 req/s` on `/web/search` and `/news/search`; now the default search
     provider (`--provider brave`) in `tools/verify_filers.py` and
     `tools/verify_lawfirms.py`, plus a Hermes `brave-search` skill so
     interactive research is unblocked immediately.
  3. **Guarded Firecrawl (`fc.py` + harnesses):** `fc.py batch` now defaults to
     `--proxy basic` (no silent 5× stealth escalation) and blocks `.pdf` URLs
     unless `--allow-pdfs` is passed; `verify_filers.py` and
     `verify_lawfirms.py` skip `.pdf`, `DEMOTE`, and generic URLs before
     scraping, fetch Wikipedia directly at `0` credits, and gate Firecrawl
     scraping in `verify_filers.py` behind `--confirm-firecrawl`.

### D79 (2026-12-13) — Full `25-110` standard-filing V2 enrichment, numbered-chunk page fix & vLLM queue concurrency
- **Full docket text/Qdrant sync:** fetched, chunked, and upserted the 2 new
  Dec 10 standard filings (`26110086963` LoRa Alliance, `26110086964` One
  Ministries) into `chunks/25-110/chunks.jsonl` (`7,901` chunks) and Qdrant
  `fcc_25_110_trx` (`7,875` points across all `269` party filings; chunk IDs
  `1..7896` preserved; 3 remaining Neo4j filings are March 2025 FCC-issued
  WTB/OMR documents).
- **Numbered-chunk page bug fixed (`tools/chunk_filing_texts.py`):**
  mid-run audit caught `>60%` of validation errors coming from `page=None` on
  all `9` `class='numbered'` filings (`151` chunks), which created a catch-22
  against `extract_schema.py` and `W10` (`page >= 1`). Updated `clean_body()`
  to preserve `\f` per page and `chunk_numbered()` to emit 1-indexed `\f` page
  numbers (`151 → 0` null pages, `0` chunk ID shifts); refreshed Qdrant via
  `--reuse-vectors`.
- **vLLM queue saturation (`tools/extract_positions.py`):** added dynamic
  filing-level `--workers` thread pool + deadlock-free global `--max-inflight`
  `BoundedSemaphore` (plus atomic state/JSON writes and thread-local Qdrant
  clients) so GPU host `:8009` (`max_num_seqs=8`) stays continuously saturated
  without static-shard tail lag.
- **Full `25-110` extraction & load (`enrichment/25-110-paragraph/`):**
  completed all `269/269` party filings, then ran a 42-filing targeted retry
  (`--workers 16 --max-inflight 20 --window-threshold 20`) covering the 9
  numbered filings + 33 bail suspects (`35/42` upgraded, `+488` valid
  positions, errors `846 → 480`, valid rate `91.0% → 94.5%`, `219/269`
  zero-error filings). Batched `canonicalize_recommendations.py` embeddings
  (`64`/batch) → `1,698` canonical recommendations. Backed up Neo4j
  (`neo4j-20261213-172206.dump`) and loaded via `--replace-docket`: **38
  Issues · 3,825 Positions · 9,077 Arguments · 1,698 Recommendations**
  (`265/269` party filings with ≥1 Position). Verified `validate_graph.py`
  `20/20`, `tests/test_service.py` `7/7`, offline `pytest` `209/209`, and live
  `:8005` `/filer/{name}/trajectory` (`NextNav` 347 pos / 8 shifts; `GPSIA` 86
  pos / 11 shifts).

### D80 (2026-12-13) — End-to-End Docket Orchestrator (`run_docket_pipeline.py`), Composite Petition+PN Anchors & `MB 26-263` Pilot
- **Commission-document detection (`lib/normalize.py:is_commission_document`):**
  detects EDOCS-injected FCC/Bureau releases where ECFS emits
  `is_staff_upload=0` (e.g., `DA-26-1000` in `26-263`, plus `2,884` historical
  releases) via `FCC-`/`DA-`/`DOC-` release prefixes, `flag_public == 'N'`, or
  `docs.fcc.gov` attachment URLs while guarding `31,450` `id_edocs` party
  filings and RIPS bare-number party comments. Wired into `load_filings.py`,
  `fetch_filing_texts.py`, `load_bureaus.py`, and docket-scoped
  `load_staff_docs()`.
- **Multi-attachment fetch & salvage (`fetch_filing_texts.py`, `ocr_salvage.py`, `docx_salvage.py`, `lib/manifest.py`):**
  eliminated attachment-loop truncation (`break` → `continue`) so failing
  attachment `k` never drops attachments `k+1..N`; added shared `(sid, n)`
  manifest deduplication (`lib/manifest.py`); fixed `ocr_salvage.py` to OCR
  every low-signal attachment per filing without clobbering mixed quarantines;
  and added `tools/docx_salvage.py` (`pandoc`) for magic-check `.docx` uploads.
- **Bureau-aware chunk citations & manifest deduplication (`tools/chunk_filing_texts.py`, `tools/prepare_gold.py`, `tools/extract_positions.py`):**
  replaced hardcoded `"WT Docket No."` with auto-resolved bureau codes (e.g.,
  `"MB Docket No. 26-263"`), expanded `SUBJECT_RE` to all FCC bureau prefixes
  and Petition/PN headers, and wired `lib.manifest.load_ok_manifest_rows()` so
  retried manifest rows never double-chunk an attachment.
- **Composite anchor discovery (`lib/anchor_docs.py`):** supports
  `fcc_rulemaking` (`NOI`/`NPRM`), `petition_public_notice` (pairing FCC Public
  Notice + all `PET RM` filings chronologically), `petition_only`,
  `public_notice_only`, and `--anchor` manual overrides, with D50
  `/ecfs/documents/` binary URL rewriting and automatic OCR fallback on scanned
  anchor PDFs.
- **Multi-document issue-spine provenance (`tools/extract_issues.py`, `load/load_enrichment.py`, `lib/obqc.py`, `load/research_api.py`):**
  generalized `extract_issues.py` (`--anchor-manifest`, `COMPOSITE_PROMPT`,
  expanded broadcast/carriage/licensing/standards categories, `noi_para=null`
  with `anchor_ref`, `source_doc`, and parse-retry fallback); persisted
  `source_doc` + `anchor_ref` on `:Issue`; registered both in OBQC; and exposed
  them on `GET /issue/{issue_id}/landscape`.
- **Docket-dynamic retrieval smoke queries & canonicalizer dir (`tools/eval_samples.py`, `tools/canonicalize_recommendations.py`):**
  `eval_samples.py` now derives evenly spaced probe queries from
  `enrichment/<docket>/issues.json` by default, and
  `canonicalize_recommendations.py` accepts `--out-dir`.
- **Deterministic stratified pilot sampler (`tools/select_pilot_sids.py`):**
  selects petitions, salvaged filings, genuine multi-attachment filings (using
  deduplicated manifest rows), and round-robin filing types ordered by filer
  activity.
- **Lossless post-enrichment alias merges & non-clobbering `--docket` ER (`load/apply_aliases.py`, `tools/apply_review_decisions.py`, `tools/verify_*.py`, `tools/synthesize_*.py`):**
  `apply_aliases.py:move_member_edges()` now migrates `TAKES_POSITION`,
  `JOINT_MEMBER`, `SUCCEEDED_BY`, and `FORMERLY_KNOWN_AS` before `DETACH DELETE`
  so deferred entity merges are 100% lossless after V2 enrichment;
  `apply_review_decisions.py` accepts `--worksheet` with `synthesize_*.py`
  columns; and `verify_filers.py` / `verify_lawfirms.py` / `synthesize_*.py`
  support `--docket` without clobbering global `filers.json` / `lawfirms.json`
  (reading all daily JSONLs and falling back to Brave `search.json` URLs).
- **Declarative docket registry (`dockets.yaml`, `fetch/fetch_filings_docket.py`):**
  merges `dockets.yaml` (`daily_sync: true`) into `--starter` daily ETL runs
  without duplicates and adds opt-in idempotent enrollment (`--enroll`).
- **Atomic pipeline state & gate store (`lib/pipeline_state.py`):** crash-safe
  per-docket state persistence (`pipeline_state.json`) tracking stage execution,
  human gate approvals (`entity_merges`, `issue_spine`, `pilot_eval`), and
  deferred entity-merge candidate counts.
- **End-to-end orchestrator & autonomous `--incremental` runner (`tools/run_docket_pipeline.py`):**
  9-stage state machine supporting human-gated initial onboarding (exit `10` at
  `issue_spine` / `pilot_eval`, defer-by-default `entity_hygiene`), D79
  single-process dynamic vLLM queueing (`--workers 20 --max-inflight 20` → `8`
  running + `12` queued on GPU host across both pilot and full stages),
  automatic Qdrant `--reuse-vectors` + exact `prepare_chunks` point checks,
  position-level error guards, pre-replace Neo4j backups, `:8005` + GraphRAG
  verification, and zero-blocking `--incremental` delta runs for ECFS monitor
  automation.
- **`MB 26-263` owner ER & cross-docket lineage curation (`aliases.csv`, `taxonomy/corporate_lineage.yaml`, `load/load_lineage.py`):**
  merged `HC2 BROADCAST HOLDINGS` → `HC2 Broadcasting Inc.`, `XGN X1 MOBILE TYCHE MEDIA` → `Tyche Media/XGN Global/X1 Mobile`, `TYCHE MEDIA LLC FOR WCRN LD` (`16-142`) → `Tyche Media`, and `XGN NETWORK` (`25-110`) → `XGN GLOBAL`, plus declarative `JOINT_MEMBER` edges from `TYCHE MEDIA XGN GLOBAL X1 MOBILE` to `TYCHE MEDIA` and `XGN GLOBAL` for cross-docket `/filer/{name}/trajectory` rollups.
- **Anti-bailout repair preservation (`tools/extract_positions.py`, `tools/run_docket_pipeline.py`):**
  pilot spot-check on `26110070329` caught `repair` lazily dropping 22 issues to
  zero-out validation errors; added `_merge_repaired_positions()` so already-valid
  positions from the initial pass are never discarded during repair, and set
  default `--window-threshold 20` in `run_docket_pipeline.py`.
- **Full `MB 26-263` (*5G Broadcast Television*) onboarding & verification:**
  re-extracting the 2 bail filings lifted `26110084898` (`1 → 23` pos, `0` err)
  and `26110070329` (`1 → 22` valid pos); full docket (`29/29` party filings,
  `38` attachments, `fcc_26_263_trx` = `473` points) finished at **`325/327`
  valid positions (`99.4%` valid, `0.6%` pos error rate, `27/29` zero-error
  filings)**, backed up (`neo4j-20261213-192552.dump`), and loaded: **23 Issues
  · 325 Positions · 608 Arguments · 132 Recommendations**. Verified
  `validate_graph.py` `20/20`, offline `pytest` `242/242`, live `:8005` `7/7`,
  GraphRAG hydration, and cross-docket `/filer/{name}/trajectory` (`XGN GLOBAL`
  `112` pos / `5` shifts across `25-110`+`26-263`; `NAB` `104` pos; `Sinclair`
  `39` pos; `One Ministries` `38` pos).
- **Stub `Proceeding` metadata backfill (`load/load_filings.py`, `fetch/fetch_filings_docket.py`):**
  `load_filings.py` now populates `coalesce(p.title, ...)` and
  `coalesce(p.date_created, ...)` from `proceedings[]` on newly walked dockets
  (e.g., `25-168` cross-filed stubs before the weekly `load_proceedings.py`
  timer runs), and `--enroll` backfills missing `bureau` + `title` fields into
  `dockets.yaml` post-fetch.
- **Full `MB 25-168` (*HC2 5G Broadcast LPTV*) operator onboarding verified:**
  operator-run `run_docket_pipeline.py 25-168` recovered `3` scanned PDFs
  (`ocr_salvage`) + `2` `.docx` uploads (`docx_salvage`) (`50/50` party filings,
  `0` quarantined), indexed `713` Qdrant points (`fcc_25_168_trx`), extracted
  `24` composite `DA-25-382` + HC2 Petition issues, and finished at **`365/368`
  valid positions (`99.2%` valid, `0.8%` pos error rate, `47/50` zero-error
  filings)** → **24 Issues · 365 Positions · 685 Arguments · 126
  Recommendations** (`validate_graph.py` `20/20`, `:8005` + GraphRAG green;
  `HC2` `113` pos across `25-168`+`26-263`).
- **`--auto` single-command unattended onboarding (`tools/run_docket_pipeline.py`, `fetch/fetch_filings_docket.py`):**
  added `--auto` (auto-approves `issue_spine` + sets `--skip-pilot` to run
  Stages 0–8 end-to-end with zero human pauses while keeping all quality,
  backup, `20/20` invariant, and `:8005` guards active) and
  `mark_docket_v2_enriched()` so `--enroll` flips `v2_enriched: true` in
  `dockets.yaml` automatically upon Stage 8 completion.

### D81 — Radar Priority Docket Watch: MB 26-263 + MB 25-168; daily digest timer wired

Owner directive (2026-12-13, following the comprehensive MB 26-263 memo):
monitor MB 26-263 (*5G Broadcast Television*, XGN/Tyche Petition, PN DA 26-1000)
and companion MB 25-168 (HC2 petition; consolidation question) in the daily
regulatory radar.

- **Registry (`dockets.yaml`):** enrolled `25-168` (bureau `MB`, daily_sync,
  title "Authorizing Permissive Use of 5G Broadcast as a Transmission Standard
  for Low Power Television Stations") via the tested
  `enroll_docket_in_registry()`; `26-263` was already enrolled (D80). Daily
  starter walk now covers 34 dockets.
- **Digest (`tools/radar_digest.py`):** new `PRIORITY_DOCKETS` constant +
  `query_priority_filings()` + rendered **section 2 "Priority Docket Watch"** —
  owner-designated dockets always listed in full, independent of the global
  `LIMIT 50` in the all-dockets section; later sections renumbered 3–5.
  `render_markdown()` reads `priority_filings` via `.get()` so older report
  dicts still render.
- **Scheduling (`tools/radar_daily.sh` + `ecfs-radar-daily.{service,timer}`,
  systemd --user):** daily at 06:30 (one hour after the 05:30 ETL),
  `--days 1`, writing `/mnt/data/_ECFS_/reports/radar-<UTC-date>.md`; logs to
  `radar-digest.log` / `radar-run.log`; `Persistent=true`. Closes CHECKPOINT
  next-action #1.
- **Verified:** 14-day window renders the three December ex parte notices for
  26-263 (Dec 4 ×2, Dec 10) and a quiet 25-168; full daily run exited 0 with
  `VALIDATION PASSED (20/20)`. Offline pytest 241/243: the two failures come
  from concurrent working-tree test edits (registry-backfill spec in
  `test_dockets_registry.py`; new `extract_docket_entries` import in
  `test_commission_doc.py`) that landed mid-session, are not part of this
  change, and were left untouched and excluded from this commit.

### D82 (2026-12-14) — Full-coverage map-reduce issue extraction, `--auto` coverage gate, LLM startup ramp, `qwen4-35b-a3b-fp8-abliterated` default, and `SB 25-306` V2 onboarding

Owner caught a `25-306` run where `tools/extract_issues.py` printed
`WARN truncating prompt_source from 870,896 to 180,000 chars` and silently
produced 25 issues only from ¶ 16–98 of the 210-page `FCC-25-69` NPRM.

- **Map-reduce issue spine (`tools/extract_issues.py`):** sources above
  `--max-source-chars` (default `180,000`) now split along structural
  boundaries (`split_text_ranges`: headings / form-feed pages / paragraphs,
  `--chunk-chars` default `120,000`, `--overlap-chars` `2,000`) and extract
  concurrently (`--workers` `4`) through `MAP_PROMPT`; results are
  verbatim-grounded against chunk/raw source and consolidated via
  `REDUCE_PROMPT` with `primary_candidate_id` / `merged_candidate_ids`
  (Python resolves exact quote + provenance from map candidates). No
  count-target in prompts — split/merge uses a stanceability test (keep
  separate if a commenter could support one while opposing the other),
  Discussion-over-Intro provenance preference, and explicit drop of bare
  Appendix CFR / IRFA boilerplate. `--no-chunk` refuses silent truncation
  unless `--allow-truncation` is passed; audits written to
  `issues_meta.json` (`strategy`, `coverage_ratio`, `truncated`,
  `chunks_total`/`chunks_succeeded`) and `issue_candidates_map.json`.
- **Unattended gate guard (`tools/run_docket_pipeline.py`):**
  `issue_spine_incomplete_reasons(meta)` revokes non-owner `issue_spine`
  approval and pauses at the gate whenever extraction is truncated,
  coverage < 100%, or a chunk failed.
- **LLM startup ramp (`lib/llm.py`):** process-wide ramp staggers the first
  `ECFS_LLM_RAMP_CALLS=8` calls by `ECFS_LLM_RAMP_INTERVAL=1.0` s to let vLLM
  prefix cache warm; `reset_startup_ramp()` for tests.
- **Model default (`lib/config.py`):** `LLM_MODEL` default changed from
  `qwen4-35b-a3b-fp8` to `qwen4-35b-a3b-fp8-abliterated`, confirmed from
  `GET http://<GPU_HOST>:8009/v1/models` (`max_model_len 1,048,576`).
- **Onboarded `SB 25-306`** (`fcc_rulemaking`, `FCC-25-69` 210-page NPRM,
  `870,896` chars → 8 chunks → `35` Issues [`100%` coverage, `0` warnings]),
  `252/252` party filings (`1` OCR + `3` DOCX salvaged, `1` quarantined),
  `fcc_25_306_trx` = `8,437` pts, `1,894/1,987` valid positions (`95.3%`),
  `5,753` Arguments, `1,463` Recommendations, `35/35` issues hit.
- **Verified:** offline pytest `252 passed`; live `:8005` `7/7`;
  `validate_graph.py` `20/20`.

### D83 (2026-12-14/15) — `MB 25-322` V2 onboarding + `stella-embeddings` bidirectional-attention fix and full `_trx` re-index

- **Root cause of dense-retrieval noise:** `dunzhang/stella_en_1.5B_v5` is a
  bidirectional Qwen2 encoder, but its bundled `modeling_qwen.py` crashes on
  `transformers 5.13.0`, so GPU host `stella_server.py` loaded stock causal
  `Qwen2Model`. Under causal attention + mean pooling the 19-token `S2P`
  prefix dominated short queries (`cos(FCC_law, cookies) = 0.9904` with S2P;
  `cos(FCC_law, "* * *") = 0.9325`), collapsing `/search/graphrag` to the same
  few short/footnote chunks across unrelated queries.
- **Fix on `gpu-host`:** patched `~/Documents/vllm/stella_server.py`
  (backup `.bak-20261214`) to set `layer.self_attn.is_causal = False` on all
  28 layers and replace `create_causal_mask` / `create_sliding_window_causal_mask`
  with `create_bidirectional_mask`; restarted `stella-embeddings.service`.
  Verified live: `NO_S2P cos(FCC_law, cookies) 0.9462 → 0.3024`,
  `S2P cos(FCC_law, cookies) 0.9904 → 0.2050`, `good_faith` vs
  relevant/footnote `0.4225/0.4864 → 0.7223/0.2867`, mixed-length batch
  invariance `0.999925`.
- **Re-indexed everything in the new vector space:** cleared stale
  `.reuse_*.json` caches; re-embedded all 6 `*_trx` collections (`21,700`
  points: `fcc_docs_trx` `3,230`; `fcc_25_110_trx` `7,875`; `fcc_26_263_trx`
  `473`; `fcc_25_168_trx` `713`; `fcc_25_306_trx` `8,437`; `fcc_25_322_trx`
  `972`) and refreshed all 5 `issue_vectors.json` caches. `ws-b8326ca7ee123120`
  (Kilo workspace index) left untouched.
- **Onboarded `MB 25-322`** (`public_notice_only`, `DA-25-961` `26,450` chars →
  `23` Issues), `42/42` party filings (`2` DOCX salvaged, `0` quarantined),
  `fcc_25_322_trx` = `972` pts, `471/488` valid positions (`95.3%`, `0` parse
  errors), `1,226` Arguments, `296` Recommendations, `23/23` issues hit;
  `1` deferred law-firm merge candidate pending review.
- **Verified:** live `/search/graphrag` now returns direct dense/rerank hits
  (`25-322` `0.8008`/`3.95`, `25-306` `0.7615`/`5.25`, `25-110`
  `0.7740`/`4.97`); `validate_graph.py` `20/20`; offline pytest `252 passed`;
  live `:8005` `7/7`.

### D84 (2026-12-15) — Extraction concurrency defaults: 32 running + 20 queued inflight, 6 windows

- **Model server concurrency raised to 32 active slots:** `PipelineContext`
  and CLI defaults in `tools/run_docket_pipeline.py` moved from `--workers 20
  --max-inflight 20` (8 running + 12 queued) to `--workers 52 --max-inflight
  52` (32 running + 20 queued on vLLM); help text updated.
- **Per-filing window concurrency:** default raised from `4` to `6` in
  `tools/run_docket_pipeline.py` and from `8` to `6` in
  `tools/extract_positions.py` (global cap remains governed by
  `--max-inflight`). Tail-case behavior unchanged.
- **Verified:** `tests/test_run_docket_pipeline.py` +
  `tests/test_extract_positions.py` (`17 passed`).

### D85 (2026-12-19) — Locked Topic crosswalk + spectrum band/block mention plan; registry `v2_enriched` parity (W20)

- **Locked design:** `docs/PLAN_TOPIC_CROSSWALK_AND_BAND_MENTIONS.md`
  (GitHub Issue #1). Two orthogonal axes: curated `Topic` over local `Issue`
  nodes (priority/enriched dockets only) and certified `SpectrumBand` terms
  with deterministic `Filing` mention evidence (processed dockets).
- **Scope guardrails:** bands and blocks are one taxonomy layer with inline
  child entries in `taxonomy/spectrum_bands.yaml` (no separate band-plan
  layer); **no ULS data** (no licenses, call signs, auctions, ownership/lease/
  block-holder data); § 2.106 U.S. Table definitions sourced only from cached
  eCFR/fcctable artifacts (no new fetch path).
- **Deterministic mention path:** one shared matching helper (aliases + numeric
  MHz/GHz ranges + certified channel aliases, ambiguity guards) used by both
  extraction (`tools/extract_band_mentions.py`, backfill + incremental hook) and
  the term-generic API `GET /spectrum/term/{term_id}/filings` (no separate
  `/band/{band_id}/filings`; metadata mentions separate/togglable; one evidence
  edge type `MENTIONS_SPECTRUM_TERM` with method/span/provenance/confidence).
- **Phase 0 shipped with the plan PR:** `dockets.yaml` registry aligned to live
  `Issue` spines (`25-306` and pending live additions `16-142`, `22-459`,
  `26-54`); `lib/registry.py` + `tools/validate_graph.py` **W20**
  `v2-enrichment-registry-parity` (`v2_enriched: true` iff docket has `Issue`
  nodes); offline tests `tests/test_registry_parity.py`; stale counts refreshed
  in docs (live: 9 enriched dockets, `252` Issues, `42,373` Positions,
  `83,233` Arguments, `9,777` Recommendations).
- **Deferred:** SQL read-model/semantic-layer (PostgreSQL or SQLite only if
  revived) and unmapped non-priority dockets for the Topic crosswalk.

### D91 (2026-12-26) — Upstream FCC EDOCS / Bureau RSS / Daily Digest & ULS File-Number Ingestion (Issue #16)

- **Closes docket-less Bureau blind spot (supersedes v1 EDOCS deferral in D12 while preserving D12 history):**
  v1 sourced `:Document` nodes solely from ECFS docketed staff uploads (`doc_source='ecfs'`) and Federal Register (`doc_source='fr'`), leaving docket-less delegated-authority Bureau releases (e.g., WTB MO&O `DA-25-535`, *Telesaurus Holdings GB LLC → Progeny LMS, LLC*, ULS File No. `0011022019`, 40 FCC Rcd 4170) invisible.
- **Live-verified FCC endpoints (`lib/fetch.py:fetch_with_headers`, `fetch/fetch_edocs.py`):**
  reuses pinned Akamai headers/pacing/cooldowns plus `x-ratelimit-remaining` awareness across `api2.fcc.gov/api/exp/v1.0.0/edocspublic/rss[/bureaus/{WTB,SB,OET,AU,MB,EB,PSHSB}]`, `www.fcc.gov/edocs/daily-digest/{YYYY/MM/DD,latest}` (rejecting HTTP-200 Drupal `Page Not Found` holiday shells and covering 3-business-day Addenda lag), `www.fcc.gov/edocs/search-results?t=quick&fileNumber=<10-digit>` / `fccda=<da|fcc>&fccdaNo=<YY-NNN>`, `www.fcc.gov/edoc/<guid>`, and official UTF-8 `docs.fcc.gov/public/attachments/*A1.{txt,pdf}` (HTML error-shell guarded). Append-only raw cache under `/mnt/data/_ECFS_/raw/edocs/` with SHA-256 manifests; D31 exit code `2` on transient Akamai/rate-limit warnings.
- **Offline-replayable parser & non-destructive Neo4j loader (`lib/edocs.py`, `load/load_edocs.py`):**
  merges Daily Digest (including Addenda), search cards, `/edoc/<guid>` pages, RSS bureau tags, and `.txt` file-number extractions (header/para-1 for Orders/MO&Os so discussion footnotes never leak; full structured `PurposeFile Number` tables for WTB Transaction Actions PNs). Matches existing `ecfs` `:Document` nodes by normalized `doc_number` / `edocs:<id>` BEFORE creating new nodes so docketed actions (`DA-24-776` → `edocs:404505`, `FCC-25-20` → `edocs:410458`) enrich in place with **0 duplicate `:Document` nodes**, while docket-less actions create `(:Document {document_key:'fcc:DA-...'|'edocs:<id>', doc_source:'edocs'})` with `(:Document)-[:ISSUED_BY {source:'edocs'}]->(:Bureau)`. Strict Principle 6: `IN_PROCEEDING` created ONLY from explicit `(Dkt No ...)` / `Docket/RM:` tokens (never fabricated from ULS file numbers). W19-compliant `TOUCHES_BAND` edges with bare-`PCS` company-name/Narrowband guard.
- **Read-only Research API (`:8005`), MCP sidecar (`:8006`), OBQC, ETL, Radar & Gate `W23`:**
  added `GET /documents/edocs` and `GET /documents/edocs/{doc_number}` (`load/research_api.py`, strictly `READ` session + `.resolve().is_relative_to()` path-guarded local `.txt` ordering-clause/query/file-number excerpting), read-only MCP tools `search_edocs_documents` and `get_edocs_document` (`load/mcp_server.py`, 19 tools total), `ISSUED_BY` + new `Document` properties in `lib/obqc.py` & `tools/sync_doc_counts.py`, daily wiring in `fetch/etl_daily.sh`, Section 6 **"Docket-Less Bureau Actions (EDOCS Daily Digest — WTB / SB / OET / AU)"** in `tools/radar_digest.py`, and **Gate `W23` (`edocs-document-integrity`)** in `tools/validate_graph.py` (`24/24` invariants green).

### D90 (2026-12-21) — Read-only Streamable HTTP MCP sidecar (`:8006`) over Research API (`:8005`)

- **Sidecar architecture (`load/mcp_server.py`, `ecfs-mcp.service`):** thin
  Streamable HTTP (`stateless_http=True`, `/mcp`) MCP server built on the
  official `mcp==2.4.0` Python SDK (`MCPServer`) + shared `httpx.AsyncClient`
  wrapping `http://127.0.0.1:8005`. Keeps `load/research_api.py` as single
  source of truth, isolates `NEO4J_PASSWORD` and filesystem write access from
  `:8006`, and lets MCP restarts happen independently of `:8005`.
- **Full 1:1 tool parity + discovery resources:** exposes all 16 research
  routes + `/health` as **17 read-only tools** (all annotated
  `readOnlyHint=True, destructiveHint=False, idempotentHint=True,
  openWorldHint=False`), plus **4 read-only discovery resources**
  (`ecfs://contract`, `ecfs://dockets`, `ecfs://taxonomy/spectrum`,
  `ecfs://taxonomy/topics`). Strict `urllib.parse.quote(..., safe="")` path
  encoding, clean `ToolError` mapping for upstream `4xx`/`5xx`/timeouts, and
  deterministic JSON-safe truncation (`ECFS_MCP_MAX_RESPONSE_CHARS=48000`) for
  large responses.
- **Auth, rate limiting, concurrency bounds & audit (`lib/mcp_auth.py`,
  `tools/mcp_tokens.py`):** raw ASGI middleware (streaming-safe) providing
  unauthenticated `GET /healthz`, SHA-256 hashed per-user Bearer tokens stored
  at `/mnt/data/_ECFS_/mcp_tokens.json` (`0600`, hot-reloaded on stat change
  for instant revocation via `tools/mcp_tokens.py`), sliding 60s per-token rate
  limits (`60 rpm` overall / `10 heavy_rpm` for `search_graphrag`,
  `run_docket_topic_census`, `get_filer_coalition`), global
  `asyncio.Semaphore(2)` on heavy tools, DNS-rebinding allowlist
  (`TransportSecuritySettings` with optional `ECFS_MCP_PUBLIC_HOST`), and
  JSONL audit logging to `$ECFS_LOG_ROOT/mcp-audit.jsonl` (zero raw tokens
  logged). Generic docs in `docs/MCP_SERVER.md`; host-specific deployment
  runbooks remain outside the public repo.

### D89 (2026-12-19) — Phase 4: term-generic spectrum filings API (`GET /spectrum/term/{term_id}/filings`)

- **Endpoint (`load/research_api.py`):** `GET /spectrum/term/{term_id}/filings`
  with `since`, `until` (`YYYY-MM-DD`, filters `Filing.date_received`), and
  `include_metadata` (default `false` excludes `method='metadata_mention'`).
  Uses shared `SpectrumMatcher.resolve_term_ids()` for canonical term
  resolution and deterministic descendant expansion; unknown term -> `404`;
  invalid date/range -> `400`. Returns term metadata, resolved IDs, filters,
  dockets grouped with deduped filing+evidence records (filing metadata,
  filers, dockets, matched text/verbatim evidence span/chunk/page/method/
  confidence/trust/extractor version/source docket), summary counts/method mix,
  and coverage notes (processed dockets only, express excluded, metadata
  toggle; no ULS/holder data or cross-table relative findings). No separate
  `/band/{band_id}/filings`.
- **Query/OBQC/docs/tests:** saved `queries/18-spectrum-term-filings.cypher`
  (OBQC-validated); offline tests in `tests/test_research_api.py` +
  `tests/test_phase_c.py`; live smoke test in `tests/test_service.py`; docs
  updated (`HERMES_AGENT_CONTRACT.md`, `DATA_MODEL.md`, `CHECKPOINT.md`,
  `ROADMAP.md`, `README.md`, plan marked complete). Service restarted.
- **Live verification:** `/spectrum/term/band-sdars-2320-2345/filings?since=2025-12-19`
  -> 2 dockets (25-306: 5, 26-54: 33), 38 filings, 396 evidence mentions;
  `/spectrum/term/uhf-tv-470-608/filings?since=2025-12-19` expands to T-Band +
  512–608 sub-bands (4 dockets, 8 filings, 15 evidence); unknown term 404.
  `validate_graph.py` 23/23; offline tests tracked `284 passed`; live `:8005`
  smoke tests `9 passed`.

### D88 (2026-12-19) — Phase 3: shared deterministic spectrum matcher + `MENTIONS_SPECTRUM_TERM` evidence

- **Shared matcher (`lib/spectrum_match.py`):** loads certified `SpectrumBand`
  terms (Level 2+), matches certified synonyms/channel aliases by literal
  normalized find with word boundaries, single channel numbers via certified
  channel ranges, and numeric MHz/GHz/kHz ranges (en/em dash, `to`, unit
  conversion). Numeric resolution picks most-specific containing term(s), with
  a conservative overlap fallback (>=40% coverage) so broad sweeps like
  `0-100 GHz` do not spray all bands. Ambiguous aliases (`UHF`, `S-band`,
  `2.3 GHz`) are explicitly guarded. Returns canonical `term_id`, matched
  text/span, method (`numeric_range`/`channel_alias`/`synonym_alias`),
  confidence, and deterministic `mention_id` (docket-scoped).
- **Extraction (`tools/extract_band_mentions.py` + `load/load_band_mentions.py`):**
  backfills and incrementally scans processed docket chunks
  (`chunks/<docket>/chunks.jsonl`); staff/FCC releases included, express
  excluded; writes `enrichment/<docket>/band_mentions.jsonl`. Metadata channel
  (`method='metadata_mention'` from cached raw filing/document descriptions) is
  separate/togglable via `--include-metadata`, default off. One evidence edge
  type: `(:Filing)-[:MENTIONS_SPECTRUM_TERM {mention_id, docket, method,
  matched_text, evidence_span, chunk_id, page, confidence, review_status,
  extractor_version}]->(:SpectrumBand)`; idempotent docket-scoped MERGE/reconcile;
  no ULS/holder fields. Hooked into `tools/run_docket_pipeline.py`
  `stage_load_and_verify` after enrichment load.
- **OBQC/validation:** OBQC allows `Filing -> SpectrumBand`
  `MENTIONS_SPECTRUM_TERM`; `tools/validate_graph.py` **W22** checks mention
  provenance/trust/method/chunk/page/docket, certified targets, standard-only.
- **Live backfill:** `tools/extract_band_mentions.py --all --load` over 9
  processed dockets (`314k` chunks, 220 MB) -> **47,830** edges across 1,617
  filings; 26-54: 2,426 edges across 90 filings / 33 terms (SDARS 284 mentions
  across 33 filings, WCS parent 265, WCS C 18, WCS D 34, WCS A 5, WCS B 4).
  `validate_graph.py` 23/23 (W1–W22); offline tests tracked `281 passed`.
- **Next:** Phase 4 `GET /spectrum/term/{term_id}/filings` using the shared
  matcher resolver + saved Cypher/OBQC/tests.

### D87 (2026-12-19) — Phase 2: certified spectrum band/block taxonomy (inline Level-3 children)

- **One taxonomic layer, no ULS/band-plan layer:** `taxonomy/spectrum_bands.yaml`
  bumped to v1.1 with inline child entries under existing parent bands;
  `SpectrumBand` node layer extended with `level` (1/2/3), `term_kind`
  (`macro_range`/`band`/`sub_band`/`block`), `block_label`,
  `allocations_2_106_slices`, `us_table_footnotes`, `review_notes`,
  `taxonomy_version`. No licenses/call signs/auctions/ownership/lease/holder
  fields; no new fetch path.
- **TV 470–608 MHz sub-bands:** `uhf-tv-tband-470-512` (T-Band; synonyms incl.
  Channels 14–20; NG66/NG149) and `uhf-tv-broadcast-512-608` (Channels 21–36;
  NG5/NG14/NG115/NG149) under `uhf-tv-470-608`; channel boundaries verified
  against 47 CFR § 73.603. Ch 37 (`608–614`) and 600 MHz (`614–698`) stay
  outside the parent.
- **Docket 26-54 terms:** `band-sdars-2320-2345` (non-Federal Broadcasting-
  Satellite slice, US327) and `band-wcs-2305-2360` parent with WCS blocks
  `wcs-a-block-2305-2310-2350-2355`,
  `wcs-b-block-2310-2315-2355-2360`, `wcs-c-block-2315-2320`,
  `wcs-d-block-2345-2350`. Paired A/B sub-ranges and unpaired C/D ranges
  verified against 47 CFR § 27.5(a) (A: 2305–2310 / 2350–2355; B: 2310–2315 /
  2355–2360; C: 2315–2320; D: 2345–2350); US97/US100 footnotes from cached
  § 2.106 slices.
- **Validator/loader:** `lib/taxonomy.py` supports depth ≤ 3 (`term_levels`),
  validates block metadata and source-list fields, checks zero pairwise
  overlap only at Level 2, child containment in parent ranges, and sibling
  non-overlap. `load/load_taxonomy.py` computes levels, stores block/source
  fields, links `HAS_SLICE` for all non-root terms (Level-2+). `load_agency_signals`
  continues to match Level-2 bands only.
- **Live load:** `load/load_taxonomy.py` → 51 `SpectrumBand` (5 macro + 40
  Level-2 + 6 Level-3), 1,039 slices, 342 `HAS_SLICE`, 57 `BROADER_THAN`.
  `tools/validate_graph.py` 22/22 (W15 now checks Level-2+ bounds/slices);
  offline tests `266 passed` (tracked).

### D86 (2026-12-19) — Phase 1: curated cross-docket Topic crosswalk for Issue nodes (Issue #1)

- **Artifacts:** `taxonomy/policy_topics.yaml` — certified vocabulary (4
  topics: `video-market-structure` parent of `mvpd-bargaining-leverage`,
  `mvpd-carriage-requirements`, `affiliate-network-relationship`, max depth 2);
  `taxonomy/issue_topic_map.yaml` — 6 owner-certified mappings over 5
  priority-docket Issues (`25-331:I07`, `25-168:I14`, `25-322:I02/I04/I11`,
  incl. dual-topic `25-322:I11` intersection), no fuzzy auto-assignment.
- **Validation/loader:** `lib/topics.py` validates map shape (required fields,
  topic refs, fixed `match` enum, confidence bounds, duplicate pairs, ≤1
  primary per Issue, reviewer/date), optional issue-id check, and coverage
  report; `load/load_topics.py` creates `:Topic` + `BROADER_THAN` and
  `(:Issue)-[:MAPS_TO_TOPIC {match,primary,confidence,rationale,method:'curated',
  review_status,taxonomy_version,reviewed_by,reviewed_at}]->(:Topic)`,
  refuses uncertified artifacts unless `--allow-draft`, fails loud on unknown
  issue IDs, and reconciles stale curated edges. Local Issue/Position/evidence
  links untouched.
- **API/query/validation:** `GET /topic/{topic_id}/positions` (expands
  descendant topics, groups issues by docket with mapping rationale and nested
  positions/filings/filers), `queries/17-topic-crosswalk.cypher`, OBQC
  `Topic`/`MAPS_TO_TOPIC`/`BROADER_THAN`, `tools/validate_graph.py` W21
  (provenance/duplicate/single-primary; W14 now includes Topic).
- **Live load:** 4 `Topic` nodes, 6 `MAPS_TO_TOPIC` edges, 5/252 Issues mapped
  (247 explicitly unmapped; non-priority dockets deferred). Offline tests
  `261 passed`; `validate_graph.py` `22/22` (W1–W21).

## Probe raw cache

`/mnt/data/_ECFS_/raw/probe/2026-11-28/` — every probe response saved verbatim
(filenames `p-*.json`, `fr-qrr.json`, `fr-full.json`, `ecfr-*.json`,
`edocs.html`). Re-pinning anything: read those before re-hitting the API.
