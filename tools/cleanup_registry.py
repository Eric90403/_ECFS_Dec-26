"""Phase 1 registry cleanup: strip type suffixes, merge duplicates, sync bundles.

Applies the recorded cleanup decisions to the SQLite registry, then rewrites
every canonical-id reference in gold_v3 filings/resolutions so the registry and
bundles agree. Deterministic and re-runnable; no entities are asserted without
a recorded decision.

Decisions live in RENAMES / MERGES / PROMOTIONS / TAGS below. Run with
--dry-run to print the plan without writing.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.entity_registry import norm, slug  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"
TYPE_SUFFIX = re.compile(
    r"\s*\((Organization|Person|Technology|SpectrumBand|Standard|Metric|"
    r"LegalAuthority|Proceeding|Role|Topic|Document|Product|Dataset|Method|"
    r"Quantity|Event)\)\s*$", re.I)

# old_id, new_id, name, type, status, source, confidence, aliases
RENAMES = [
    ("technology:global-positioning-system-gps-technology",
     "technology:global-positioning-system-gps",
     "Global Positioning System (GPS)", "Technology", "asserted",
     "cleanup:phase1", 0.9,
     ["Global Positioning System (GPS)", "GPS", "US GPS", "NAVSTAR GPS"]),
    ("technology:radio-frequency-identification-rfid-technology",
     "technology:radio-frequency-identification-rfid",
     "Radio Frequency Identification (RFID)", "Technology", "asserted",
     "cleanup:phase1", 0.9,
     ["Radio Frequency Identification (RFID)", "Radio Frequency Identification",
      "RFID", "RFID tags and readers"]),
    ("organization:mintz-organization", "organization:mintz",
     "Mintz", "Organization", "asserted", "cleanup:phase1", 0.85,
     ["Mintz", "Mintz Levin", "Mintz, Levin, Cohn, Ferris, Glovsky and Popeo, P.C."]),
    ("person:russell-fox-person", "person:russell-fox",
     "Russell Fox", "Person", "asserted", "cleanup:phase1", 0.85,
     ["Russell Fox"]),
    ("technology:iridium-satellite-time-and-location-technology",
     "technology:iridium-satellite-time-and-location",
     "Iridium Satellite Time and Location", "Technology", "asserted",
     "cleanup:phase1", 0.85,
     ["Iridium Satellite Time and Location", "Iridium STL", "Iridium TIME",
      "Iridium Time and Location Service", "Iridium Satellite Time and Location (STL)",
      "STL", "Iridium PNT"]),
]

# old_id, target_id, extra aliases (target may not exist for bundle-only ids)
MERGES = [
    ("technology:positioning-navigation-and-timing-services",
     "technology:positioning-navigation-and-timing-pnt",
     ["Positioning, Navigation, and Timing"]),
    ("technology:positioning-navigation-and-timing",
     "technology:positioning-navigation-and-timing-pnt",
     ["Positioning, Navigation, and Timing"]),
    ("technology:iridium-satellite-time-and-location-stl",
     "technology:iridium-satellite-time-and-location",
     ["Iridium Satellite Time and Location (STL)"]),
]

# id, status, source, confidence
PROMOTIONS = [
    ("proceeding:wt-docket-no-25-110", "asserted", "promoted:review", 0.9),
]

# id -> subtype (retain as distinct concept; no status change)
TAGS = {
    "technology:nationwide-full-power-5g-wireless-broadband-network": "Network",
}


def _alias_upsert(c, cid, aliases):
    for a in aliases:
        k = norm(a)
        if not k:
            continue
        row = c.execute("SELECT canonical_id FROM alias WHERE alias_norm=?", (k,)).fetchone()
        if row is None:
            c.execute("INSERT INTO alias(alias_norm,canonical_id) VALUES(?,?)", (k, cid))


def _set_canonical(c, cid, name=None, type_=None, status=None, source=None,
                   confidence=None, subtype=None, aliases=None,
                   replace_aliases=False):
    r = c.execute("SELECT * FROM canonical WHERE id=?", (cid,)).fetchone()
    if not r:
        return None
    old = dict(r)
    old_aliases = [] if replace_aliases else json.loads(old["aliases"] or "[]")
    merged_aliases = list(dict.fromkeys(
        ([name] if name else []) + list(aliases or []) + old_aliases))
    c.execute(
        "UPDATE canonical SET name=?, type=?, subtype=?, aliases=?, source=?, "
        "confidence=?, review_status=? WHERE id=?",
        (name or old["name"], type_ or old["type"],
         old["subtype"] if subtype is None else subtype,
         json.dumps(merged_aliases),
         source or old["source"],
         old["confidence"] if confidence is None else confidence,
         status or old["review_status"], cid))
    _alias_upsert(c, cid, merged_aliases)
    return old


def strip_suffix_aliases(c, dry, only_ids=None):
    removed = []
    ids = set(only_ids) if only_ids else None
    for r in c.execute("SELECT id,name,aliases FROM canonical").fetchall():
        if ids is not None and r["id"] not in ids:
            continue
        aliases = json.loads(r["aliases"] or "[]")
        clean = [a for a in aliases if not TYPE_SUFFIX.search(a or "")]
        if len(clean) == len(aliases):
            continue
        removed.append({"id": r["id"], "removed": [a for a in aliases if a not in clean]})
        if not dry:
            c.execute("UPDATE canonical SET aliases=? WHERE id=?",
                      (json.dumps(clean), r["id"]))
            for a in aliases:
                if TYPE_SUFFIX.search(a or ""):
                    c.execute("DELETE FROM alias WHERE alias_norm=? AND canonical_id=?",
                              (norm(a), r["id"]))
    if removed:
        print(f"[suffix aliases] stripped on {len(removed)} canonicals")
    return removed


def sweep_suffix(c, dry):
    swept, skipped = [], []
    rows = [dict(r) for r in c.execute("SELECT * FROM canonical")]
    for r in rows:
        if not TYPE_SUFFIX.search(r["name"] or ""):
            continue
        clean = TYPE_SUFFIX.sub("", r["name"]).strip()
        new_id = f"{(r['type'] or 'other').lower()}:{slug(clean)}"
        exists = c.execute("SELECT id FROM canonical WHERE id=?", (new_id,)).fetchone()
        same = c.execute(
            "SELECT id FROM canonical WHERE type=? AND lower(name)=lower(?) AND id<>?",
            (r["type"], clean, r["id"])).fetchone()
        if not clean or new_id == r["id"] or exists or same:
            skipped.append({"id": r["id"], "name": r["name"],
                            "reason": "empty/target exists/self"})
            continue
        print(f"[suffix sweep] {r['id']} -> {new_id} ({r['name']!r} -> {clean!r}; "
              f"{r['review_status']} kept)")
        if not dry:
            c.execute("UPDATE canonical SET id=? WHERE id=?", (new_id, r["id"]))
            c.execute("UPDATE alias SET canonical_id=? WHERE canonical_id=?", (new_id, r["id"]))
            c.execute("UPDATE mention SET canonical_id=? WHERE canonical_id=?", (new_id, r["id"]))
            aliases = [a for a in json.loads(r["aliases"] or "[]")
                       if not TYPE_SUFFIX.search(a or "")]
            aliases = list(dict.fromkeys([clean] + aliases))
            c.execute("UPDATE canonical SET name=?, aliases=? WHERE id=?",
                      (clean, json.dumps(aliases), new_id))
            _alias_upsert(c, new_id, aliases)
            c.execute("DELETE FROM alias WHERE alias_norm=? AND canonical_id=?",
                      (norm(r["name"]), new_id))
        swept.append({"old": r["id"], "new": new_id, "old_name": r["name"],
                      "name": clean, "status": r["review_status"]})
    return swept, skipped


def apply_registry(dry, sweep=False):
    c = sqlite3.connect(REG)
    c.row_factory = sqlite3.Row
    before = c.execute("SELECT count(*) FROM canonical").fetchone()[0]
    report = {"renames": [], "merges": [], "promotions": [], "tags": [],
              "bundle_only_merges": []}

    for old_id, new_id, name, typ, status, source, conf, aliases in RENAMES:
        r = c.execute("SELECT * FROM canonical WHERE id=?", (old_id,)).fetchone()
        exists = c.execute("SELECT id FROM canonical WHERE id=?", (new_id,)).fetchone()
        if not r:
            print(f"[skip rename] {old_id} absent (already applied?)")
            continue
        if exists:
            raise SystemExit(f"refusing rename: target exists {new_id}")
        print(f"[rename] {old_id} -> {new_id} ({r['name']!r} -> {name!r})")
        if not dry:
            c.execute("UPDATE canonical SET id=? WHERE id=?", (new_id, old_id))
            c.execute("UPDATE alias SET canonical_id=? WHERE canonical_id=?", (new_id, old_id))
            c.execute("UPDATE mention SET canonical_id=? WHERE canonical_id=?", (new_id, old_id))
            c.execute("DELETE FROM alias WHERE alias_norm=? AND canonical_id=?",
                      (norm(r["name"]), new_id))
            _set_canonical(c, new_id, name, typ, status, source, conf,
                           aliases=aliases, replace_aliases=True)
        report["renames"].append({"old": old_id, "new": new_id,
                                  "old_name": r["name"], "name": name,
                                  "status": status, "source": source})

    for old_id, target, extra in MERGES:
        r = c.execute("SELECT * FROM canonical WHERE id=?", (old_id,)).fetchone()
        if not r:
            print(f"[skip merge] {old_id} absent (bundle-only or already applied)")
            report["bundle_only_merges"].append(
                {"old": old_id, "into": target, "aliases": extra})
            continue
        if not c.execute("SELECT id FROM canonical WHERE id=?", (target,)).fetchone():
            raise SystemExit(f"merge target missing: {target}")
        print(f"[merge] {old_id} ({r['name']!r}) -> {target}")
        if not dry:
            c.execute("UPDATE alias SET canonical_id=? WHERE canonical_id=?", (target, old_id))
            c.execute("UPDATE mention SET canonical_id=? WHERE canonical_id=?", (target, old_id))
            _set_canonical(c, target, aliases=[r["name"]] + extra)
            c.execute("DELETE FROM canonical WHERE id=?", (old_id,))
        report["merges"].append({"old": old_id, "into": target,
                                 "old_name": r["name"], "aliases": [r["name"]] + extra})

    for cid, status, source, conf in PROMOTIONS:
        r = c.execute("SELECT * FROM canonical WHERE id=?", (cid,)).fetchone()
        if not r:
            print(f"[skip promote] {cid} absent")
            continue
        print(f"[promote] {cid} {r['review_status']} -> {status}")
        if not dry:
            _set_canonical(c, cid, status=status, source=source, confidence=conf)
        report["promotions"].append({"id": cid, "old_status": r["review_status"],
                                     "status": status, "source": source})

    for cid, subtype in TAGS.items():
        r = c.execute("SELECT * FROM canonical WHERE id=?", (cid,)).fetchone()
        if not r:
            print(f"[skip tag] {cid} absent")
            continue
        print(f"[tag] {cid} subtype={subtype} (status {r['review_status']} kept)")
        if not dry:
            _set_canonical(c, cid, subtype=subtype)
        report["tags"].append({"id": cid, "subtype": subtype,
                               "status": r["review_status"]})

    report["suffix_alias_cleanup"] = strip_suffix_aliases(
        c, dry, only_ids=None if sweep else [r[1] for r in RENAMES])
    if sweep:
        swept, skipped = sweep_suffix(c, dry)
    else:
        swept, skipped = [], []
    report["suffix_sweep"] = swept
    report["suffix_sweep_skipped"] = skipped

    if not dry:
        c.commit()
    after = c.execute("SELECT count(*) FROM canonical").fetchone()[0]
    report["canonicals_before"] = before
    report["canonicals_after"] = after
    c.close()
    return report


def build_maps(extra=None):
    id_map = dict(extra or {})
    for old, new, *_ in RENAMES:
        id_map[old] = new
    for old, target, _ in MERGES:
        id_map[old] = target
    meta = {}
    c = sqlite3.connect(REG)
    c.row_factory = sqlite3.Row
    for cid in set(id_map.values()) | {x[0] for x in PROMOTIONS}:
        r = c.execute("SELECT name,type,review_status FROM canonical WHERE id=?",
                      (cid,)).fetchone()
        if r:
            meta[cid] = {"name": r["name"], "type": r["type"],
                         "status": r["review_status"]}
    c.close()
    return id_map, meta


def remap(value, id_map):
    return id_map.get(value, value)


def sync_obj(o, id_map, meta, stats):
    if isinstance(o, dict):
        cid = o.get("canonical_id")
        if isinstance(cid, str) and cid in id_map:
            o["canonical_id"] = id_map[cid]
            cid = o["canonical_id"]
            stats["canonical_id"] += 1
        if isinstance(cid, str) and cid in meta:
            m = meta[cid]
            if m.get("name"):
                o["canonical_name"] = m["name"]
            if m.get("type"):
                o["canonical_type"] = m["type"]
            if m.get("status"):
                o["canonical_status"] = m["status"]
        nid = o.get("node_id")
        if isinstance(nid, str) and nid in id_map:
            o["node_id"] = id_map[nid]
        for k in ("source_node", "target_node", "asserted_by_id"):
            v = o.get(k)
            if isinstance(v, str) and v in id_map:
                o[k] = id_map[v]
                stats[k] += 1
        for k in ("filer_id", "author_id", "attachment_id", "addressed_to_id"):
            v = o.get(k)
            if isinstance(v, str) and v in id_map:
                o[k] = id_map[v]
                stats[k] += 1
        for k in ("about_ids", "signatory_ids"):
            v = o.get(k)
            if isinstance(v, list):
                new = [id_map.get(x, x) for x in v]
                if new != v:
                    o[k] = new
                    stats[k] += 1
        for k, v in list(o.items()):
            sync_obj(v, id_map, meta, stats)
    elif isinstance(o, list):
        for x in o:
            sync_obj(x, id_map, meta, stats)


def sync_files(dry, extra=None):
    id_map, meta = build_maps(extra)
    paths = sorted((V3 / "filings").glob("*.filing.json"))
    paths += sorted((V3 / "resolutions").glob("*.json"))
    changed = 0
    stats = {k: 0 for k in ("canonical_id", "source_node", "target_node",
                            "asserted_by_id", "filer_id", "author_id",
                            "attachment_id", "addressed_to_id", "about_ids",
                            "signatory_ids")}
    for p in paths:
        b = json.loads(p.read_text())
        before = json.dumps(b, sort_keys=True)
        sync_obj(b, id_map, meta, stats)
        after = json.dumps(b, sort_keys=True)
        if before != after:
            changed += 1
            if not dry:
                p.write_text(json.dumps(b, indent=2, ensure_ascii=False))
    print(f"[sync] {'would update' if dry else 'updated'} {changed}/{len(paths)} files; {stats}")
    return {"files_total": len(paths), "files_changed": changed, "refs": stats}


def write_report(report, sync):
    report["sync"] = sync
    (V3 / "cleanup_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    L = ["# Phase 1 cleanup — registry", "",
         f"Canonicals: {report['canonicals_before']} -> {report['canonicals_after']}",
         f"Bundles/resolutions updated: {sync['files_changed']}/{sync['files_total']}", ""]
    if report["renames"]:
        L += ["## Renamed (type-suffix -> clean)", "",
              "| old id | new id | old name | kept name | status | source |",
              "|---|---|---|---|---|---|"]
        for x in report["renames"]:
            L.append(f"| `{x['old']}` | `{x['new']}` | {x['old_name']} | "
                     f"{x['name']} | {x['status']} | {x['source']} |")
        L.append("")
    if report["merges"]:
        L += ["## Merged", "", "| old id | old name | into | aliases added |",
              "|---|---|---|---|"]
        for x in report["merges"]:
            L.append(f"| `{x['old']}` | {x['old_name']} | `{x['into']}` | "
                     f"{', '.join(dict.fromkeys(x['aliases']))} |")
        L.append("")
    if report.get("bundle_only_merges"):
        L += ["## Bundle-only reconciliations (graph IDs re-pointed; no registry row)", "",
              "| old id | into | aliases |", "|---|---|---|"]
        for x in report["bundle_only_merges"]:
            L.append(f"| `{x['old']}` | `{x['into']}` | "
                     f"{', '.join(dict.fromkeys(x['aliases']))} |")
        L.append("")
    if report["promotions"]:
        L += ["## Promoted", "", "| id | old status | new status | source |",
              "|---|---|---|---|"]
        for x in report["promotions"]:
            L.append(f"| `{x['id']}` | {x['old_status']} | {x['status']} | {x['source']} |")
        L.append("")
    if report["tags"]:
        L += ["## Retained as distinct concept (no assert)", "",
              "| id | subtype | status |", "|---|---|---|"]
        for x in report["tags"]:
            L.append(f"| `{x['id']}` | {x['subtype']} | {x['status']} |")
        L += ["",
              "The nationwide 5G network is an umbrella technology class (AT&T, "
              "T-Mobile, Verizon), distinct from `technology:nextnav-5g-nr-based-3d-pnt-service`. "
              "Its current mentions are NextNav-specific and should be re-resolved in Phase 2.", ""]
    if report.get("suffix_sweep"):
        L += ["## Suffix sweep (single-mention candidates; status unchanged)", "",
              "| old id | new id | old name | name | status |",
              "|---|---|---|---|---|"]
        for x in report["suffix_sweep"]:
            L.append(f"| `{x['old']}` | `{x['new']}` | {x['old_name']} | "
                     f"{x['name']} | {x['status']} |")
        L += ["", "These remain in the Phase 2 review queue; only the type suffix "
              "and id were cleaned.", ""]
    (V3 / "CLEANUP_REPORT.md").write_text("\n".join(L) + "\n")


def _key(item):
    return item.get("old") or item.get("id") or json.dumps(item, sort_keys=True)


def merge_reports(base, new):
    out = dict(new)
    for k in ("renames", "merges", "bundle_only_merges", "promotions", "tags",
              "suffix_sweep", "suffix_alias_cleanup", "suffix_sweep_skipped"):
        seen = {_key(x) for x in base.get(k, [])}
        out[k] = list(base.get(k, [])) + [x for x in new.get(k, []) if _key(x) not in seen]
    for m in out.get("merges", []):
        m["aliases"] = list(dict.fromkeys(m.get("aliases", [])))
    out["canonicals_before"] = base.get("canonicals_before", new.get("canonicals_before"))
    out["canonicals_after"] = new.get("canonicals_after", base.get("canonicals_after"))
    return out


def main():
    args = sys.argv[1:]
    dry = "--dry-run" in args
    sweep = "--sweep-suffix" in args
    report = apply_registry(dry, sweep=sweep)
    extra = {x["old"]: x["new"] for x in report.get("suffix_sweep") or []}
    sync = sync_files(dry, extra)
    if not dry:
        rp = V3 / "cleanup_report.json"
        if rp.exists():
            base = json.loads(rp.read_text())
            if sync["files_changed"] == 0 and base.get("sync"):
                sync = base["sync"]
            report = merge_reports(base, report)
        write_report(report, sync)
        print(f"wrote {rp} and {V3/'CLEANUP_REPORT.md'}")
    else:
        print("[dry-run] no writes")


if __name__ == "__main__":
    main()
