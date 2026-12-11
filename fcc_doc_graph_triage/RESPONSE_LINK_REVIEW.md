# Response-link review — v3 filing bundles

Per-filing detail: `gold_v3/review/<sid>.md`.

| sid | filer | type | pos | claims | claim links | claim resp | low-conf pos | no-resp pos |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `100100979276` | oneNav, Inc. | NOTICE | 11 | 7 | 20 | 14 | 10 | 0 |
| `1030622877502` | National Telecommunications and Informat | LETTER | 12 | 18 | 43 | 36 | 10 | 0 |
| `10312206807488` | National Association of Broadcasters | NOTICE | 15 | 7 | 21 | 14 | 17 | 0 |
| `103123003512418` | Trinity Broadcasting Network | LETTER | 12 | 13 | 32 | 26 | 16 | 1 |
| `1031499117451` | International Bridge, Tunnel & Turnpike  | NOTICE | 1 | 2 | 1 | 4 | 0 | 0 |
| `10320039621286` | Neology, Inc. | NOTICE | 1 | 2 | 2 | 4 | 0 | 0 |
| `10320658521049` | NextNav Inc. | LETTER | 2 | 7 | 12 | 14 | 2 | 0 |
| `104222904619114` | Arlington County Fire Department | LETTER | 19 | 17 | 43 | 34 | 11 | 0 |
| `104242439328735` | Iridium Communications Inc. | NOTICE | 6 | 10 | 12 | 20 | 0 | 0 |
| `10425287673958` | CARMEN+ UTC | COMMENT | 1 | 8 | 5 | 15 | 1 | 0 |
| `10428017002957` | E-ZPass Group | COMMENT | 13 | 11 | 33 | 22 | 5 | 0 |
| `1042804249261` | oneNav, Inc. | COMMENT | 1 | 13 | 11 | 23 | 1 | 0 |
| `104280476117508` | Neology, Inc. | COMMENT | 27 | 11 | 33 | 22 | 20 | 0 |
| `1042817716000` | Wi-Fi Alliance | LETTER | 15 | 34 | 86 | 84 | 16 | 0 |
| `10428207122908` | NextNav Inc. | COMMENT | 31 | 24 | 66 | 48 | 7 | 0 |
| `10428285655685` | CARMEN+ UTC | COMMENT | 29 | 24 | 62 | 48 | 19 | 0 |
| `1042846153376` | GPS Innovation Alliance | COMMENT | 57 | 22 | 66 | 44 | 28 | 0 |
| `1042865931387` | Security Industry Association | COMMENT | 20 | 19 | 51 | 38 | 7 | 1 |
| `10513939818758` | Connected Devices for America Coalition | REPLY | 27 | 27 | 66 | 50 | 19 | 0 |
| `1051466194656` | NextNav Inc. | REPLY COMM | 32 | 23 | 54 | 44 | 1 | 1 |
| `1071448718592` | Connected Devices for America Coalition | NOTICE | 17 | 20 | 53 | 40 | 11 | 0 |
| `10725042061572` | RAIN Alliance | NOTICE | 11 | 22 | 61 | 44 | 12 | 0 |
| `10814107640735` | GPS Innovation Alliance | NOTICE | 4 | 3 | 7 | 6 | 4 | 0 |
| `10912223201884` | Security Industry Association | NOTICE | 19 | 22 | 53 | 44 | 9 | 6 |
| `1225049815559` | Donald Paul Smith | COMMENT | 0 | 7 | 0 | 4 | 0 | 0 |

## How to review

1. Open a filing's review file. Confirm the selected request(s) for each position/claim.
2. For low-confidence (<0.45) or no-response rows, pick a request from the candidate list or mark unlinked.
3. `basis=embedding` is prefill; `basis=llm_adjudicated` has a reason in the bundle.
4. Promote to reviewed only after positions, spans, and responses are checked.
