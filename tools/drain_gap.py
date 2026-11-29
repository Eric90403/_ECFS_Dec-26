#!/usr/bin/env python3
"""Targeted gap drain for a stalled walk (D43 addendum).

Fetches the remaining tail (watermark -> sentinel) of a docket's CURRENT
walk field directly — no full rewalk — then self-verifies unique raw ids vs
the filingstatus aggregation like fetch_docket does. Writes into the
docket's raw cache (append-only, MERGE-safe) and updates its state file.

Usage: tools/drain_gap.py 92-264
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fetch.fetch_filings_docket import (
    LTE_SENTINEL, OFFSET_CAP, _query, _agg_total, _unique_ids, ts_plus_1ms,
)
from lib import config

def drain_gap(docket: str) -> None:
    out, state_file = (config.RAW_ROOT / "ecfs-filings" / docket / "x", None)
    d = config.RAW_ROOT / "ecfs-filings" / docket
    state_file = d / f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.state.json"
    states = sorted(d.glob("*.state.json"))
    state = json.loads(states[-1].read_text()) if states else {}
    walk = state.get("walk", "date_submission")
    wm = state.get("watermark")
    agg = _agg_total(docket)
    uniq_before = _unique_ids(docket)
    print(f"{docket}: walk={walk} wm={wm} raw_uniq={uniq_before:,} agg={agg:,}")
    if uniq_before >= agg:
        state["done"] = True
        state["agg"] = agg
        states[-1].write_text(json.dumps(state) + "\n")
        print(f"{docket}: already complete — marked done ({uniq_before:,} == agg)")
        return
    out = d / f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.jsonl"
    limit = 100
    n = 0
    while True:
        recs = _query(docket, walk, wm, LTE_SENTINEL, walk, 0, limit)
        if not recs:
            break
        with out.open("a") as fh:
            for r in recs:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        n += len(recs)
        ts_last = max((r.get(walk) or "" for r in recs), key=lambda s: s)
        # identical-ts tail drain (same cascade as the walk)
        off = sum(1 for r in recs if (r.get(walk) or "") == ts_last)
        while True:
            block = _query(docket, walk, ts_last, ts_last, walk, off, limit)
            if not block:
                break
            with out.open("a") as fh:
                for r in block:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += len(block)
            off += len(block)
            if off > OFFSET_CAP:
                raise RuntimeError(f"{docket}: block at {ts_last} exceeds cap in gap drain")
        wm = ts_plus_1ms(ts_last[:23] + "Z" if len(ts_last) == 29 else ts_last)
        state["watermark"] = wm
        state["records"] = state.get("records", 0) + n
        state["walk"] = walk
        print(f"  +{n} records, wm={wm}")
        break  # wm advanced; loop re-queries from new watermark
    uniq = _unique_ids(docket)
    if uniq < agg:
        raise RuntimeError(f"{docket}: gap drain still short {uniq:,} vs {agg:,} — loud, not silent")
    state["done"] = True
    state["agg"] = agg
    states[-1].write_text(json.dumps(state) + "\n")
    print(f"{docket}: VERIFIED COMPLETE — {uniq:,} unique raw ids == agg {agg:,}")

if __name__ == "__main__":
    drain_gap(sys.argv[1] if len(sys.argv) > 1 else "92-264")