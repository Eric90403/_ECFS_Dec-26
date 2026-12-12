#!/usr/bin/env python3
"""Rebuild the v3 entity registry's alias index under the v1 identity key.

The alias table is a derived index keyed by identity_key() (v1's normalize_name
+ the trailing-acronym rule). v3 originally keyed it with its own weaker norm(),
so after the Move-2 change the index must be rebuilt from canonical.aliases.

Rebuilding also *reports conflicts*: keys now claimed by more than one canonical
entity — i.e. the duplicate entities the stricter key exposes. Conflicts are
listed, never silently merged.

Usage:
  venv/bin/python tools/rebuild_alias_index.py            # dry run: report only
  venv/bin/python tools/rebuild_alias_index.py --apply    # rewrite the index
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib.entity_registry import EntityRegistry  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true",
                    help="rewrite the alias table (default: dry run)")
    ap.add_argument("--backup", action="store_true",
                    help="copy the registry to gold_v3/backups/ before applying")
    ap.add_argument("--out", default="", help="write the conflict report here (JSON)")
    args = ap.parse_args()

    if args.apply and args.backup:
        import shutil
        from datetime import datetime
        reg_path = Path(EntityRegistry().path)
        bdir = reg_path.parent / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = bdir / f"{reg_path.stem}.{stamp}.sqlite"
        shutil.copy2(reg_path, dest)
        print(f"backup: {dest}")

    reg = EntityRegistry()
    before = reg.conn.execute("SELECT count(*) FROM alias").fetchone()[0]
    n_canon, n_keys, conflicts = reg.rebuild_aliases(dry_run=not args.apply)
    after = reg.conn.execute("SELECT count(*) FROM alias").fetchone()[0]

    print(f"canonical entities : {n_canon}")
    print(f"alias rows before  : {before}")
    print(f"distinct keys now  : {n_keys}")
    print(f"alias rows after   : {after}{'  (dry run — unchanged)' if not args.apply else ''}")
    print()
    print(f"CONFLICTS: {len(conflicts)} keys claimed by more than one canonical entity")
    print("(these are the duplicates the stricter key exposes — review, do not auto-merge)")
    print()

    # group by type for readability
    detail = []
    for k, ids in sorted(conflicts.items(), key=lambda x: -len(x[1])):
        names = []
        for cid in ids:
            row = reg.conn.execute(
                "SELECT name, type, review_status FROM canonical WHERE id=?",
                (cid,)).fetchone()
            names.append({"id": cid, "name": row["name"] if row else "?",
                          "type": row["type"] if row else "?",
                          "status": row["review_status"] if row else "?"})
        detail.append({"key": k, "members": names})

    for d in detail[:25]:
        print(f"  [{d['key']}]")
        for m in d["members"]:
            print(f"      {m['id']:<58} {m['status']:<10} {m['name']}")
    if len(detail) > 25:
        print(f"  ... and {len(detail) - 25} more")

    if args.out:
        Path(args.out).write_text(json.dumps(detail, indent=1))
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
