"""Dedupe the canonical entity registry + produce a candidate review queue.

Deterministic merges only:
  - same type + shared normalized name/alias
  - organization corporate suffixes (Inc., LLC, Ltd., Corp., Co., ...)
Roles are not merged across organizations; role noise is rejected or reclassified.

Run after a resolution pass, then re-resolve to remap bundles to kept IDs.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.entity_registry import EntityRegistry, norm  # noqa: E402
from lib.roles import canonical_role  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"
RANK = {"asserted": 0, "ecfs_filer_match": 1, "web_verified": 1,
        "candidate": 2, "needs_review": 3, "rejected": 4}
GLOBAL_TYPES = {"Organization", "Person", "Technology", "SpectrumBand",
                "Standard", "LegalAuthority", "Proceeding"}
SHARED_TYPES = {"Document"}
FILING_TYPES = {"Topic", "Metric", "Quantity", "Method", "Product",
                "Event", "Dataset", "Role", "Other", "Program"}
SUFFIXES = {"inc", "llc", "ltd", "corp", "corporation", "co", "company", "plc", "lp", "llp"}


def org_keys(name):
    keys = {norm(name)}
    toks = norm(name).split()
    while len(toks) > 1 and toks[-1] in SUFFIXES:
        toks = toks[:-1]
        keys.add(" ".join(toks))
    return {k for k in keys if k}


def main():
    reg = EntityRegistry(REG)
    c = reg.conn
    rows = [dict(r) for r in c.execute("SELECT * FROM canonical")]
    by_id = {r["id"]: r for r in rows}
    parent = {r["id"]: r["id"] for r in rows}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # role noise first
    roles_removed, roles_reclassified = [], []
    for r in rows:
        if r["type"] != "Role":
            continue
        info = canonical_role(r["name"], None)
        if info["action"] == "reclassify":
            org_name = info["title"]
            row = c.execute(
                "SELECT id FROM canonical WHERE type='Organization' AND lower(name)=lower(?)",
                (org_name,)).fetchone()
            if row:
                keep = row["id"]
            else:
                keep = reg.upsert(org_name, "Organization", source="role_reclassify",
                                  confidence=0.6, review_status="candidate")
            c.execute("UPDATE mention SET canonical_id=? WHERE canonical_id=?", (keep, r["id"]))
            c.execute("DELETE FROM canonical WHERE id=?", (r["id"],))
            by_id.pop(r["id"], None); parent.pop(r["id"], None)
            roles_reclassified.append({"from": r["id"], "to": keep, "name": r["name"]})
        elif info["action"] == "reject":
            c.execute("UPDATE mention SET canonical_id=NULL, review_status='rejected' "
                      "WHERE canonical_id=?", (r["id"],))
            c.execute("DELETE FROM canonical WHERE id=?", (r["id"],))
            by_id.pop(r["id"], None); parent.pop(r["id"], None)
            roles_removed.append({"id": r["id"], "name": r["name"]})
    c.commit()

    # union-find over name/alias keys (non-role)
    key_to_ids = defaultdict(set)
    for r in by_id.values():
        if r["type"] == "Role":
            continue
        aliases = json.loads(r["aliases"] or "[]")
        keys = {norm(r["name"])} | {norm(a) for a in aliases}
        if r["type"] == "Organization":
            for k in list(keys):
                keys |= org_keys(k)
        for k in keys:
            if k:
                key_to_ids[(r["type"], k)].add(r["id"])
    for ids in key_to_ids.values():
        ids = list(ids)
        for x in ids[1:]:
            union(ids[0], x)

    groups = defaultdict(list)
    for r in by_id.values():
        groups[find(r["id"])].append(r)

    merged = []
    for g in groups.values():
        if len(g) < 2:
            continue
        g.sort(key=lambda r: (RANK.get(r["review_status"], 9),
                              -float(r["confidence"] or 0),
                              len(r["id"]), r["id"]))
        keep = g[0]
        keep_aliases = list(dict.fromkeys(
            [keep["name"]] + json.loads(keep["aliases"] or "[]")))
        member_ids = []
        for dup in g[1:]:
            member_ids.append(dup["id"])
            for a in [dup["name"]] + json.loads(dup["aliases"] or "[]"):
                k = norm(a)
                if not k:
                    continue
                row = c.execute("SELECT canonical_id FROM alias WHERE alias_norm=?", (k,)).fetchone()
                if row and row["canonical_id"] == dup["id"]:
                    c.execute("UPDATE alias SET canonical_id=? WHERE alias_norm=?", (keep["id"], k))
                elif row and row["canonical_id"] not in (keep["id"], dup["id"]):
                    c.execute("DELETE FROM alias WHERE alias_norm=?", (k,))
                if a not in keep_aliases:
                    keep_aliases.append(a)
            c.execute("UPDATE mention SET canonical_id=? WHERE canonical_id=?", (keep["id"], dup["id"]))
            c.execute("DELETE FROM canonical WHERE id=?", (dup["id"],))
        c.execute("UPDATE canonical SET aliases=? WHERE id=?",
                  (json.dumps(keep_aliases), keep["id"]))
        merged.append({"keep": keep["id"], "merged": member_ids,
                       "name": keep["name"], "type": keep["type"]})
    c.commit()

    # candidate review
    rows = [dict(r) for r in c.execute("SELECT * FROM canonical")]
    mentions = defaultdict(lambda: {"n": 0, "docs": set()})
    for m in c.execute("SELECT canonical_id, doc_id FROM mention WHERE canonical_id IS NOT NULL"):
        if m["canonical_id"]:
            mentions[m["canonical_id"]]["n"] += 1
            mentions[m["canonical_id"]]["docs"].add(m["doc_id"])
    cands = []
    for r in rows:
        if r["review_status"] not in ("candidate", "needs_review"):
            continue
        mi = mentions[r["id"]]
        n = mi["n"]; docs = len(mi["docs"])
        if r["type"] in SHARED_TYPES:
            action = "shared"
        elif r["type"] in FILING_TYPES:
            action = "filing"
        elif n >= 2 or docs >= 2:
            action = "keep"
        else:
            action = "review"
        cands.append({"id": r["id"], "name": r["name"], "type": r["type"],
                      "status": r["review_status"], "source": r["source"],
                      "confidence": r["confidence"], "mentions": n,
                      "filings": docs, "action": action,
                      "scope": ("shared" if r["type"] in SHARED_TYPES else
                                "filing" if r["type"] in FILING_TYPES else "global")})
    cands.sort(key=lambda x: (-x["mentions"], -x["filings"], x["type"], x["name"]))
    by_type = Counter(x["type"] for x in cands)
    by_action = Counter(x["action"] for x in cands)
    by_scope = Counter(x["scope"] for x in cands)

    report = {
        "merged_groups": merged,
        "role_noise_removed": roles_removed,
        "role_noise_reclassified": roles_reclassified,
        "candidates": len(cands),
        "by_type": dict(by_type.most_common()),
        "by_action": dict(by_action.most_common()),
        "by_scope": dict(by_scope.most_common()),
    }
    (V3 / "dedupe_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))

    glob = [x for x in cands if x["scope"] == "global"]
    fil = [x for x in cands if x["scope"] == "filing"]
    shr = [x for x in cands if x["scope"] == "shared"]
    L = ["# Candidate review — v3 registry", "",
         f"Generated from `{REG}`. Deterministic merges only; no auto-assert.", "",
         "## Dedupe summary", "",
         f"- merged groups: **{len(merged)}**",
         f"- roles reclassified: **{len(roles_reclassified)}**",
         f"- role noise removed: **{len(roles_removed)}**",
         f"- candidates remaining: **{len(cands)}** ({len(glob)} global / {len(shr)} shared / {len(fil)} filing-scoped)",
         f"- by type: {dict(by_type.most_common())}",
         f"- by suggested action: {dict(by_action.most_common())}", "",
         "## Global candidates (promote/merge/reject after review)", "",
         "| action | type | name | mentions | filings | status | source | id |",
         "|---|---|---|---:|---:|---|---|---|"]
    for x in glob[:200]:
        L.append(f"| {x['action']} | {x['type']} | {x['name'][:80]} | {x['mentions']} | "
                 f"{x['filings']} | {x['status']} | {x['source']} | `{x['id']}` |")
    if len(glob) > 200:
        L.append(f"| … | | {len(glob)-200} more | | | | | |")
    L += ["", "## Shared anchors (Document) — cross-filing, not global-promotion candidates", "",
          "| type | count | examples |", "|---|---:|---|"]
    for typ, n in Counter(x["type"] for x in shr).most_common():
        ex = ", ".join(x["name"] for x in shr if x["type"] == typ)[:120]
        L.append(f"| {typ} | {n} | {ex} |")
    L += ["", "## Filing-scoped candidates (do not promote globally)", "",
          "These are topics, metrics, quantities, methods, products, events, roles,"
          " documents, and other filing-specific entities. Keep them scoped to the"
          " filing (or merge them deterministically within the filing); do not make"
          " them global canonical entities without a separate dictionary review.", "",
          "| type | count | examples |", "|---|---:|---|"]
    for typ, n in Counter(x["type"] for x in fil).most_common():
        ex = ", ".join(x["name"] for x in fil if x["type"] == typ)[:120]
        L.append(f"| {typ} | {n} | {ex} |")
    L += ["", "## How to review", "",
          "- `keep`: a global entity appearing in at least two mentions or two filings; still a candidate until a human confirms.",
          "- `review`: a single-mention global entity; confirm it is worth keeping globally.",
          "- `shared`: cross-filing document anchor; shared node, not a promotable entity type.",
          "- `filing`: keep scoped to the filing; do not promote globally.",
          "- Web verification is opt-in; no trusted search adapter is configured, so do not bulk-verify.", ""]
    (V3 / "CANDIDATE_REVIEW.md").write_text("\n".join(L) + "\n")
    print(json.dumps({k: report[k] for k in ("candidates", "by_type", "by_action")}, indent=2))
    print(f"merged {len(merged)} groups; roles reclassified {len(roles_reclassified)}, "
          f"removed {len(roles_removed)}")


if __name__ == "__main__":
    main()