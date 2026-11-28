"""Tier 1 loader: raw proceedings JSONL -> MERGE Proceeding nodes.

Idempotent: MERGE on bureau_id (ECFS docket number, e.g. 17-108). Re-runs are
no-ops on loaded data. Reads only the newest COMPLETE run in
/mnt/data/_ECFS_/raw/ecfs-proceedings/.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver, run

def newest_run() -> Path:
    root = config.RAW_ROOT / "ecfs-proceedings"
    runs = sorted(d for d in root.iterdir() if (d / "COMPLETE").exists())
    if not runs:
        raise RuntimeError("no COMPLETE ecfs-proceedings run in raw cache")
    return runs[-1]

def clean(s):
    if isinstance(s, str):
        s = s.strip()
        return s or None
    return s

def main():
    run_dir = newest_run()
    src = run_dir / "proceedings.jsonl"
    print(f"loading {src}")
    batch = []
    n = 0

    def flush(batch):
        with driver().session() as s:
            s.execute_write(lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (p:Proceeding {bureau_id: row.bureau_id})
                SET p.title = row.title,
                    p.title_display = row.title_display,
                    p.kind = row.kind,
                    p.date_created = row.date_created,
                    p.date_closed = row.date_closed,
                    p.date_nprm = row.date_nprm,
                    p.date_reporting_and_order = row.date_reporting_and_order,
                    p.sunshine_start_date = row.sunshine_start_date,
                    p.sunshine_end_date = row.sunshine_end_date,
                    p.exparte_allowed = row.exparte_allowed,
                    p.flag_archived = row.flag_archived,
                    p.face_card_id = row.face_card_id,
                    p.loaded_from = row.loaded_from
                """, rows=batch))

    with src.open() as fh:
        for line in fh:
            r = json.loads(line)
            bureau_id = clean(r.get("name"))
            if not bureau_id:
                continue
            batch.append({
                "bureau_id": bureau_id,
                "title": clean(r.get("description")),
                "title_display": clean(r.get("description_display")),
                "kind": clean(r.get("flag_rulemaking_or_docket")) or None,
                "date_created": clean(r.get("date_proceeding_created")),
                "date_closed": clean(r.get("date_closed")),
                "date_nprm": clean(r.get("date_nprm")),
                "date_reporting_and_order": clean(r.get("date_reporting_and_order")),
                "sunshine_start_date": clean(r.get("sunshine_start_date")),
                "sunshine_end_date": clean(r.get("sunshine_end_date")),
                "exparte_allowed": clean(r.get("flag_exparte_allowed")),
                "flag_archived": clean(r.get("flag_archived")),
                "face_card_id": clean(r.get("face_card_id")),
                "loaded_from": str(run_dir),
            })
            if len(batch) >= 500:
                flush(batch); n += len(batch); batch = []
    if batch:
        flush(batch); n += len(batch)
    print(f"merged {n} proceedings")
    cnt = run("MATCH (p:Proceeding) RETURN count(p) AS c")[0]["c"]
    print(f"total Proceeding nodes: {cnt}")

if __name__ == "__main__":
    main()
