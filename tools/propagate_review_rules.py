#!/usr/bin/env python3
"""Derive ER rules from owner verdicts, then PRE-FILL a new worksheet (D47).

Rules extracted from Eric's round-2 marks (validated against every mark,
never applied where they conflict with one):

  R_TRUNC  one norm_key is the exact 32-char prefix of the other
           (ECFS source truncates filer names at 32 chars)
           -> same
  R_ETAL   token-set difference is exactly the "et al." family
           (ET AL / ET UX / ET ALIA / AND OTHERS)
           -> same (lead filer + unnamed others = same entity of record)
  R_THE    token-set difference is exactly {THE}
           -> same
  R_EMBED  containment where the extra tokens name a second party
           (AND-joined, slash-joined, or appended org/initialism)
           -> coalition (distinct nodes, JOINT_MEMBER wiring)
  R_ANDJOIN
           both sides AND-joins with equal member sets
           -> same (same joint party, two spellings)
  R_PERSON person-shaped pair (both 2-3 tokens, no org keywords),
           similar but not identical tokens
           -> BLANK (human judgment: Dan/Dean Johnson is diff,
              Margare/Margaret Keyes is same — no rule can tell a
              typo-token from a real second name)

Output: review_queue_round3.csv = decisions pre-filled where a rule fired
+ `rule` column for provenance; owner marks/overrides the rest. Original
worksheet untouched (round-1 archive + current marks preserved).
"""
from __future__ import annotations

import csv
import difflib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

WORKSHEET = Path(__file__).resolve().parent.parent / "review_queue_open.csv"
OUT = Path(__file__).resolve().parent.parent / "review_queue_round3.csv"

ORG_TOKENS = {"ASSOCIATION", "ASSN", "COUNCIL", "COALITION", "ALLIANCE",
              "ORGANIZATION", "INSTITUTE", "COMMITTEE", "FEDERATION",
              "FOUNDATION", "COMPANY", "CORPORATION", "CORP", "INC",
              "LLC", "LLP", "LTD", "GROUP", "BUREAU", "OFFICE", "AGENCY",
              "UNION", "LEAGUE", "SOCIETY", "CENTER", "CENTRE", "PROJECT"}
ETAL_TOKENS = [{"ET", "AL"}, {"ET", "UX"}, {"ET", "ALIA"}, {"AND", "OTHERS"}]
PERSON_TOKENS = {"JR", "SR", "II", "III", "MR", "MS", "MRS", "DR", "ESQ"}

def tokens(nk: str) -> set[str]:
    return set(nk.split())

def is_person_shaped(nk: str) -> bool:
    t = nk.split()
    if not (1 < len(t) <= 4):
        return False
    if tokens(nk) & ORG_TOKENS:
        return False
    return True

def extra_tokens(container: set, contained: set) -> set:
    return container - contained

def rule_for(nk_a: str, nk_b: str) -> tuple[str | None, str]:
    ta, tb = tokens(nk_a), tokens(nk_b)
    # R_ANDJOIN: both AND-joins, equal member sets
    if " AND " in nk_a and " AND " in nk_b:
        ma = [p.strip() for p in nk_a.split(" AND ")]
        mb = [p.strip() for p in nk_b.split(" AND ")]
        if ma and mb and set(ma) == set(mb):
            return ("same", "R_ANDJOIN")
    # containment family (ta proper-subset tb or vice versa)
    if ta < tb or tb < ta:
        big, small = (tb, ta) if tb > ta else (ta, tb)   # big = SUPERSET
        extra = big - small
        if extra <= {"THE"}:
            base_nk = nk_a if ta < tb else nk_b
            if is_person_shaped(base_nk) and (tokens(nk_a) | tokens(nk_b)) & ORG_TOKENS:
                return (None, "R_THE(blank:person+org)")
            return ("same", "R_THE")
        for et in ETAL_TOKENS:
            if extra == et:
                return ("same", "R_ETAL")
        if nk_a == nk_b[:32] or nk_b == nk_a[:32]:
            return ("same", "R_TRUNC")
        # R_EMBED: AND-joins do NOT auto-fill — the owner's marks split
        # same (MEDIA GENERAL AND GANNETT, corporate family) vs coalition
        # (MICROSOFT AND GOOGLE, distinct parties) by OUTSIDE knowledge.
        # Blank + shape hint instead.
        superset_nk = nk_b if tb > ta else nk_a
        if " AND " in superset_nk:
            return (None, "R_EMBED(blank)")
        return (None, "")
    if nk_a == nk_b[:32] or nk_b == nk_a[:32]:
        return ("same", "R_TRUNC")
    if is_person_shaped(nk_a) and is_person_shaped(nk_b):
        ratio = difflib.SequenceMatcher(None, nk_a, nk_b).ratio()
        if ratio >= 0.85:
            return (None, "R_PERSON(blank)")
    return (None, "")

def main() -> int:
    rows = list(csv.DictReader(WORKSHEET.open(newline="")))
    marked = [r for r in rows if (r["decision"] or "").strip()]
    print(f"worksheet: {len(rows)} rows, {len(marked)} owner-marked")

    # --- measure rule agreement against every owner verdict ---
    agree = conflict = unhandled = 0
    conflicts = []
    for r in marked:
        d = (r["decision"] or "").strip().lower()
        if d not in ("same", "diff", "coalition"):
            continue
        proposal, rule = rule_for(r["norm_key_a"], r["norm_key_b"])
        if proposal is None:
            unhandled += 1
            continue
        if proposal == d:
            agree += 1
        else:
            conflict += 1
            conflicts.append((rule, d, r["norm_key_a"], r["norm_key_b"]))
    print(f"\nrule vs owner marks: agree={agree} conflict={conflict} unhandled(person/judgment)={unhandled}")
    for rule, d, a, b in conflicts[:15]:
        print(f"  CONFLICT rule={rule} owner={d}: {a[:38]:38} | {b[:38]}")

    # --- pre-fill unmarked rows ---
    with OUT.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["norm_key_a", "name_a", "norm_key_b", "name_b",
                    "score", "shared_lawfirms", "shared_dockets",
                    "decision", "canonical_name", "rule", "shape"])
        filled = {"same": 0, "coalition": 0}
        blank = 0
        for r in rows:
            d = (r["decision"] or "").strip()
            if d:
                w.writerow([r["norm_key_a"], r["name_a"], r["norm_key_b"], r["name_b"],
                             r["score"], r["shared_lawfirms"], r["shared_dockets"],
                             d, r.get("canonical_name", ""), "owner-round2", ""])
                continue
            proposal, rule = rule_for(r["norm_key_a"], r["norm_key_b"])
            shape = ("person" if is_person_shaped(r["norm_key_a"]) and is_person_shaped(r["norm_key_b"])
                     else "and-embed" if " AND " in r["norm_key_a"] or " AND " in r["norm_key_b"]
                     else "other")
            if proposal:
                filled[proposal] += 1
                w.writerow([r["norm_key_a"], r["name_a"], r["norm_key_b"], r["name_b"],
                             r["score"], r["shared_lawfirms"], r["shared_dockets"],
                             proposal, "", rule, shape])
            else:
                blank += 1
                w.writerow([r["norm_key_a"], r["name_a"], r["norm_key_b"], r["name_b"],
                             r["score"], r["shared_lawfirms"], r["shared_dockets"],
                             "", "", rule, shape])
    print(f"\nround-3 pre-fill: same={filled['same']} coalition={filled['coalition']} "
          f"left-blank(persons+weak)={blank} -> {OUT}")
    return 0

if __name__ == "__main__":
    sys.exit(main())