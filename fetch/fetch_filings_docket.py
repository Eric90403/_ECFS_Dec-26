"""Tier 2 fetch: per-docket filing summaries -> append-only raw cache.

Paging (NOTES.md D5 + 2026-11-28 findings):
- date filters ONLY work as `date_received=[gte]X[lte]Y` (a paired lte is
  required; `[since]`/`[until]` fail with a bare "Failed to get filing").
- Watermark walk: page ascending by date_received; drain the trailing
  identical-timestamp block with offset paging inside an exact [ts,ts]
  window (comment-deadline blocks can hold hundreds; a naive +1ms advance
  drops them); advance watermark to ts+1ms. Identical-ms overflow (a block
  > drain-paging capacity, unobserved) would warn loudly.
- Raw JSONL per docket per run day + .state.json for resume.

Usage: fetch_filings_docket.py 02-278 [03-185 ...]
       fetch_filings_docket.py --starter
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.fetch import fetch_json, FetchError

STARTER_DOCKETS = [
    "03-185", "15-137", "12-268", "14-191", "15-78", "15-1183", "17-314",
    "02-278", "24-626",
    "18-152", "16-106", "16-42", "96-45", "06-121", "15-149", "26-131", "14-57",
]
# >1M monsters deferred per plan task 5: 17-108, 14-28

LTE_SENTINEL = "2999-12-31T00:00:00.000Z"

def to_utc(ts: str) -> str:
    """Canonical UTC ms-precision form of an ECFS timestamp (records mix Z
    and -04:00/-05:00 offsets; the API compares in UTC)."""
    s = (ts or "").strip()
    if not s:
        return ""
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

def ts_plus_1ms(ts: str) -> str:
    dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    return (dt + timedelta(milliseconds=1)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

def docket_dir(docket: str) -> tuple[Path, Path]:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    d = config.RAW_ROOT / "ecfs-filings" / docket
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{day}.jsonl", d / f"{day}.state.json"

def query_filings(docket: str, gte: str | None, lte: str, offset: int, limit: int) -> list:
    params = (f"proceedings.name={docket}&sort=date_received,ASC"
              f"&limit={limit}&offset={offset}")
    if gte is not None:  # [gte] only works paired with [lte]; none = open start
        params += f"&date_received=%5Bgte%5D{gte}%5Blte%5D{lte}"
    return fetch_json(f"{config.ECFS_BASE}/filings?{params}").get("filing") or []

def fetch_docket(docket: str) -> None:
    out, state_file = docket_dir(docket)
    state = {"watermark": None, "records": 0, "docket": docket}
    if state_file.exists():
        state = json.loads(state_file.read_text())
        if state.get("done"):
            print(f"{docket}: already complete ({state['records']} records)")
            return
    limit = config.PAGE_LIMIT
    fh = out.open("a")
    warn = []

    def write(recs):
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        state["records"] += len(recs)

    def save_state():
        state_file.write_text(json.dumps(state) + "\n")

    try:
        while True:
            wm = state["watermark"]
            recs = query_filings(docket, wm, LTE_SENTINEL, 0, limit)
            if not recs:
                state["done"] = True
                break
            write(recs)
            ts_last = max(to_utc(r.get("date_received")) for r in recs)
            n_last = sum(1 for r in recs if to_utc(r.get("date_received")) == ts_last)
            # drain the trailing identical-timestamp block
            off = n_last
            while True:
                block = query_filings(docket, ts_last, ts_last, off, limit)
                if not block:
                    break
                write(block)
                off += len(block)
            if warn and len(recs) == limit and n_last == limit:
                pass  # full-page block fully drained above
            state["watermark"] = ts_plus_1ms(ts_last)
            if state["records"] % (limit * 50) == 0:
                save_state()
                print(f"{docket}: {state['records']} records (wm {ts_last})")
            if len(recs) < limit and n_last < limit:
                state["done"] = True
                break
            if state["records"] > config.EXCLUDE_FILING_CAP:
                raise RuntimeError(
                    f"{docket} exceeded {config.EXCLUDE_FILING_CAP} records —"
                    " stop per plan exclusion rule")
    finally:
        fh.close()
        save_state()
    print(f"{docket}: done, {state['records']} records -> {out}")

def main():
    args = sys.argv[1:]
    dockets = STARTER_DOCKETS if (args and args[0] == "--starter") else args
    if not dockets:
        print(__doc__)
        sys.exit(1)
    for d in dockets:
        try:
            fetch_docket(d)
        except Exception as e:
            print(f"FAIL {d}: {e}", file=sys.stderr)
            sys.exit(2)

if __name__ == "__main__":
    main()
