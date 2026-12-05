# ECFS Knowledge Graph v1 — NOTES.md

Project: local Neo4j knowledge graph of the FCC policy universe (proceedings,
filings, filers, rulemakings, rule sections, statutes, bureaus) with a
Federal Register / eCFR truth spine, daily ETL, read-only research API.

Plan: `/home/eric/.local/share/kilo/plans/1795807766453-ecfs-graph-v1-plan.md` (source of truth).
Code: `~/_ECFS_/` (this dir). Raw cache + Neo4j DB + backups: `/mnt/data/_ECFS_/`.
Raw caches are append-only and never re-fetched by any loader step.

Every decision gets a number. New decisions append; do not rewrite history.

---

## Task-0 empirical probe (2026-11-28, from ers76)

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
simplifies: keyless ecfsapi works today from ers76, so even a missing key does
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

**D13 — FR + eCFR truth spine (live from ers76).**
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
migration: qwen4-35b-a3b-fp8 @ TRX50:8009 (1M ctx, TP2; thinking on by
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

**TRX50 embedding probe (owner authorized 2026-12-05).** TRX50 `:8003` serves
the same `stella_en_1.5B_v5` (the only responder among ports 8001–8008) and is
~2× faster (1.34 vs 0.67 ch/s). But same-text vectors are **incompatible** with
the proven local stella (cosine min 0.60 / mean 0.77 / max 0.92); local
reproduces the stored `fcc_docs` vector at cosine 1.0 while TRX gives only
0.904. Mixing vector spaces would corrupt retrieval against the existing
collections → **index on local stella**; the TRX50 speed is not worth the
incompatibility. (TRX50 stella remains unpatched/broken for vector work — see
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

## Probe raw cache

`/mnt/data/_ECFS_/raw/probe/2026-11-28/` — every probe response saved verbatim
(filenames `p-*.json`, `fr-qrr.json`, `fr-full.json`, `ecfr-*.json`,
`edocs.html`). Re-pinning anything: read those before re-hitting the API.
