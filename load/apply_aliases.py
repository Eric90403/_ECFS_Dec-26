"""Apply curated aliases (human-approved ER merges) to existing data.

For each alias row (norm_key -> canonical):
  1. ensure the canonical Filer exists
  2. if a distinct Filer node exists with the alias norm_key, redirect its
     FILED_BY / REPRESENTED_BY edges to the canonical (raw names preserved on
     the edges), drop its REVIEW_PAIR edges, delete the alias node
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.er import load_aliases, normalize_name
from lib.graph import driver

def main():
    aliases = load_aliases()
    merged = 0
    with driver().session() as s:
        for nk, canonical in sorted(aliases.items()):
            canon_norm = normalize_name(canonical)
            res = s.execute_write(lambda tx: tx.run(
                """
                MERGE (c:Filer {norm_key: $canonNorm})
                  ON CREATE SET c.canonical_name = $canonical, c.norm_version = $nv
                WITH c
                OPTIONAL MATCH (a:Filer {norm_key: $nk})
                WITH c, a WHERE a IS NOT NULL AND a <> c
                CALL (a, c) {
                  MATCH (a)<-[f:FILED_BY]-(fl:Filing)
                  DELETE f
                  CREATE (fl)-[:FILED_BY]->(c)
                  RETURN count(*) AS n1
                }
                CALL (a, c) {
                  OPTIONAL MATCH (a)<-[g:REPRESENTED_BY]-(fl2:Filing)
                  WITH g, fl2 LIMIT 10000
                  WITH g, fl2 WHERE fl2 IS NOT NULL
                  DELETE g
                  CREATE (fl2)-[:REPRESENTED_BY]->(c)
                  RETURN count(*) AS n2
                }
                OPTIONAL MATCH (a)-[rp:REVIEW_PAIR]-()
                DELETE rp
                WITH DISTINCT a
                DETACH DELETE a
                RETURN true AS ok
                """, nk=nk, canonNorm=canon_norm, canonical=canonical,
                nv="1").single())
            if res and res["ok"]:
                merged += 1
    print(f"applied {merged}/{len(aliases)} alias rows")

if __name__ == "__main__":
    main()
