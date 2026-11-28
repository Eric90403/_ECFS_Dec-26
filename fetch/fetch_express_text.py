"""Express-filing text fetcher: /filing/{id} detail -> text_data -> raw cache.

Campaign hashing needs the express comment body, which the search API omits
(NOTES.md D6). This worker grinds detail fetches for express filings that
lack a stored text record. Append-only JSONL keyed by id_submission:
/mnt/data/_ECFS_/raw/ecfs-filing-text/{YYYY-MM-DD}.jsonl + .done ledger of
completed ids (per day). Safe to re-run: skips ids already fetched (any day).

Priority order: dockets already loaded (raw summaries exist), smallest first.
Usage: fetch_express_text.py [--docket 02-278] [--max N]
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.fetch import fetch_json

def done_ids() -> set[str]:
    done = set()
    root = config.RAW_ROOT / "ecfs-filing-text"
    if not root.exists():
        return done
    for f in root.glob("*.jsonl"):
        for line in f.open():
            try:
                d = json.loads(line)
            except Exception:
                continue
            if "error" in d:   # error markers are retried on later passes
                continue
            done.add(d["id_submission"])
    return done

def pending_express(limit: int | None = None, docket: str | None = None):
    """Express submission ids from raw summary cache, oldest-loaded first."""
    root = config.RAW_ROOT / "ecfs-filings"
    rows = []
    files = []
    for d in sorted(root.iterdir()):
        if docket and d.name != docket:
            continue
        files.extend(sorted(d.glob("*.jsonl")))
    for f in files:
        for line in f.open():
            r = json.loads(line)
            if r.get("express_comment") == 1:
                rows.append(str(r["id_submission"]))
    return rows

def fetch_texts(ids: list[str], max_n: int | None = None) -> None:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    root = config.RAW_ROOT / "ecfs-filing-text"
    root.mkdir(parents=True, exist_ok=True)
    out = root / f"{day}.jsonl"
    err_out = root / f"{day}.errors.jsonl"  # error markers live HERE, never
    # in the main JSONL (2026-11-28 repair: 3,433 Akamai-burst error rows
    # quarantined out of the main cache; raw cache keeps source data only)
    done = done_ids()
    todo = [i for i in ids if i not in done]
    if max_n:
        todo = todo[:max_n]
    print(f"{len(done)} already fetched; {len(todo)} to fetch")
    fetched = 0
    with out.open("a") as fh, err_out.open("a") as efh:
        for i, sid in enumerate(todo):
            try:
                d = fetch_json(f"{config.ECFS_BASE}/filing/{sid}")
            except Exception as e:
                efh.write(json.dumps({"id_submission": sid, "error": str(e),
                                      "ts": datetime.now(timezone.utc).isoformat()}) + "\n")
                efh.flush()
                continue
            fh.write(json.dumps({"id_submission": sid,
                                 "text_data": d.get("text_data")}) + "\n")
            fetched += 1
            if fetched % 100 == 0:
                fh.flush()
                print(f"  {fetched}/{len(todo)}...")
    print(f"done: {fetched} fetched -> {out}")

def main():
    args = sys.argv[1:]
    docket = None
    max_n = None
    shard = None  # (index, count) — process ids where idx % count == index
    i = 0
    while i < len(args):
        if args[i] == "--docket":
            docket = args[i + 1]; i += 2
        elif args[i] == "--max":
            max_n = int(args[i + 1]); i += 2
        elif args[i] == "--shard":
            shard = (int(args[i + 1]), int(args[i + 2])); i += 3
        else:
            i += 1
    ids = pending_express(docket=docket)
    if shard:
        idx, count = shard
        ids = [sid for n, sid in enumerate(ids) if n % count == idx]
    fetch_texts(ids, max_n)

if __name__ == "__main__":
    main()
