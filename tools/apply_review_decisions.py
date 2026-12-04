#!/usr/bin/env python3
"""Apply owner ER review decisions from the marked-up review_queue_open.csv.

Per row decision:
  same       -> append (norm_key_b -> canonical) to aliases.csv (git-versioned),
                run the alias merge (FILED_BY/REPRESENTED_BY redirect),
                close the pair as approved
  diff       -> mark REVIEW_PAIR rejected (never re-queued at top)
  coalition  -> D45: pair is 'diff' (a joint filing is a distinct party-of-
                record) BUT each AND-joined side decomposes into
                JOINT_MEMBER edges to its member parties when every fragment
                is a known party Filer (>=3 standard filings); fragments that
                are not known parties block decomposition loudly (AT AND T =
                AT&T is one entity, not AT+T). Coalition-vs-coalition with
                equal member sets is a 'same' (same joint party, two
                spellings) — decided by the owner, not string-similarity.
  blank      -> untouched, stays open

Re-runnable; idempotent (aliases/joins already present are skipped).
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.er import ALIAS_CSV, add_alias, alias_side
from lib.normalize import normalize_name
from lib.graph import run

SHEET = Path(__file__).resolve().parent.parent / "review_queue_round3.csv"

def main() -> int:
    if not SHEET.exists():
        print(f"no worksheet at {SHEET} — run tools/export_review_queue.py first")
        return 1
    from lib.er import decompose_if_coalition
    same = diff = coal = open_left = 0
    coal_fail = []
    with SHEET.open(newline="") as fh:
        for row in csv.DictReader(fh):
            decision = (row.get("decision") or "").strip().lower()
            nk_a, nk_b = row["norm_key_a"], row["norm_key_b"]
            canonical = (row.get("canonical_name") or "").strip() or row["name_a"]
            if decision == "same":
                for side in alias_side(nk_a, nk_b, canonical):
                    add_alias(side, canonical)
                run(
                    "MATCH (:Filer {norm_key:$a})-[r:REVIEW_PAIR]->(:Filer {norm_key:$b}) "
                    "SET r.status = 'approved', r.decided = date()",
                    a=nk_a, b=nk_b)
                same += 1
            elif decision in ("diff", "coalition"):
                run(
                    "MATCH (:Filer {norm_key:$a})-[r:REVIEW_PAIR]->(:Filer {norm_key:$b}) "
                    "SET r.status = 'rejected', r.decided = date()",
                    a=nk_a, b=nk_b)
                if decision == "diff":
                    diff += 1
                else:
                    coal += 1
                    for side in (nk_a, nk_b):
                        ok, members = decompose_if_coalition(side)
                        if ok:
                            run(
                                """
                                MATCH (c:Filer {norm_key:$side})
                                UNWIND $members AS m
                                MATCH (p:Filer {norm_key:m})
                                MERGE (c)-[jm:JOINT_MEMBER]->(p)
                                  ON CREATE SET jm.provenance = 'owner review',
                                              jm.decided = date()
                                """, side=side, members=[m["nk"] for m in members])
                            print(f"    coalition decomposed: {side} -> "
                                  f"{[m['nk'] for m in members]}")
                        elif " AND " in side:
                            coal_fail.append(side)
            else:
                open_left += 1
    print(f"decisions: same={same} diff={diff} coalition={coal} left_open={open_left}")
    if coal_fail:
        print(f"UNDECOMPOSED coalitions (fragments are not all known parties —")
        print(f"verify these are single entities, e.g. AT AND T = AT&T):")
        for s in sorted(set(coal_fail)):
            print(f"    {s}")
    if same:
        import subprocess
        res = subprocess.run([sys.executable,
                               str(Path(__file__).parent.parent / "load" / "apply_aliases.py")],
                              capture_output=True, text=True)
        print(res.stdout.strip() or res.stderr.strip())
    return 0

if __name__ == "__main__":
    sys.exit(main())