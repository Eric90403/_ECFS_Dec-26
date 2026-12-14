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

import argparse
import csv
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.er import ALIAS_CSV, add_alias, alias_side
from lib.normalize import normalize_name
from lib.graph import run

SHEET = Path(__file__).resolve().parent.parent / "review_queue_round3.csv"


def _run_apply_aliases() -> None:
    res = subprocess.run(
        [sys.executable, str(Path(__file__).parent.parent / "load" / "apply_aliases.py")],
        capture_output=True,
        text=True,
    )
    print(res.stdout.strip() or res.stderr.strip())


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--worksheet",
        type=Path,
        default=SHEET,
        help="CSV review worksheet (supports both review_queue and synthesize_*.py schemas)",
    )
    return ap.parse_args(argv)


def _extract_pair(row: dict) -> tuple[str, str, str]:
    """Normalize both legacy (norm_key_a/b) and synthesize_*.py (source/target_norm_key) rows."""
    if "source_norm_key" in row:
        nk_a = (row.get("source_norm_key") or "").strip()
        nk_b = (row.get("target_norm_key") or "").strip()
        canonical = (
            (row.get("canonical_name") or "").strip()
            or (row.get("target_name") or "").strip()
            or (row.get("source_name") or "").strip()
        )
        return nk_a, nk_b, canonical
    nk_a = (row.get("norm_key_a") or "").strip()
    nk_b = (row.get("norm_key_b") or "").strip()
    canonical = (row.get("canonical_name") or "").strip() or (row.get("name_a") or "").strip()
    return nk_a, nk_b, canonical


def main(argv=None) -> int:
    args = parse_args(argv)
    sheet = args.worksheet
    if not sheet.exists():
        print(f"no worksheet at {sheet} — run tools/export_review_queue.py or synthesize_*.py first")
        return 1
    from lib.er import decompose_if_coalition
    same = diff = coal = open_left = 0
    coal_fail = []
    with sheet.open(newline="") as fh:
        for row in csv.DictReader(fh):
            decision = (row.get("decision") or "").strip().lower()
            nk_a, nk_b, canonical = _extract_pair(row)
            if not nk_a:
                continue
            if decision == "same":
                if not nk_b:
                    continue
                for side in alias_side(nk_a, nk_b, canonical):
                    add_alias(side, canonical)
                run(
                    "MATCH (:Filer {norm_key:$a})-[r:REVIEW_PAIR]->(:Filer {norm_key:$b}) "
                    "SET r.status = 'approved', r.decided = date()",
                    a=nk_a, b=nk_b)
                same += 1
            elif decision in ("diff", "coalition"):
                if nk_b:
                    run(
                        "MATCH (:Filer {norm_key:$a})-[r:REVIEW_PAIR]->(:Filer {norm_key:$b}) "
                        "SET r.status = 'rejected', r.decided = date()",
                        a=nk_a, b=nk_b)
                if decision == "diff":
                    diff += 1
                else:
                    coal += 1
                    for side in [s for s in (nk_a, nk_b) if s]:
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
        _run_apply_aliases()
    return 0

if __name__ == "__main__":
    sys.exit(main())