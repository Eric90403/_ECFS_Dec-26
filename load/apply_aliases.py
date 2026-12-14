"""Apply curated aliases (human-approved ER merges) — cycle-safe, W2-clean.

Resolves the alias table (aliases.csv: norm_key -> canonical display) into a
merge plan BEFORE any write (lib.er.plan_merges): union-find over
nk -> normalize(canonical) edges; survivor per component = the existing node
with the most evidence (FILED_BY + REPRESENTED_BY in-degree), ties
lexicographic. Non-survivor edges move to the survivor with filer_name_raw
PRESERVED (the old DELETE+CREATE dropped it — D51); an edge whose filing
already files under the survivor is not recreated, so the stale copy dies
with the deleted node instead of leaving parallel edges.

Why not per-row MERGE-and-delete (the old design): alias cycles oscillated
(A->B processed, then B's row recreates A) and the unconditional canonical
MERGE spawned evidence-less shells every run (W2 violations, the ESA
zombie). Nothing is created here — the survivor is always an existing node —
and zero-evidence components are pruned as shells.

After merging, the alias table is NORMALIZED: every row re-pointed at its
component's living survivor (lib.er.normalize_alias_rows), so one-hop
resolution — the loader's alias_target, future applies — always lands on a
node that exists. Dead intermediate targets made the loader resurrect merged
nodes (D51). Self-referential rows are display-only: counted, never merged.

Usage: python load/apply_aliases.py [--dry-run]
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.er import ALIAS_CSV, load_aliases, normalize_alias_rows, plan_merges
from lib.graph import driver, run

_COUNTS = ("MATCH (f:Filer) OPTIONAL MATCH (f)<-[e:FILED_BY|REPRESENTED_BY]-() "
           "WITH f, count(e) AS n RETURN f.norm_key AS nk, n")


def move_member_edges(member: str, survivor: str) -> int:
    """Move member's FILED_BY, REPRESENTED_BY, V2 TAKES_POSITION, and coalition/
    lineage edges to survivor, preserving edge properties. Duplicates (already
    present on survivor) are skipped so they die with the node instead of
    creating parallel edges. Returns edges moved."""
    moved = 0
    with driver().session() as s:
        for rel in ("FILED_BY", "REPRESENTED_BY"):
            res = s.execute_write(lambda tx, rel=rel: tx.run(
                f"""
                MATCH (fl:Filing)-[fb:{rel}]->(m:Filer {{norm_key: $member}})
                MATCH (s:Filer {{norm_key: $survivor}})
                WHERE NOT (fl)-[:{rel}]->(s)
                WITH fl, fb, s, fb.filer_name_raw AS raw
                DELETE fb
                CREATE (fl)-[ne:{rel}]->(s)
                SET ne.filer_name_raw = raw
                RETURN count(*) AS n
                """, member=member, survivor=survivor).single())
            moved += (res or {}).get("n", 0)
        res_pos = s.execute_write(lambda tx: tx.run(
            """
            MATCH (m:Filer {norm_key: $member})-[tp:TAKES_POSITION]->(pos:Position)
            MATCH (s:Filer {norm_key: $survivor})
            WHERE NOT (s)-[:TAKES_POSITION]->(pos)
            WITH tp, s, pos, properties(tp) AS props
            DELETE tp
            CREATE (s)-[ne:TAKES_POSITION]->(pos)
            SET ne = props
            RETURN count(*) AS n
            """, member=member, survivor=survivor).single())
        moved += (res_pos or {}).get("n", 0)
        for rel in ("JOINT_MEMBER", "SUCCEEDED_BY", "FORMERLY_KNOWN_AS"):
            res_out = s.execute_write(lambda tx, rel=rel: tx.run(
                f"""
                MATCH (m:Filer {{norm_key: $member}})-[r:{rel}]->(other:Filer)
                MATCH (s:Filer {{norm_key: $survivor}})
                WHERE other <> s AND NOT (s)-[:{rel}]->(other)
                WITH r, s, other, properties(r) AS props
                DELETE r
                CREATE (s)-[ne:{rel}]->(other)
                SET ne = props
                RETURN count(*) AS n
                """, member=member, survivor=survivor).single())
            moved += (res_out or {}).get("n", 0)
            res_in = s.execute_write(lambda tx, rel=rel: tx.run(
                f"""
                MATCH (other:Filer)-[r:{rel}]->(m:Filer {{norm_key: $member}})
                MATCH (s:Filer {{norm_key: $survivor}})
                WHERE other <> s AND NOT (other)-[:{rel}]->(s)
                WITH r, other, s, properties(r) AS props
                DELETE r
                CREATE (other)-[ne:{rel}]->(s)
                SET ne = props
                RETURN count(*) AS n
                """, member=member, survivor=survivor).single())
            moved += (res_in or {}).get("n", 0)
        s.execute_write(lambda tx: tx.run(
            "MATCH (m:Filer {norm_key: $member}) DETACH DELETE m",
            member=member))
    return moved


def _table_changes(aliases: dict[str, str], counts: dict[str, int],
                   merges: list[dict]):
    """Post-merge alias-table normalization plan: (changed, diff)."""
    deleted = {x["nk"] for m in merges for x in m["members"]}
    counts_post = {k: v for k, v in counts.items() if k not in deleted}
    post = plan_merges(aliases, counts_post)
    keys = sorted(set(post["resolution"].values()))
    disp_rows = run("UNWIND $keys AS nk OPTIONAL MATCH (f:Filer {norm_key: nk}) "
                    "RETURN nk, f.canonical_name AS cn", keys=keys)
    displays = {r["nk"]: r["cn"] for r in disp_rows if r["cn"]}
    changed = normalize_alias_rows(aliases, post["resolution"], displays)
    diff = [(nk, aliases[nk], changed[nk])
            for nk in aliases if changed[nk] != aliases[nk]]
    return post, changed, diff


def main() -> int:
    dry = "--dry-run" in sys.argv[1:]
    aliases = load_aliases()
    counts = {r["nk"]: r["n"] for r in run(_COUNTS)}
    plan = plan_merges(aliases, counts)
    merges, prunes = plan["merges"], plan["shell_prunes"]
    n_members = sum(len(m["members"]) for m in merges)
    print(f"alias rows: {len(aliases)} | merge components: {len(merges)} "
          f"({n_members} members) | shell prunes: {len(prunes)} | "
          f"display-only rows: {len(plan['display_only'])} | "
          f"no-op components: {plan['noops']}")
    for m in merges:
        mem = ", ".join(f"{x['nk']}({x['edges']})" for x in m["members"])
        print(f"  merge [{mem}] -> {m['survivor']}")
    for nk in prunes:
        print(f"  shell prune: {nk}")
    if plan["display_only"]:
        print("  display-only (skipped): "
              + ", ".join(plan["display_only"][:10])
              + (" ..." if len(plan["display_only"]) > 10 else ""))
    post, changed, diff = _table_changes(aliases, counts, merges)
    print(f"alias-table normalization: {len(diff)} rows to re-point")
    for nk, old, new in diff[:20]:
        print(f"  {nk}: {old!r} -> {new!r}")
    if len(diff) > 20:
        print(f"  ... and {len(diff) - 20} more")
    if dry:
        print("dry-run: no writes")
        return 0
    if post["merges"]:
        print(f"WARNING: {len(post['merges'])} components still unmerged "
              f"after this run — inspect")
    total = 0
    for m in merges:
        for x in m["members"]:
            total += move_member_edges(x["nk"], m["survivor"])
    for nk in prunes:
        run("MATCH (f:Filer {norm_key: $nk}) "
            "WHERE NOT (f)<-[:FILED_BY]-() AND NOT (f)<-[:REPRESENTED_BY]-() "
            "DETACH DELETE f", nk=nk)
    print(f"moved {total} edges; deleted {n_members} member nodes "
          f"+ {len(prunes)} shells")
    if diff:
        with ALIAS_CSV.open("w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["norm_key", "canonical"])
            for nk in aliases:  # preserve curated row order
                w.writerow([nk, changed[nk]])
        print(f"aliases.csv rewritten ({len(diff)} rows re-pointed)")
    orphans = run("MATCH (f:Filer) WHERE NOT (f)<-[:FILED_BY]-() "
                  "AND NOT (f)<-[:REPRESENTED_BY]-() RETURN count(f) AS c"
                  )[0]["c"]
    print(f"post-run orphan Filers: {orphans}")
    return 1 if orphans else 0


if __name__ == "__main__":
    sys.exit(main())
