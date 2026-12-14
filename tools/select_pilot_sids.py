#!/usr/bin/env python3
"""Deterministically select a stratified pilot sample of filings for gold review (D80).

Priority strata:
  1. Petition for Rulemaking (PET RM / PETITION) if present
  2. Up to 2 OCR/docx salvaged filings
  3. Up to 2 multi-attachment filings
  4. Round-robin across filing types (COMMENT, REPLY COMM, NOTICE, other)
     ordered by filer activity descending, then sid ascending.

Usage: venv/bin/python tools/select_pilot_sids.py <docket> [--size 15]
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.manifest import dedup_manifest_rows, load_ok_manifest_rows


def select_sids(manifest_rows: list[dict], size: int = 15) -> list[str]:
    deduped = dedup_manifest_rows(manifest_rows)
    ok_rows = [r for r in deduped if r.get("status") == "ok" and r.get("sid")]
    by_sid: dict[str, dict] = {}
    att_counts: collections.Counter = collections.Counter()
    filer_counts: collections.Counter = collections.Counter()
    for r in ok_rows:
        sid = str(r["sid"])
        att_counts[sid] += 1
        if sid not in by_sid:
            by_sid[sid] = {
                "sid": sid,
                "type": (r.get("type") or "OTHER").upper(),
                "filer": (r.get("filer_raw") or "").strip(),
                "salvaged": bool(r.get("salvage")),
            }
            filer_counts[by_sid[sid]["filer"]] += 1
        elif r.get("salvage"):
            by_sid[sid]["salvaged"] = True

    all_sids = sorted(by_sid)
    if len(all_sids) <= size:
        return all_sids

    picked: list[str] = []
    seen: set[str] = set()

    def add(sid: str) -> None:
        if sid not in seen and len(picked) < size:
            seen.add(sid)
            picked.append(sid)

    rank_key = lambda sid: (-filer_counts[by_sid[sid]["filer"]], -att_counts[sid], sid)

    # 1. Petitions
    for sid in sorted((s for s in all_sids if "PET" in by_sid[s]["type"]), key=rank_key):
        add(sid)
    # 2. Salvaged (up to 2)
    for sid in sorted((s for s in all_sids if by_sid[s]["salvaged"]), key=rank_key)[:2]:
        add(sid)
    # 3. Multi-attachment (up to 2)
    for sid in sorted((s for s in all_sids if att_counts[s] > 1), key=rank_key)[:2]:
        add(sid)
    # 4. Round-robin by filing type, prioritizing types with fewest already-picked filings
    buckets: dict[str, list[str]] = collections.defaultdict(list)
    type_picked: collections.Counter = collections.Counter(
        by_sid[s]["type"] for s in picked
    )
    for sid in sorted(all_sids, key=rank_key):
        if sid not in seen:
            buckets[by_sid[sid]["type"]].append(sid)
    while len(picked) < size and any(buckets.values()):
        types = sorted(
            (t for t, q in buckets.items() if q),
            key=lambda t: (type_picked[t], t),
        )
        for t in types:
            if buckets[t] and len(picked) < size:
                chosen = buckets[t].pop(0)
                add(chosen)
                type_picked[t] += 1
    return sorted(picked)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("docket")
    ap.add_argument("--size", type=int, default=15)
    ap.add_argument("--out", type=Path, default=None)
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    man = config.RAW_ROOT / "ecfs-filing-text" / args.docket / "manifest.jsonl"
    rows = load_ok_manifest_rows(man)
    sids = select_sids(rows, size=args.size)
    out = args.out or (config.ENRICH_ROOT / args.docket / "pilot_sids.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"docket": args.docket, "size": len(sids), "sids": sids}, indent=2))
    print(f"{args.docket}: selected {len(sids)} pilot sids -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
