#!/usr/bin/env python3
"""Export per-docket excluded SIDs from the frozen RF-health-nut collection."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.rf_health_filter import (excluded_sids_for_docket, load_filter)
from tools.scan_rf_health_nuts import discover_dockets


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dockets", nargs="*", default=None)
    ap.add_argument("--filter-file", type=Path,
                    default=config.RF_HEALTH_EXCLUSIONS_PATH)
    ap.add_argument("--raw-root", type=Path, default=config.RAW_ROOT)
    ap.add_argument("--out-dir", type=Path,
                    default=config.DATA_ROOT / "reports" / "rf-health-nuts" / "purge_sids")
    args = ap.parse_args(argv)
    collection = load_filter(args.filter_file)
    if not collection.active_clusters:
        print(f"no confirmed clusters in {args.filter_file}", file=sys.stderr)
        return 1
    dockets = args.dockets or discover_dockets(args.raw_root)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    summary = []
    for docket in dockets:
        sids = excluded_sids_for_docket(
            docket, collection, raw_root=args.raw_root)
        path = args.out_dir / f"{docket}.txt"
        path.write_text("".join(f"{sid}\n" for sid in sorted(sids)))
        summary.append({"docket": docket, "sids": len(sids),
                        "path": str(path)})
        if sids:
            print(f"{docket}: {len(sids)} excluded SIDs -> {path}")
    (args.out_dir / "summary.json").write_text(json.dumps(summary, indent=1))
    print(f"TOTAL excluded SIDs: {sum(x['sids'] for x in summary)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
