#!/usr/bin/env python3
"""Apply owner ER review decisions from the marked-up review_queue_open.csv.

Per row decision:
  same -> append (norm_key_b -> canonical) to aliases.csv (git-versioned),
          run the alias merge (existing FILED_BY/REPRESENTED_BY redirect),
          close the pair as approved
  diff  -> mark the REVIEW_PAIR status='rejected' (never re-queued at top;
          MERGE keeps existing status on future blocking runs)
  blank  -> untouched, stays open

Re-runnable; idempotent (aliases already present are skipped).
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.er import ALIAS_CSV, add_alias
from lib.graph import run

SHEET = Path(__file__).resolve().parent.parent / "review_queue_open.csv"

def main() -> int:
    if not SHEET.exists():
        print(f"no worksheet at {SHEET} — run tools/export_review_queue.py first")
        return 1
    same = diff = open_left = 0
    with SHEET.open(newline="") as fh:
        for row in csv.DictReader(fh):
            decision = (row.get("decision") or "").strip().lower()
            nk_a, nk_b = row["norm_key_a"], row["norm_key_b"]
            canonical = (row.get("canonical_name") or "").strip() or row["name_a"]
            if decision == "same":
                add_alias(nk_b, canonical)
                run(
                    "MATCH (:Filer {norm_key:$a})-[r:REVIEW_PAIR]->(:Filer {norm_key:$b}) "
                    "SET r.status = 'approved', r.decided = date()",
                    a=nk_a, b=nk_b)
                same += 1
            elif decision == "diff":
                run(
                    "MATCH (:Filer {norm_key:$a})-[r:REVIEW_PAIR]->(:Filer {norm_key:$b}) "
                    "SET r.status = 'rejected', r.decided = date()",
                    a=nk_a, b=nk_b)
                diff += 1
            else:
                open_left += 1
    print(f"decisions: same={same} diff={diff} left_open={open_left}")
    if same:
        import subprocess
        res = subprocess.run([sys.executable,
                               str(Path(__file__).parent.parent / "load" / "apply_aliases.py")],
                              capture_output=True, text=True)
        print(res.stdout.strip() or res.stderr.strip())
    return 0

if __name__ == "__main__":
    sys.exit(main())