# Review Bundle v3 — 25-filing index

Schema: `REVIEW_BUNDLE_V3.md`. Response-link review: `RESPONSE_LINK_REVIEW.md`.
Bundles: `/mnt/data/_ECFS_/gold_v3/`. NTIA profile: `ntia_1030622877502_profile.md`.

| # | submission_id | filer | type | pos | args | ev | asks | resp | claims | links | claim resp | review | enrich |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 1 | `100100979276` | oneNav, Inc. | NOTICE | 11 | 26 | 37 | 6 | 34 | 7 | 20 | 14 | prefill_unreviewed | needed |
| 2 | `1030622877502` | National Telecommunications and Information Administration | LETTER | 12 | 32 | 38 | 5 | 61 | 18 | 43 | 38 | prefill_unreviewed | — |
| 3 | `10312206807488` | National Association of Broadcasters | NOTICE | 15 | 20 | 13 | 15 | 41 | 7 | 21 | 14 | prefill_unreviewed | needed |
| 4 | `103123003512418` | Trinity Broadcasting Network | LETTER | 12 | 20 | 15 | 12 | 45 | 13 | 32 | 26 | prefill_unreviewed | needed |
| 5 | `1031499117451` | International Bridge, Tunnel & Turnpike Association (IBTTA) | NOTICE | 1 | 1 | 0 | 1 | 6 | 2 | 1 | 4 | prefill_unreviewed | needed |
| 6 | `10320039621286` | Neology, Inc. | NOTICE | 1 | 2 | 0 | 1 | 6 | 2 | 2 | 4 | prefill_unreviewed | needed |
| 7 | `10320658521049` | NextNav Inc. | LETTER | 2 | 3 | 2 | 2 | 18 | 7 | 12 | 14 | prefill_unreviewed | needed |
| 8 | `104222904619114` | Arlington County Fire Department | LETTER | 19 | 23 | 8 | 14 | 68 | 17 | 43 | 34 | prefill_unreviewed | needed |
| 9 | `104242439328735` | Iridium Communications Inc. | NOTICE | 6 | 6 | 0 | 6 | 31 | 10 | 12 | 20 | prefill_unreviewed | needed |
| 10 | `10425287673958` | CARMEN+ UTC | COMMENT | 1 | 2 | 1 | 1 | 17 | 8 | 5 | 15 | prefill_unreviewed | needed |
| 11 | `10428017002957` | E-ZPass Group | COMMENT | 13 | 29 | 30 | 3 | 46 | 11 | 33 | 22 | prefill_unreviewed | needed |
| 12 | `1042804249261` | oneNav, Inc. | COMMENT | 1 | 5 | 2 | 1 | 25 | 13 | 11 | 23 | prefill_unreviewed | needed |
| 13 | `104280476117508` | Neology, Inc. | COMMENT | 27 | 60 | 31 | 4 | 71 | 11 | 33 | 22 | prefill_unreviewed | needed |
| 14 | `1042817716000` | Wi-Fi Alliance | LETTER | 15 | 80 | 71 | 8 | 113 | 34 | 86 | 84 | prefill_unreviewed | — |
| 15 | `10428207122908` | NextNav Inc. | COMMENT | 31 | 174 | 75 | 11 | 106 | 24 | 66 | 48 | prefill_unreviewed | needed |
| 16 | `10428285655685` | CARMEN+ UTC | COMMENT | 29 | 133 | 80 | 18 | 103 | 24 | 62 | 48 | prefill_unreviewed | needed |
| 17 | `1042846153376` | GPS Innovation Alliance | COMMENT | 57 | 165 | 120 | 32 | 151 | 22 | 66 | 44 | prefill_unreviewed | needed |
| 18 | `1042865931387` | Security Industry Association | COMMENT | 20 | 44 | 20 | 11 | 72 | 19 | 51 | 38 | prefill_unreviewed | needed |
| 19 | `10513939818758` | Connected Devices for America Coalition | REPLY | 27 | 49 | 40 | 11 | 98 | 27 | 66 | 50 | prefill_unreviewed | needed |
| 20 | `1051466194656` | NextNav Inc. | REPLY COMM | 32 | 353 | 145 | 25 | 102 | 23 | 54 | 44 | prefill_unreviewed | needed |
| 21 | `1071448718592` | Connected Devices for America Coalition | NOTICE | 17 | 35 | 37 | 4 | 71 | 20 | 53 | 40 | prefill_unreviewed | needed |
| 22 | `10725042061572` | RAIN Alliance | NOTICE | 11 | 35 | 21 | 4 | 65 | 22 | 61 | 44 | prefill_unreviewed | needed |
| 23 | `10814107640735` | GPS Innovation Alliance | NOTICE | 4 | 5 | 1 | 3 | 13 | 3 | 7 | 6 | prefill_unreviewed | needed |
| 24 | `10912223201884` | Security Industry Association | NOTICE | 19 | 47 | 53 | 0 | 69 | 22 | 53 | 44 | prefill_unreviewed | needed |
| 25 | `1225049815559` | Donald Paul Smith | COMMENT | 0 | 0 | 0 | 0 | 4 | 7 | 0 | 4 | prefill_unreviewed | needed |
| | **total** | | | **383** | **1349** | **840** | **198** | **1436** | **373** | **893** | **744** | | |

## Document bundle

- `noi-25-110.document.json`: 193 requests, 38 issues, 14 sub-issues, 68 paragraphs.
- `1225049815559` is a valid empty filing (0 positions, 21 chunks).
- `1042817716000` Wi-Fi exemplar: gold positions + 34 enrichment claims + the six-section client memo.
- `1030622877502` NTIA: DOT-authored technical analysis, Roth signatory, two gold asks flagged as letter headers, LLM-adjudicated claim→request links.

## Enrichment loop

- 25/25 filings enriched; 373 freewheel claims, 893 claim→position links, 68 normalized challenge rows, 744 claim→request responses.
- Freewheel raw: 2007 entities / 2039 relations.

## Validation

- filings: 25 / 25; positions 383 (expected 383); arguments 1349 (expected 1349); evidence 840 (expected 840).
- unknown issue IDs: 0; warnings: 0.
