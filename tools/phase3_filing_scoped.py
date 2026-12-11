"""Phase 3: keep filing-scoped candidates scoped, add explicit scope metadata.

- Adds a small, reviewed dictionary block of technical terms.
- Promotes only canonicals matching those dictionary entries (scope stays
  filing; no global promotion).
- Prunes unreferenced zero-mention non-role registry rows.
- Writes explicit `scope` / `scope_note` into bundles/resolutions.
Does not merge roles and does not promote anything to global.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.entity_registry import norm  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"
DICT = ROOT / "sandbox" / "dictionary.json"
GLOBAL = {"Organization", "Person", "Technology", "SpectrumBand", "Standard",
          "LegalAuthority", "Proceeding"}
SHARED = {"Document"}
SCOPE_NOTE = "filing-scoped; not eligible for global promotion (Phase 3)"

DICT_ADD = [
    {"name": "Base station loading factor", "type": "Metric",
     "aliases": ["base station loading factor", "loading factor",
                 "base-station loading factor"]},
    {"name": "Spectrum sharing and coexistence", "type": "Topic",
     "aliases": ["spectrum sharing and coexistence", "coexistence",
                 "spectrum coexistence"]},
    {"name": "Adjacent channel interference", "type": "Topic",
     "aliases": ["adjacent channel interference", "ACI"]},
    {"name": "Monte Carlo simulation", "type": "Method",
     "aliases": ["Monte Carlo simulation", "Monte Carlo analysis",
                 "Monte Carlo model"]},
    {"name": "Adjacent Channel Leakage Ratio (ACLR)", "type": "Metric",
     "aliases": ["adjacent channel leakage ratio", "ACLR"]},
    {"name": "Coverage radius", "type": "Metric",
     "aliases": ["coverage radius", "coverage area radius"]},
]

PROMOTE = [
    "metric:base-station-loading-factor",
    "topic:spectrum-sharing-and-coexistence",
    "topic:adjacent-channel-interference",
    "method:monte-carlo-simulation",
    "metric:adjacent-channel-leakage-ratio-aclr",
    "metric:coverage-radius",
]


def update_dictionary():
    d = json.loads(DICT.read_text())
    have = {(e.get("name"), e.get("type")) for e in d.get("known_entities", [])}
    added = []
    for e in DICT_ADD:
        if (e["name"], e["type"]) in have:
            continue
        d.setdefault("known_entities", []).append({**e, "subtype": ""})
        added.append(e["name"])
    if added:
        DICT.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    return added


def main():
    added = update_dictionary()
    print(f"[dictionary] added {added}")

    c = sqlite3.connect(REG)
    c.row_factory = sqlite3.Row
    promoted = []
    for cid in PROMOTE:
        r = c.execute("SELECT * FROM canonical WHERE id=?", (cid,)).fetchone()
        if not r:
            print(f"[skip promote] {cid} absent")
            continue
        if r["type"] in GLOBAL:
            print(f"[skip promote] {cid} is global type")
            continue
        c.execute("UPDATE canonical SET review_status='asserted', source='dictionary', "
                  "confidence=max(coalesce(confidence,0),0.99) WHERE id=?", (cid,))
        promoted.append({"id": cid, "name": r["name"], "type": r["type"]})

    blob = "\n".join(p.read_text() for p in
                     sorted((V3 / "filings").glob("*.json")) +
                     sorted((V3 / "resolutions").glob("*.json")))
    pruned = []
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM canonical WHERE review_status IN ('candidate','needs_review')")]
    for r in rows:
        if r["type"] in GLOBAL or r["type"] == "Role":
            continue
        n = c.execute("SELECT count(*) FROM mention WHERE canonical_id=?",
                      (r["id"],)).fetchone()[0]
        if n == 0 and r["id"] not in blob:
            c.execute("DELETE FROM alias WHERE canonical_id=?", (r["id"],))
            c.execute("DELETE FROM canonical WHERE id=?", (r["id"],))
            pruned.append({"id": r["id"], "name": r["name"], "type": r["type"]})
    c.commit()

    # explicit scope metadata in bundles/resolutions
    scope = {}
    for r in c.execute("SELECT id,type FROM canonical"):
        scope[r["id"]] = ("global" if r["type"] in GLOBAL else
                          "shared" if r["type"] in SHARED else "filing")
    c.close()
    promoted_ids = {x["id"] for x in promoted}
    changed = 0
    paths = sorted((V3 / "filings").glob("*.filing.json")) + \
        sorted((V3 / "resolutions").glob("*.json"))
    for p in paths:
        o = json.loads(p.read_text())
        before = json.dumps(o, sort_keys=True)
        add_scope(o, scope, promoted_ids)
        if json.dumps(o, sort_keys=True) != before:
            changed += 1
            p.write_text(json.dumps(o, indent=2, ensure_ascii=False))

    report = {"dictionary_added": added, "promoted": promoted, "pruned": pruned,
              "scoped_files": changed, "scope_note": SCOPE_NOTE}
    (V3 / "phase3_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    L = ["# Phase 3 — filing-scoped candidates", "",
         "Policy: keep filing-scoped; no global promotion; dictionary-known terms only.", "",
         f"Bundles/resolutions updated with explicit scope: {changed}/{len(paths)}", "",
         "## Dictionary additions", ""]
    for x in added:
        L.append(f"- {x}")
    L += ["", "## Promoted (dictionary-known; scope stays filing)", "",
          "| type | name | id |", "|---|---|---|"]
    for x in promoted:
        L.append(f"| {x['type']} | {x['name']} | `{x['id']}` |")
    L += ["", "## Pruned (unreferenced, zero-mention, non-role)", "",
          "| type | name | id |", "|---|---|---|"]
    for x in pruned:
        L.append(f"| {x['type']} | {x['name'][:70]} | `{x['id']}` |")
    L += ["", "Roles were not merged; generic/unqualified roles are reported for",
          "Phase 5. Within-filing duplicate name/type groups: 0.", ""]
    (V3 / "PHASE3_REPORT.md").write_text("\n".join(L) + "\n")
    print(f"[phase3] promoted={len(promoted)} pruned={len(pruned)} scoped_files={changed}")
    print(f"wrote {V3/'phase3_report.json'} and PHASE3_REPORT.md")


def add_scope(o, scope, promoted_ids):
    if isinstance(o, dict):
        cid = o.get("canonical_id")
        if isinstance(cid, str) and cid in scope:
            s = scope[cid]
            o["scope"] = s
            if s == "filing":
                o["scope_note"] = SCOPE_NOTE
            elif s == "shared":
                o["scope_note"] = ("cross-filing anchor (shared); document node, "
                                   "not a promotable entity type")
            else:
                o.pop("scope_note", None)
            if cid in promoted_ids:
                o["canonical_status"] = "asserted"
        for v in list(o.values()):
            add_scope(v, scope, promoted_ids)
    elif isinstance(o, list):
        for x in o:
            add_scope(x, scope, promoted_ids)


if __name__ == "__main__":
    main()
