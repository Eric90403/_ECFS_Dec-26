"""Phase 2 step 0: reconcile bundle canonical IDs with the registry.

Fixes the 13 bundle-only canonical IDs found after Phase 1. Most already have a
correct registry target (the mention table proves it); this re-points the
bundles. Two registry corrections: rename the two suffix topic IDs, and create
`topic:gps-resiliency-and-redundancy` (currently mis-aliased to GNSS jamming).
Also removes two zero-mention registry orphans.
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.entity_registry import norm  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"

spec = importlib.util.spec_from_file_location(
    "cleanup_registry", ROOT / "tools" / "cleanup_registry.py")
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


RENAMES = [
    ("topic:reference-station-networks-topic", "topic:reference-station-networks",
     "Reference station networks"),
    ("topic:light-touch-regulatory-regime-topic", "topic:light-touch-regulatory-regime",
     "Light-touch regulatory regime"),
]

BUNDLE_MAP = {
    "proceeding:fcc-proceeding-wt-docket-no-24-240-rm-11989-nextnav-petition-for-rulemaking":
        "proceeding:rm-11989-nextnav-petition-for-rulemaking",
    "technology:multilateration-location-and-monitoring-service-lms-technology":
        "technology:nextnav-m-lms-metralevel-positioning-service",
    "technology:visual-inertial-navigation-systems-vins":
        "technology:visual-inertial-navigation-systems",
    "organization:carmen-center-for-automotive-research": "organization:carmen-utc",
    "dataset:two-line-element-tle-set": "dataset:two-line-element-set-tle",
    "organization:nrg-energy-organization": "organization:nrg-energy-inc",
    "spectrumband:cbrs-3-55-3-7-ghz-band-spectrumband":
        "spectrumband:citizens-broadband-radio-service-cbrs-band-3-55-3-7-ghz",
    "document:petition-for-rulemaking-of-nextnav-inc-april-16-2024-document":
        "document:nextnav-petition-for-rulemaking-rm-11989",
    "organization:xona-space-systems-organization":
        "organization:xona-space-systems-inc",
    "legalauthority:47-c-f-r-part-27-wireless-communications-services":
        "legalauthority:fcc-part-27-rules-47-cfr-part-27",
}

CREATES = [
    ("topic:gps-resiliency-and-redundancy", "GPS resiliency and redundancy", "Topic"),
]

DELETES = [
    "technology:multilateration-pnt-technique",
    "technology:nuclear-detonation-detection-system-nds",
]

ALIAS_DELETE = [
    ("gps resiliency and redundancy", "topic:gnss-jamming-and-spoofing"),
]


def bundle_mention_ids(cid):
    ids = []
    for p in sorted((V3 / "filings").glob("*.filing.json")):
        b = json.loads(p.read_text())
        for m in b.get("enrichment", {}).get("entity_map", {}).values():
            if m.get("canonical_id") == cid and m.get("mention_id"):
                ids.append(m["mention_id"])
    return ids


def main():
    c = sqlite3.connect(REG)
    c.row_factory = sqlite3.Row
    report = {"renames": [], "creates": [], "deletes": [], "alias_deletes": [],
              "bundle_map": BUNDLE_MAP}

    for old, new, name in RENAMES:
        r = c.execute("SELECT * FROM canonical WHERE id=?", (old,)).fetchone()
        if not r or c.execute("SELECT id FROM canonical WHERE id=?", (new,)).fetchone():
            print(f"[skip rename] {old}")
            continue
        print(f"[rename] {old} -> {new} ({r['name']!r} -> {name!r})")
        c.execute("UPDATE canonical SET id=?, name=? WHERE id=?", (new, name, old))
        c.execute("UPDATE alias SET canonical_id=? WHERE canonical_id=?", (new, old))
        c.execute("UPDATE mention SET canonical_id=? WHERE canonical_id=?", (new, old))
        c.execute("DELETE FROM alias WHERE alias_norm=? AND canonical_id=?",
                  (norm(r["name"]), new))
        cleanup._set_canonical(c, new, name=name, aliases=[name],
                               replace_aliases=True)
        report["renames"].append({"old": old, "new": new, "name": name})

    for cid, name, typ in CREATES:
        if c.execute("SELECT id FROM canonical WHERE id=?", (cid,)).fetchone():
            print(f"[skip create] {cid}")
            continue
        print(f"[create] {cid} ({name!r}, {typ})")
        c.execute(
            "INSERT INTO canonical(id,name,type,subtype,aliases,description,source,"
            "confidence,review_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (cid, name, typ, "", json.dumps([name]), "bundle reconcile",
             "bundle_reconcile", 0.6, "candidate",
             datetime.now(timezone.utc).isoformat(timespec="seconds")))
        c.execute("INSERT OR IGNORE INTO alias(alias_norm,canonical_id) VALUES(?,?)",
                  (norm(name), cid))
        mids = bundle_mention_ids(cid)
        for mid in mids:
            c.execute("UPDATE mention SET canonical_id=? WHERE mention_id=?", (cid, mid))
        report["creates"].append({"id": cid, "name": name, "type": typ,
                                  "mentions_repointed": mids})

    for cid in DELETES:
        r = c.execute("SELECT * FROM canonical WHERE id=?", (cid,)).fetchone()
        if not r:
            print(f"[skip delete] {cid}")
            continue
        n = c.execute("SELECT count(*) FROM mention WHERE canonical_id=?",
                      (cid,)).fetchone()[0]
        if n:
            raise SystemExit(f"refusing delete {cid}: {n} mentions")
        print(f"[delete orphan] {cid} ({r['name']!r})")
        c.execute("DELETE FROM alias WHERE canonical_id=?", (cid,))
        c.execute("DELETE FROM canonical WHERE id=?", (cid,))
        report["deletes"].append({"id": cid, "name": r["name"]})

    for norm_key, cid in ALIAS_DELETE:
        r = c.execute("SELECT aliases FROM canonical WHERE id=?", (cid,)).fetchone()
        if r:
            aliases = json.loads(r["aliases"] or "[]")
            clean = [a for a in aliases if norm(a) != norm_key]
            if len(clean) != len(aliases):
                print(f"[strip alias] {norm_key!r} from {cid} aliases JSON")
                c.execute("UPDATE canonical SET aliases=? WHERE id=?",
                          (json.dumps(clean), cid))
                report["alias_deletes"].append({"alias": norm_key,
                                                "canonical_id": cid, "from": "aliases"})
        row = c.execute("SELECT canonical_id FROM alias WHERE alias_norm=?",
                        (norm_key,)).fetchone()
        if row and row["canonical_id"] == cid:
            print(f"[delete alias] {norm_key!r} -> {cid}")
            c.execute("DELETE FROM alias WHERE alias_norm=?", (norm_key,))
            report["alias_deletes"].append({"alias": norm_key,
                                            "canonical_id": cid, "from": "alias_table"})

    c.commit()

    id_map = {old: new for old, new, _ in RENAMES}
    id_map.update(BUNDLE_MAP)
    meta = {}
    meta_ids = set(BUNDLE_MAP.values()) | {new for _, new, _ in RENAMES} | \
        {cid for cid, _, _ in CREATES}
    for cid in meta_ids:
        r = c.execute("SELECT name,type,review_status FROM canonical WHERE id=?",
                      (cid,)).fetchone()
        if not r:
            raise SystemExit(f"bundle map target missing: {cid}")
        meta[cid] = {"name": r["name"], "type": r["type"],
                     "status": r["review_status"]}
    c.close()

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
    report["sync"] = {"files_total": len(paths), "files_changed": changed,
                      "refs": stats}
    (V3 / "drift_reconcile_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False))

    L = ["# Phase 2 — bundle/registry drift reconciliation", "",
         f"Bundles/resolutions updated: {changed}/{len(paths)}", "", "## Renamed", ""]
    for x in report["renames"]:
        L.append(f"- `{x['old']}` -> `{x['new']}` ({x['name']})")
    L += ["", "## Created", ""]
    for x in report["creates"]:
        L.append(f"- `{x['id']}` ({x['name']}); mentions re-pointed: "
                 f"{len(x['mentions_repointed'])}")
    L += ["", "## Deleted orphans", ""]
    for x in report["deletes"]:
        L.append(f"- `{x['id']}` ({x['name']})")
    L += ["", "## Bundle ID re-points", "", "| old | -> target |", "|---|---|"]
    for old, new in BUNDLE_MAP.items():
        L.append(f"| `{old}` | `{new}` |")
    (V3 / "DRIFT_RECONCILE_REPORT.md").write_text("\n".join(L) + "\n")
    print(f"[sync] updated {changed}/{len(paths)} files; {stats}")
    print(f"wrote {V3/'drift_reconcile_report.json'} and DRIFT_RECONCILE_REPORT.md")


if __name__ == "__main__":
    main()
