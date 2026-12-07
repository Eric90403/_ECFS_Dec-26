#!/usr/bin/env python3
"""CFR-backed docket priority (D37) — derive, don't guess.

Owner strategy: Media Bureau broadcast/cable universe (TV, radio, MVPD,
network) => 47 CFR parts 73 (broadcast services), 74 (auxiliary/translator),
76 (cable/MVPD), 78 (cable relay), 79 (captioning/accessibility).
Back into dockets from the truth spine already in the graph:

  rank = FR docs citing MB-parts per docket
       + RuleSections in MB-parts amended via those docs (AMENDED_BY)
       + MB administration (ADMINISTERED_BY {source:'ecfs'})
       + rulemaking flag on the proceeding (ECFS kind R)

Express filings are irrelevant to this derivation (standard-filer analysis;
D36). Deterministic; re-runnable as the spine grows.
Output: ranked table + sizes probed from ECFS aggregations (paced, 1 req
per docket, ~2/s) + which starter dockets are already fetched.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import run
from lib.fetch import fetch_json

MB_PARTS = ["73", "74", "76", "78", "79"]

def derive() -> list[dict]:
    rows = run(
        """
        MATCH (d:Document {doc_source:'fr'})
        WHERE ANY(p IN d.cfr_parts WHERE toString(p) IN $parts)
        OPTIONAL MATCH (d)-[:IN_PROCEEDING]->(p:Proceeding)
        WITH p, count(DISTINCT d) AS fr_docs
        WHERE p IS NOT NULL
        OPTIONAL MATCH (p)-[:ADMINISTERED_BY]->(b:Bureau {code:'MB'})
        OPTIONAL MATCH (p)<-[:COMPRISES]-(rm:Rulemaking)
        WITH p, fr_docs, count(rm) AS rms,
             (CASE WHEN b IS NULL THEN 0 ELSE 1 END) AS mb
        RETURN p.bureau_id AS docket, p.title AS title, p.kind AS kind,
               fr_docs, rms, mb
        ORDER BY fr_docs DESC, docket
        """, parts=MB_PARTS)
    out = []
    for r in rows:
        score = r["fr_docs"] + (2 if r["mb"] else 0) + min(r["rms"] or 0, 3)
        out.append({"docket": r["docket"], "title": (r["title"] or "")[:90],
                    "kind": r["kind"], "fr_docs": r["fr_docs"],
                    "rulemakings": r["rms"], "mb": bool(r["mb"]),
                    "score": score})
    return out

def probe_size(docket: str) -> tuple[int, int] | None:
    try:
        data = fetch_json(
            config.ecfs_url(f"/filings?proceedings.name={docket}"
                            "&limit=1&aggregations=express_comment"))
        b = (data.get("aggregations") or {}).get("express_comment", {}).get("buckets", [])
        std = sum(x["doc_count"] for x in b if x["key"] == 0)
        exp = sum(x["doc_count"] for x in b if x["key"] == 1)
        return std, exp
    except Exception:
        return None

def main() -> int:
    ranked = derive()
    fetched = {d.name for d in (config.RAW_ROOT / "ecfs-filings").iterdir()
               if d.is_dir()}
    # sizes only for candidates we might act on: top 25 by score
    print(f"{'docket':>8} {'score':>5} {'fr':>3} {'rm':>2} {'MB':>2} "
          f"{'std':>7} {'exp':>7} fetched? title")
    for row in ranked[:25]:
        size = probe_size(row["docket"]) if row["docket"] not in fetched else None
        std, exp = size if size else ("-", "-")
        flag = "DONE" if row["docket"] in fetched else ""
        print(f"{row['docket']:>8} {row['score']:>5} {row['fr_docs']:>3} "
              f"{row['rulemakings'] or 0:>2} {'Y' if row['mb'] else '-':>2} "
              f"{str(std):>7} {str(exp):>7} {flag:5} {row['title']}")
        time.sleep(0.6)
    Path("/tmp/kilo/mb_priority.json").write_text(json.dumps(ranked[:60], indent=1))
    print("\nfull ranking: /tmp/kilo/mb_priority.json (top 60)")
    return 0

if __name__ == "__main__":
    sys.exit(main())