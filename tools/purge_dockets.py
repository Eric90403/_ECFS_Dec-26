#!/usr/bin/env python3
"""Owner-directed scope purge (D41): remove out-of-scope dockets everywhere.

Purges, for each docket in PURGED:
  1. all Filing nodes whose docket membership is entirely purged
     (cross-listed filings with any kept docket survive — their FILED_IN
     edges to purged *Proceeding* nodes stay: real ECFS data, Tier-1 index
     nodes are never deleted)
  2. ecfs-sourced Document nodes tied only to purged dockets (FR spine
     untouched by design)
  3. Filers left with no FILED_BY/REPRESENTED_BY (orphan prune)

Batched (20k ids/tx) to stay under Neo4j transaction memory; safe to re-run.
The raw-cache purge is NOT here (shell rm, owner-ordered); this tool only
cleans the graph.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fetch.fetch_filings_docket import STARTER_DOCKETS, MB_PRIORITY_DOCKETS
from lib.graph import driver, run

PURGED = ["18-152", "16-106", "96-45", "15-149", "14-57", "02-278",
          "16-42", "26-131"]  # D41 + same-night addendum (owner orders)
KEPT = sorted(set(STARTER_DOCKETS) | set(MB_PRIORITY_DOCKETS))
BATCH = 20000

def batched_delete(fetch_cypher: str, **params) -> int:
    total = 0
    with driver().session() as s:
        while True:
            ids = [r["i"] for r in s.execute_read(
                lambda tx: list(tx.run(fetch_cypher, limit=BATCH, **params)))]
            if not ids:
                return total
            s.execute_write(lambda tx: tx.run(
                "UNWIND $ids AS i MATCH (n) WHERE id(n) = i "
                "DETACH DELETE n", ids=ids).consume())
            total += len(ids)
            print(f"  ...{total} deleted", flush=True)

def main() -> int:
    print(f"kept ({len(KEPT)}): {KEPT}")
    print(f"purged: {PURGED}")
    # 1. single-docket filings of each purged docket (the bulk)
    n1 = batched_delete(
        """
        MATCH (f:Filing)-[:FILED_IN]->(p:Proceeding)
        WHERE p.bureau_id IN $purged
          AND count { (f)-[:FILED_IN]->() } = 1
        RETURN id(f) AS i LIMIT $limit
        """, purged=PURGED)
    print(f"single-docket filings purged: {n1}")
    # 2. multi-docket filings with NO kept docket
    n2 = batched_delete(
        """
        MATCH (f:Filing)-[:FILED_IN]->(p:Proceeding)
        WHERE p.bureau_id IN $purged
        WITH DISTINCT f
        MATCH (f)-[:FILED_IN]->(p2:Proceeding)
        WITH f, collect(p2.bureau_id) AS ds
        WHERE none(d IN ds WHERE d IN $kept)
        RETURN id(f) AS i LIMIT $limit
        """, purged=PURGED, kept=KEPT)
    print(f"multi-docket (all-purged) filings purged: {n2}")
    # 3. ecfs Documents tied only to purged dockets
    n3 = batched_delete(
        """
        MATCH (d:Document {doc_source:'ecfs'})-[:IN_PROCEEDING]->(p:Proceeding)
        WHERE p.bureau_id IN $purged
        WITH DISTINCT d
        MATCH (d)-[:IN_PROCEEDING]->(p2:Proceeding)
        WITH d, collect(p2.bureau_id) AS ds
        WHERE none(dk IN ds WHERE dk IN $kept)
        RETURN id(d) AS i LIMIT $limit
        """, purged=PURGED, kept=KEPT)
    print(f"ecfs Documents purged: {n3}")
    # 4. orphan Filers
    n4 = batched_delete(
        """
        MATCH (x:Filer)
        WHERE NOT (:Filing)-[:FILED_BY]->(x)
          AND NOT (:Filing)-[:REPRESENTED_BY]->(x)
        RETURN id(x) AS i LIMIT $limit
        """)
    print(f"orphan Filers pruned: {n4}")
    print()
    print("Filing:", f"{run('MATCH (f:Filing) RETURN count(f) AS c')[0]['c']:,}")
    print("Filer:", f"{run('MATCH (x:Filer) RETURN count(x) AS c')[0]['c']:,}")
    print("ecfs Document:", run(
        "MATCH (d:Document {doc_source:'ecfs'}) RETURN count(d) AS c")[0]["c"])
    return 0

if __name__ == "__main__":
    sys.exit(main())