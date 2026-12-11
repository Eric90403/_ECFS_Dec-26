"""Promote recurring global candidates to asserted; sync v3 bundle statuses.

Criteria: global entity type, review_status='candidate', >=2 mentions or >=2
filings, and no trailing type-suffix artifact (those stay in the cleanup queue).
No canonical IDs are changed; only status. Reload afterwards.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"
GLOBAL = {"Organization", "Person", "Technology", "SpectrumBand", "Standard",
          "LegalAuthority", "Proceeding"}
TYPE_SUFFIX = re.compile(
    r"\s*\((Organization|Person|Technology|SpectrumBand|Standard|Metric|"
    r"LegalAuthority|Proceeding|Role|Topic|Document|Product|Dataset|Method|"
    r"Quantity|Event)\)\s*$", re.I)


def main():
    c = sqlite3.connect(REG); c.row_factory = sqlite3.Row
    mentions = defaultdict(lambda: {"n": 0, "docs": set()})
    for m in c.execute("SELECT canonical_id, doc_id FROM mention WHERE canonical_id IS NOT NULL"):
        mentions[m["canonical_id"]]["n"] += 1
        mentions[m["canonical_id"]]["docs"].add(m["doc_id"])
    promoted, skipped = [], []
    for r in c.execute("SELECT * FROM canonical"):
        if r["type"] not in GLOBAL or r["review_status"] != "candidate":
            continue
        mi = mentions[r["id"]]
        if mi["n"] < 2 and len(mi["docs"]) < 2:
            continue
        if TYPE_SUFFIX.search(r["name"] or ""):
            skipped.append({"id": r["id"], "name": r["name"], "type": r["type"],
                            "reason": "trailing type suffix; cleanup queue"})
            continue
        c.execute("UPDATE canonical SET review_status='asserted', "
                  "source='promoted:recurring', confidence=max(coalesce(confidence,0),0.85) "
                  "WHERE id=?", (r["id"],))
        promoted.append({"id": r["id"], "name": r["name"], "type": r["type"],
                         "mentions": mi["n"], "filings": len(mi["docs"])})
    c.commit()
    ids = {x["id"] for x in promoted}
    by_type = Counter(x["type"] for x in promoted)

    # sync bundle statuses
    synced = 0
    for p in sorted((V3 / "filings").glob("*.filing.json")):
        b = json.loads(p.read_text()); changed = False
        e = b.get("enrichment") or {}
        for m in (e.get("entity_map") or {}).values():
            if m.get("canonical_id") in ids:
                m["canonical_status"] = "asserted"
                m["review_status"] = "asserted"
                changed = True
        for m in e.get("mentions") or []:
            if m.get("canonical_id") in ids:
                m["canonical_status"] = "asserted"
                changed = True
        if changed:
            p.write_text(json.dumps(b, indent=2, ensure_ascii=False))
            synced += 1

    report = {
        "promoted": len(promoted),
        "by_type": dict(by_type.most_common()),
        "skipped_type_suffix": skipped,
        "bundles_synced": synced,
        "items": sorted(promoted, key=lambda x: (x["type"], -x["mentions"], x["name"])),
    }
    (V3 / "promotion_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    L = ["# Candidate promotion — recurring global entities", "",
         f"Promoted **{len(promoted)}** recurring global candidates to `asserted`; "
         f"synced {synced} bundles. No canonical IDs changed.", "",
         f"By type: {dict(by_type.most_common())}", "",
         "| Type | Name | Mentions | Filings |", "|---|---|---:|---:|"]
    for x in report["items"]:
        L.append(f"| {x['type']} | {x['name'][:80]} | {x['mentions']} | {x['filings']} |")
    L += ["", "## Skipped for cleanup (trailing type suffix)", ""]
    for x in skipped:
        L.append(f"- `{x['id']}` — {x['name']}")
    (V3 / "PROMOTION_REPORT.md").write_text("\n".join(L) + "\n")
    print(f"promoted {len(promoted)} ({dict(by_type.most_common())}); "
          f"skipped {len(skipped)}; synced {synced} bundles")


if __name__ == "__main__":
    main()