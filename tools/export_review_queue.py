#!/usr/bin/env python3
"""Export the open ER REVIEW queue as a CSV worksheet for owner review.

Writes review_queue_open.csv (one row per open REVIEW_PAIR, highest score
first) with a `decision` column to mark:
  same  -> merge (optionally set canonical_name; default: name_a)
  diff  -> not the same entity; pair is marked rejected and never re-queued
  (blank) -> stays open for a later pass

Regenerate any time; marking up a stale copy is safe — rows are keyed by
(norm_key_a, norm_key_b).
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.graph import run

OUT = Path(__file__).resolve().parent.parent / "review_queue_open.csv"

def main() -> int:
    rows = run(
        """
        MATCH (a:Filer)-[r:REVIEW_PAIR {status:'open'}]->(b:Filer)
        RETURN a.norm_key AS nk_a, a.canonical_name AS name_a,
               b.norm_key AS nk_b, b.canonical_name AS name_b,
               r.score AS score, r.shared_lawfirms AS slf,
               r.shared_dockets AS sdk
        ORDER BY r.score DESC
        """)
    with OUT.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["norm_key_a", "name_a", "norm_key_b", "name_b",
                    "score", "shared_lawfirms", "shared_dockets",
                    "decision", "canonical_name"])
        for r in rows:
            w.writerow([r["nk_a"], r["name_a"], r["nk_b"], r["name_b"],
                        r["score"], r["slf"] or 0, r["sdk"] or 0,
                        "", ""])
    print(f"wrote {len(rows)} open pairs -> {OUT}")
    print("mark decision: same | diff | coalition (blank = keep open)")
    print("  same      = same entity, merge (canonical_name optional)")
    print("  diff      = distinct parties, never merge")
    print("  coalition = distinct parties BUT decompose AND-joined sides into")
    print("              JOINT_MEMBER edges (guarded: fragments must be known")
    return 0

if __name__ == "__main__":
    sys.exit(main())