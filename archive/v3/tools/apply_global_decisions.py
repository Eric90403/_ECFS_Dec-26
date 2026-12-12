"""Apply approved Phase 2 global-candidate decisions (merges only).

Reads global_candidate_decisions.json and applies rows whose final_bucket is
"merge": re-points aliases/mentions to the asserted target and deletes the
candidate canonical, then re-points bundle/resolution references.
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"

spec = importlib.util.spec_from_file_location(
    "cleanup_registry", ROOT / "tools" / "cleanup_registry.py")
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


def main():
    decisions = json.loads((V3 / "global_candidate_decisions.json").read_text())
    merges = [d for d in decisions["decisions"] if d["final_bucket"] == "merge"]
    c = sqlite3.connect(REG)
    c.row_factory = sqlite3.Row
    id_map, meta, applied = {}, {}, []
    for d in merges:
        old, target = d["id"], d["target_id"]
        r = c.execute("SELECT * FROM canonical WHERE id=?", (old,)).fetchone()
        t = c.execute("SELECT * FROM canonical WHERE id=?", (target,)).fetchone()
        if not r or not t or r["type"] != t["type"]:
            print(f"[skip merge] {old} -> {target} (missing/type mismatch)")
            continue
        print(f"[merge] {old} ({r['name']!r}) -> {target} ({t['name']!r})")
        c.execute("UPDATE alias SET canonical_id=? WHERE canonical_id=?", (target, old))
        c.execute("UPDATE mention SET canonical_id=? WHERE canonical_id=?", (target, old))
        cleanup._set_canonical(c, target, aliases=[r["name"]])
        c.execute("DELETE FROM canonical WHERE id=?", (old,))
        id_map[old] = target
        meta[target] = {"name": t["name"], "type": t["type"],
                        "status": t["review_status"]}
        applied.append({"old": old, "old_name": r["name"], "into": target,
                        "target_name": t["name"]})
    c.commit()

    stats = {k: 0 for k in ("canonical_id", "source_node", "target_node",
                            "asserted_by_id", "filer_id", "author_id",
                            "attachment_id", "addressed_to_id", "about_ids",
                            "signatory_ids")}
    changed = 0
    paths = sorted((V3 / "filings").glob("*.filing.json"))
    paths += sorted((V3 / "resolutions").glob("*.json"))
    for p in paths:
        b = json.loads(p.read_text())
        before = json.dumps(b, sort_keys=True)
        cleanup.sync_obj(b, id_map, meta, stats)
        if json.dumps(b, sort_keys=True) != before:
            changed += 1
            p.write_text(json.dumps(b, indent=2, ensure_ascii=False))
    c.close()
    report = {"applied": applied, "sync": {
        "files_total": len(paths), "files_changed": changed, "refs": stats}}
    (V3 / "global_decisions_apply_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False))
    print(f"[sync] updated {changed}/{len(paths)} files; {stats}")


if __name__ == "__main__":
    main()
