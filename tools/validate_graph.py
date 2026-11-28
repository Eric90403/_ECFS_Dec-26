#!/usr/bin/env python3
"""Graph validation suite — invariants as code, not prose (D34).

Every rule a script can evaluate lives here; run before trusting a load.
Exit 0 = all pass; nonzero = at least one FAIL line (loud, never silent).
Offline: reconciles against raw caches + schema only, no API calls.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver, run
from lib.text_hash import text_hash

FAILURES: list[str] = []

def check(name: str, ok: bool, detail: str) -> None:
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name} — {detail}")
    if not ok:
        FAILURES.append(name)

def main() -> int:
    # W1: Bureau layer
    nb = run("MATCH (b:Bureau) RETURN count(b) AS c")[0]["c"]
    check("W1 bureau-nodes", nb > 0, f"{nb} Bureau nodes")
    na = run("MATCH ()-[r:ADMINISTERED_BY]->() RETURN count(r) AS c")[0]["c"]
    check("W1 administered-by", na > 0, f"{na} ADMINISTERED_BY edges")

    # W2: staff uploads are not party filings
    s = run("MATCH (:Filing {is_staff_upload:1})-[r:FILED_BY]->() "
            "RETURN count(r) AS c")[0]["c"]
    check("W2 no-staff-FILED_BY", s == 0, f"{s} staff FILED_BY edges remain")
    o = run("MATCH (x:Filer) WHERE NOT (:Filing)-[:FILED_BY]->(x) "
            "AND NOT (:Filing)-[:REPRESENTED_BY]->(x) RETURN count(x) AS c")[0]["c"]
    check("W2 no-evidence-less-filers", o == 0, f"{o} orphan Filers")

    # W3: no truncated section text
    t = run("MATCH (rs:RuleSection) WHERE rs.text IS NOT NULL "
            "RETURN count(rs) AS n, max(size(rs.text)) AS mx, "
            "sum(CASE WHEN size(rs.text) = 5000 THEN 1 ELSE 0 END) AS caps")[0]
    check("W3 full-section-text", t["mx"] > 5000 and (t["caps"] or 0) == 0,
          f"{t['n']} texts, max {t['mx']} chars, {t['caps']} at the 5,000 cap")

    # schema: constraints + lookup indexes present
    n = run("SHOW CONSTRAINTS YIELD name RETURN count(*) AS c")[0]["c"]
    i = run("SHOW INDEXES YIELD name RETURN count(*) AS c")[0]["c"]
    check("schema-constraints", n >= 9 and i >= 6, f"{n} constraints, {i} indexes")

    # loader completeness: every raw submission id from a COMPLETED docket
    # walk exists as a Filing node. Per-docket graph counts can exceed the
    # docket own raw file (cross-listed filings from other dockets are real
    # data), and raw grows while a walk is mid-flight, so only done-state
    # dockets are checkable offline. Raw-ids subset-of graph is the invariant.
    root = config.RAW_ROOT / "ecfs-filings"
    mismatches = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        states = sorted(d.glob("*.state.json"))
        if not states:
            continue
        if not json.loads(states[-1].read_text()).get("done"):
            continue
        raw_ids = set()
        for f in sorted(d.glob("*.jsonl")):
            for line in f.open():
                try:
                    raw_ids.add(str(json.loads(line)["id_submission"]))
                except Exception:
                    pass
        missing = run(
            "UNWIND $ids AS sid OPTIONAL MATCH (f:Filing {submission_id: sid}) "
            "WITH sid, f WHERE f IS NULL RETURN count(sid) AS c",
            ids=list(raw_ids))[0]["c"]
        if missing:
            mismatches.append(f"{d.name}: {missing}/{len(raw_ids)} raw ids missing")
    check("reconcile-raw-subset-of-graph", not mismatches,
          "; ".join(mismatches) if mismatches else "all completed dockets fully loaded")

    # hash determinism: re-hash cached express texts against the graph.
    # D38: express detail fetches are retired; with no cached texts the
    # check is N/A (pass vacuously) rather than failing on ok=0.
    src = config.RAW_ROOT / "ecfs-filing-text"
    rows = []
    if src.exists():
        for f in sorted(src.glob("*.jsonl")):
            for line in f.open():
                d = json.loads(line)
                if "error" not in d and d.get("text_data") is not None:
                    rows.append(d)
    if not rows:
        check("hash-determinism", True,
              "N/A — no cached express texts (D38: fetches retired)")
    else:
        ok = bad = 0
        for d in rows[:200]:
            g = run("MATCH (f:Filing {submission_id:$s}) RETURN f.text_hash AS h",
                    s=d["id_submission"])
            if g and g[0]["h"] == text_hash(d["text_data"]):
                ok += 1
            else:
                bad += 1
        check("hash-determinism", bad == 0,
              f"{ok} re-hashes match, {bad} differ")

    print()
    if FAILURES:
        print(f"VALIDATION FAILED: {', '.join(FAILURES)}")
        return 1
    print("VALIDATION PASSED")
    return 0

if __name__ == "__main__":
    sys.exit(main())