"""Tier 1: fetch ALL ECFS proceedings to append-only raw cache, then MERGE.

fetch step (this): page /proceedings with limit=100 into one JSONL file per
run date: /mnt/data/_ECFS_/raw/ecfs-proceedings/{YYYY-MM-DD}/proceedings.jsonl
Only the latest run is loaded (weekly full refresh is cheap).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.fetch import fetch_json

def main():
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_dir = config.RAW_ROOT / "ecfs-proceedings" / day
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "proceedings.jsonl"
    if out_file.exists():
        print(f"already fetched today: {out_file}")
        return

    limit = config.PAGE_LIMIT
    offset = 0
    total = 0
    with out_file.open("w") as fh:
        while True:
            url = f"{config.ECFS_BASE}/proceedings?limit={limit}&offset={offset}"
            try:
                data = fetch_json(url)
            except Exception as e:
                if offset and total:
                    # loud partial: report what we have and fail; loader only
                    # runs on a complete file (complete marker written after)
                    print(f"FAIL at offset {offset} after {total} records: {e}",
                          file=sys.stderr)
                    sys.exit(2)
                raise
            recs = data.get("proceeding") or []
            if not recs:
                break
            for r in recs:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            total += len(recs)
            offset += len(recs)
            if total % (limit * 20) == 0:
                print(f"  {total} proceedings...")
    (out_dir / "COMPLETE").write_text(f"{total}\n")
    print(f"done: {total} proceedings -> {out_file}")

if __name__ == "__main__":
    main()
