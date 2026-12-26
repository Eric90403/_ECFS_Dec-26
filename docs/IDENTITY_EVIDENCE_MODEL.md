# Identity & Evidence Model — design note

**Status:** **ADOPTED & IMPLEMENTED (`D72`–`D80`, 2026-12-13).** `identity_key()` + `NORM_VERSION="2"` (`D72`), standard-only warehouse + v3 archive (`D73`/`D74`), dated corporate lineage & coalition `JOINT_MEMBER` rollups in `taxonomy/corporate_lineage.yaml` (`D76`/`D80`), Brave Search + zero-credit Wikipedia verification (`D78`), and lossless post-enrichment `TAKES_POSITION`/`JOINT_MEMBER` alias merges (`D80`) are live on `master`. The 2026-12-10 empirical probe measurements below are preserved as design evidence.

---

## 0. The question

Can ECFS be trusted as the source of truth for **names** — entities, law firms, people?
The system currently resolves identity from filer strings that human beings type into ECFS
by hand.

## 1. What ECFS actually gives us

Verbatim from a raw 25-110 filing record (`raw/ecfs-filings/25-110/2026-12-07.jsonl`):

```
id_submission = '10306220343078'                        ← stable, per filing
proceedings   = [{ name: '25-110', bureau_code: 'WTB' }] ← the docket
date_submission / date_received / date_disseminated      ← stable
bureaus       = [{ code: 'WTB', name: 'Wireless Telecommunications Bureau' }]
filers        = [{ "name": "Wireless Telecommunications Bureau" }]
lawfirms      = [{ "name": "FCC" }]
```

**There is no filer identifier.** No `filer_id`, no DUNS, no registry number — `filers` and
`lawfirms` are lists of objects carrying a `name` and nothing else. ECFS has no entity table;
identity is a free-text string stored on each filing.

**Conclusion:** ECFS is authoritative for *"this filing exists, by this string, in this docket,
on this date."* It is not an entity registry, and it has no identity to be dependable about.
Identity has to be constructed — and today we construct it from the one field ECFS is least
careful with.

## 2. Measured state of name variance

### 2.1 Across everything we have pulled

Snapshot **2026-12-10 16:18 PST**. The corpus grows nightly via the ETL timers, so these move —
re-run §7 for current values.

| Measure | Value |
|---|---:|
| Dockets pulled (`raw/ecfs-filings/*/`) | 32 |
| Distinct filer strings | **193,159** |
| Distinct law-firm strings | 960 |
| Near-duplicate clusters (>1 raw variant, same normalized key) | **4,926** |
| Raw strings inside those clusters | 10,274 (~5.3%) |

### 2.2 Inside 25-110 alone — one docket, one topic

194 distinct filer strings; **11 clusters of variants**, found without any cross-docket reasoning:

| Normalized | Variants ECFS actually stored | Class |
|---|---|---|
| Wi-Fi Alliance | `Wi-Fi Alliance` · `Wi-Fi Alliance,` | typographic |
| Impinj | `Impinj, Inc,` · `Impinj, Inc.` | typographic |
| WISPA | `WISPA - The Association…` · `WISPA – The Association…` | typographic |
| TERN AI | `TERN AI Inc.` · `Tern AI Inc.` | typographic |
| One Ministries | `One Ministries Inc` · `One Ministries, Inc.` | typographic |
| RAIN Alliance | `RAIN Alliance` · `RAIN Alliance Inc.` · `RAIN Alliance, Inc.` | presentational |
| American Trucking Associations | `…Associations` · `…Associations (ATA)` | presentational |
| Consumer Technology Association | `…Association` · `…Association (CTA)` | presentational |
| Edison Electric Institute | `…Institute` · `…Institute (EEI)` | presentational |
| GPS Innovation Alliance | `…Alliance` · `…Alliance (GPSIA)` | presentational |
| National Retail Federation | `…Federation` · `…Federation (NRF)` | presentational |

Not caught by acronym-stripping, and still real:

- `Alliance for Telecommunications Industry Solutions` vs `…Telecommunications **for** Industry Solutions` — a word inserted
- `International Bridge, Tunnel **&** Turnpike Association (IBTTA)` vs `…Tunnel**, and** Turnpike…` — `&` vs `and`
- `Air Line Pilots Association, **Int'l**` vs `…**, International (ALPA)**`
- `E-ZPass Group` vs `E-ZPass Group, International Bridge, Tunnel & Turnpike Association (IBTTA)` — **two entities in one filer string**
- **23 of 194 (12%)** filer strings carry a trailing `(ACRONYM)`

Person filers are the least controlled: `JEFFREY L WOBBLETON`, `James  Phelan` (double space),
`Mr. Gil Biran`, `Alison K Brown`, `Dana A Goward`. The graph already holds `person:lisa-dyer`
from the mention `"Lisa L. Dyer"` while ECFS records the same person as the filer string
`"Lisa Dyer"`.

### 2.3 The cross-docket case that proves the point

T-Mobile, as stored by ECFS across the pulled dockets — **9 raw variants**:

```
'T-Mobile'  'T-Mobile US'  'T-Mobile US, Inc.'  'T-Mobile USA'  'T-Mobile USA Inc.'
'T-Mobile USA, Inc'  'T-Mobile USA, Inc.'  'T-Mobile USA,Inc.'  'T-Mobile, Inc.'
```

…and that is *before* Sprint, Sprint Nextel, and Sprint Communications, all now that same entity.

### 2.4 What normalization alone actually buys

Running both normalizers in the repo over the real 25-110 strings:

| Normalizer | Keys from 194 raw strings | Collapsed |
|---|---:|---:|
| v1 `lib/normalize.normalize_name` | 186 | 8 |
| v3 `lib/entity_registry.norm` | 187 | 7 |
| v1, after stripping a trailing `(ACRONYM)` | **181** | **13** |

On T-Mobile's 9 variants:

| Normalizer | Distinct identities produced |
|---|---:|
| v1 `normalize_name` | **1** — `T MOBILE` |
| v3 `norm` | **6** — `t mobile`, `t mobile inc`, `t mobile us`, `t mobile us inc`, `t mobile usa`, `t mobile usa inc` |

**Read this honestly:** normalization resolves the *typographic* class and stops there. It
collapses ~4% of in-docket strings (8–13 of 194) and, with the acronym rule, 11 of 11 clusters
in 25-110. It does nothing for the classes below — which is why "clean the names" is not the fix.

## 3. Three failure classes — three different fixes

The single most important distinction in this note. Treating these as one problem is what makes
"just normalize the names" look sufficient when it is not.

| # | Class | Examples | Fix | Can normalization solve it? |
|---|---|---|---|---|
| 1 | **Typographic** | trailing comma, `Inc,` for `Inc.`, case, hyphen vs en-dash, double space, `(ACRONYM)` | deterministic normalizer + alias table | **Yes** |
| 2 | **Presentational** | `&` vs `and`, `of` vs `of the`, `Int'l` vs `International`, acronym appended, one filer string holding two entities | normalizer + curated alias table + split rule, human-reviewable | **Mostly** |
| 3 | **Genuine identity change** | `DIRECTV, Inc.` → `DIRECTV, LLC`; `Belo Corp.` → `Belo Corporation`; rebrand; merger | external knowledge + temporal model | **No — never** |

Class 3 cannot be normalized away because **both strings were correct when filed**. Collapsing
them is a factual claim about the world, not a text cleanup. This is precisely why web search is
not optional.

### 3.1 The ECFS API is a search index, not an identity service

From `gold_v3/ecfs_verification.json` (372 records), the API returns full-text hits:

| Our query | What the API matched | Filers on that filing |
|---|---|---|
| `"Garmin Ltd."` | `text_hit` | **`Garmin International, Inc.`** |
| `"Viasat, Inc."` | `text_hit` | **`Rocket Lab Corporation`** |
| `"Space-based Position, Navigation, and Timing Executive Committee"` | `text_hit` | **`LightSquared`** |
| `"National Aeronautics and Space Administration"` | `verified` | proceeding **25-306** (not 25-110) |

So `verified` means *"this exact string appeared as a filer name somewhere"* — a **lead**, not a
fact. It cannot tell you Garmin Ltd. and Garmin International, Inc. are one company, nor that
Sprint is now T-Mobile. **The API answers "where does this appear"; only the web answers "who is
this now."**

## 4. What already exists — and the finding

**v1 already built the right primitives. v3 re-invented a weaker version of them.**

| Capability | v1 (`:FCCDocGraph`) | v3 (`:FCCDocGraphV3`) |
|---|---|---|
| Filer node key | `Filer.norm_key` = `normalize_name()` output | `FDG3Entity.entity_id` = `slug(display_name)` |
| Verbatim string retained | **Yes** — `filer_name_raw` kept on `FILED_BY` / `REPRESENTED_BY` edges, "alias application preserves it" | **No** — `FDG3Mention.name` is the *cleaned* surface form; the raw string is lost |
| Normalizer | pinned spec, abbreviation map (ASSN→ASSOCIATION, INTL→INTERNATIONAL…), drops trailing legal suffixes, `NORM_VERSION` in `lib/config.py` | `norm()`: lowercase, strip punctuation, collapse space — **no abbreviation map, no suffix dropping, no version pin** |
| Fuzzy handling | `REVIEW_PAIR` edge with a score; **"never auto-merged"**; exact-match auto-merge only | LLM adjudication **auto-applies** merges (370 keep / 2 merge / 1 reject applied) |
| Law firms | `Filer.kind='law_firm'`, `REPRESENTED_BY` edge | not modeled |
| Entity identifier from ECFS | none (correctly — there is none) | none |

The v1 policy — *exact auto-merge; fuzzy goes to review; raw always preserved* — is the correct
policy. v3 dropped the raw string, weakened the normalizer, and moved fuzzy decisions from
review into an auto-applied LLM pass. That is a regression, and it is the mechanism behind the
review's finding that 78% of v3 entities are single-filing.

## 5. Proposed model

### 5.1 Keep the verbatim string and the stable handle — on every mention

Non-negotiable, and cheap. Today the evidence is discarded at extraction time.

- `FDG3Mention.filer_name_raw` — the ECFS string, **never normalized, never overwritten**
- `FDG3Mention.id_submission` — the filing it came from (already on the document)
- `FDG3Mention.as_of` — the filing's `date_submission`
- Entity carries a **display name**; canonical IDs must not encode legal form or corporate structure

### 5.2 The evidence ladder — explicit, and never collapsed

Replace the single `verified`/`text_hit`/`none` status with an ordered ladder recorded in
`verification_source`. Weaker rungs may never be promoted by a name match alone.

| Rung | Meaning |
|---|---|
| `ecfs_filer_exact_in_docket` | exact filer string on a filing **in this docket** |
| `ecfs_filer_exact_other_docket` | exact filer string, different docket (evidence of existence, not of participation) |
| `ecfs_text_mention` | string appears in filing *text* |
| `web_registry` | matched in a corporate registry / SEC / official site |
| `web_press` | corroborated by press release or company page |
| `asserted_human` | a human decision (with author + date) |

The schema already has `verification_source` / `verification_ref` / `verified_at`. This is a
policy change, not new columns.

### 5.3 Two channels, both first-class

| Channel | Answers | Never used for |
|---|---|---|
| **ECFS API** | Does this string appear in the record, and where? (citable `id_submission`) | Deciding two strings are the same entity |
| **Web search** | Is this the same entity, and what is it now? (registry, SEC, press, corporate site) | Establishing that a filing exists |

**Web search is not a fallback for when ECFS fails — it answers a different question.** An
`ecfs_filer_exact_*` hit plus a `web_registry` hit is a defensible assertion; an ECFS hit alone
is a lead.

### 5.4 Temporal identity

The graph has **zero temporal properties on entities** (keys enumerated: `scope`, `name`,
`source`, `entity_type`, `scope_note`, `entity_id`, `review_status`, `organization_name`). Identity
is modeled as timeless.

Worse, the graph already bakes M&A into the name string — `organization:viasat-inc-inmarsat`,
`organization:eutelsat-oneweb`. Those IDs can never match a filing filed as "Inmarsat", so the
merger is stored where it cannot be queried *and* will silently split the moment the acquired
entity files under its own name.

Minimum viable temporal model:

- `as_of` on every mention→entity resolution (from §5.1)
- `FORMERLY_KNOWN_AS` / `SUCCEEDED_BY` edges between entities, with effective dates
- name variants as first-class rows: `(entity, variant_string, source, first_seen, last_seen)`

Then "who was this in 2019" becomes answerable, instead of being frozen into a slug.

### 5.5 Merge policy

1. **Exact normalized match** (v1's `normalize_name`) → auto-merge, raw preserved on both sides.
2. **Trailing `(ACRONYM)`** → strip and retry before any fuzzy step (worth 5 of the 11 clusters in 25-110).
3. **Everything else** → review queue, never auto-applied. Revert v3's auto-apply.
4. **Audit the alias table.** It currently maps `commission` → `organization:federal-communications-commission`,
   which will over-merge on a word appearing in nearly every filing.

## 6. Concrete changes, ranked

1. **Adopt v1's `normalize_name` in v3** and delete `lib/entity_registry.norm` as an identity key
   (keep it for display/search only). *Verified effect:* T-Mobile goes from 6 identities to 1.
2. **Add `filer_name_raw` + `id_submission` + `as_of` to `FDG3Mention`**, populated from the raw
   ECFS record at load. *Blocks everything else.*
3. **Add the trailing-`(ACRONYM)` strip rule** to the normalizer chain. *Verified effect:*
   186 → 181 keys on 25-110; resolves 5 of 11 in-docket clusters.
4. **Split the status vocabulary into the ladder (§5.2)** and docket-gate every type — this is the
   review's #1 finding (`tools/verify_global_candidates_ecfs.py:175-180` gates only Persons).
5. **Re-enable web search as a distinct channel**, recording `verification_source` per rung. Do not
   treat an ECFS hit as an identity claim.
6. **Add temporal identity (§5.4)** and move M&A out of canonical name strings.
7. **Return fuzzy merges to review** (revert auto-apply), and audit over-broad aliases.

Items 1–3 are small and independently verifiable. Items 4–6 are the substantive ones.

## 7. Verification harness

Everything in §2 reproduces read-only. No writes; no network.

```bash
cd <repo>

# 2.2 — the 25-110 variant clusters
venv/bin/python -B docs/identity-evidence/in_docket_variants.py

# 2.3/2.4 — normalizer comparison (v1 vs v3, incl. the T-Mobile case)
venv/bin/python -B docs/identity-evidence/normalizer_compare.py

# 2.1 — cross-docket variance
venv/bin/python -B docs/identity-evidence/cross_docket_variance.py
```

The three probes are committed alongside this note in `docs/identity-evidence/` so the numbers
stay reproducible (they read the raw pulls and the registry read-only; no writes, no network).

A regression gate should assert, for a fixed docket: raw-string count, normalized-key count, and
that **every** raw string round-trips to its own row (no string is ever lost by normalization).

## 8. Open questions for Eric

*(Historical — all 4 resolved in `D71`–`D78`: v1 `:Filer` with `kind='law_firm'` is the single canonical identity space, v3 is privately archived, and Brave Search + Wikipedia API replaced bulk Firecrawl scraping. Preserved below for design provenance.)*

1. **Docket gate for Organizations** — do we require `25-110 ∈ proceedings` for every type
   (dropping 45 of the 54 orgs from `verified`), or do we keep a separate
   `ecfs_filer_other_docket` rung and report both? The second is more informative; the first is
   safer to publish.
2. **How much web verification do we buy?** Identity resolution over ~9,000 candidate entities is
   a real cost. Options: web only for entities above a recurrence threshold; web only on demand
   when a memo cites them; or web for all Organization/Person types.
3. **Is `Filer` (v1) or `FDG3Entity` (v3) the survivor?** They are now two identity systems over
   the same filings. Maintaining both guarantees drift; the note above assumes v3 absorbs v1's
   policies.
4. **Do law firms get their own type in v3?** ECFS supplies `lawfirms[]` with 960 distinct
   strings; v1 models them (`Filer.kind='law_firm'`), v3 does not.
