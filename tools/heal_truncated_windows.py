#!/usr/bin/env python3
"""Surgically re-extract windows/filings silently truncated by the old 32k bug.

Prior to the parse_json / finish_reason='length' hardening, max_tokens=32768
truncations mid-JSON could fall through raw_decode() and silently save ONLY the
first position (typically I01/I02) with 0 errors.

This tool finds those high-confidence suspect windows/filings across existing
dockets, resets ONLY those targets (leaving all clean windows untouched),
re-extracts them at --max-tokens 65536 --reasoning-effort high, reports the
exact positions recovered, and reloads only the dockets that actually changed.

Usage:
  ./tools/heal_truncated_windows.py --dry-run
  ./tools/heal_truncated_windows.py
  ./tools/heal_truncated_windows.py --dockets 25-110 24-240 25-306
  ./tools/heal_truncated_windows.py --mode all-pos1 --dockets 25-110
  ./tools/heal_truncated_windows.py --extract-only
  ./tools/heal_truncated_windows.py --load-only --dockets 25-110 24-240
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = ROOT / "venv" / "bin" / "python"

if VENV_PYTHON.exists() and Path(sys.prefix).resolve() != (ROOT / "venv").resolve():
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])

sys.path.insert(0, str(ROOT))

from lib import config
from tools.reenrich_dockets import (
    OPENROUTER_MODEL,
    OPENROUTER_PASS_ENTRY,
    OPENROUTER_URL,
    find_parse_error_targets,
    openrouter_key_status,
    other_pipeline_running,
    read_pass_secret,
    reset_parse_error_targets,
    run_cmd,
    summarize_docket_quality,
)
from tools.run_docket_pipeline import check_extraction_quality

DEFAULT_DOCKETS = [
    "25-110",
    "24-240",
    "25-306",
    "22-459",
    "16-142",
    "25-322",
    "25-331",
    "26-54",
    "26-263",
    "25-168",
]


def _archive_extractions_dir(docket: str) -> Path | None:
    ed = config.ENRICH_ROOT / docket
    if docket == "25-110":
        cand = config.ENRICH_ROOT / "25-110-paragraph" / "extractions"
        if cand.exists():
            return cand
    archs = sorted(ed.glob("archive-pre-reenrich-*"))
    if archs:
        cand = archs[-1] / "extractions"
        if cand.exists():
            return cand
    return None


def find_suspect_truncations(
    docket: str, *, mode: str = "high-confidence"
) -> tuple[list[str], dict[str, list[Path]]]:
    """Return (single_window_sids, {sid: [suspect_window_paths]}) for a docket."""
    ext_dir = config.ENRICH_ROOT / docket / "extractions"
    arch_dir = _archive_extractions_dir(docket)
    single_sids: list[str] = []
    win_targets: dict[str, list[Path]] = {}
    if not ext_dir.exists():
        return single_sids, win_targets

    # 1. Include any explicit top-level or window-level parse errors first
    top_pe, win_pe = find_parse_error_targets(docket)
    single_set = set(top_pe)
    for sid, wfs in win_pe.items():
        win_targets.setdefault(sid, []).extend(wfs)

    # 2. Scan multi-window subfiles for len(positions) == 1 truncation fingerprint
    for wf in sorted(ext_dir.glob("*/w*.json")):
        sid = wf.parent.name
        if wf in win_targets.get(sid, []):
            continue
        try:
            obj = json.loads(wf.read_text())
        except Exception:
            win_targets.setdefault(sid, []).append(wf)
            continue
        ps = obj.get("positions") or []
        if len(ps) != 1:
            continue
        if mode == "all-pos1":
            win_targets.setdefault(sid, []).append(wf)
            continue
        iid = ps[0].get("issue_id", "") if isinstance(ps[0], dict) else ""
        old_pos = 0
        if arch_dir is not None:
            owf = arch_dir / sid / wf.name
            if owf.exists():
                try:
                    old_pos = len(json.loads(owf.read_text()).get("positions") or [])
                except Exception:
                    old_pos = 0
        if iid.endswith(":I01") or iid.endswith(":I02") or old_pos >= 3:
            win_targets.setdefault(sid, []).append(wf)

    # 3. Scan single-window filings where len(positions) == 1 and archived run had >= 4
    if arch_dir is not None:
        for fp in sorted(ext_dir.glob("*.json")):
            sid = fp.stem
            if sid in single_set or sid in win_targets:
                continue
            try:
                obj = json.loads(fp.read_text())
            except Exception:
                single_set.add(sid)
                continue
            if obj.get("windows"):
                continue
            ps = obj.get("positions") or []
            if len(ps) != 1:
                continue
            ofp = arch_dir / fp.name
            if not ofp.exists():
                continue
            try:
                old_pos = len(json.loads(ofp.read_text()).get("positions") or [])
            except Exception:
                old_pos = 0
            if old_pos >= 4:
                single_set.add(sid)

    return sorted(single_set), win_targets


def total_valid_positions(docket: str) -> int:
    ext_dir = config.ENRICH_ROOT / docket / "extractions"
    tot = 0
    for fp in ext_dir.glob("*.json"):
        o = json.loads(fp.read_text())
        vidx = o.get("valid_position_indices")
        tot += len(vidx) if isinstance(vidx, list) else len(o.get("positions") or [])
    return tot


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--dockets", nargs="+", default=DEFAULT_DOCKETS)
    ap.add_argument("--mode", choices=("high-confidence", "all-pos1"), default="high-confidence")
    ap.add_argument("--backend", choices=("openrouter", "local"), default="openrouter")
    ap.add_argument("--model", default=None)
    ap.add_argument("--pass-entry", default=OPENROUTER_PASS_ENTRY)
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--max-inflight", type=int, default=None)
    ap.add_argument("--window-threshold", type=int, default=20)
    ap.add_argument("--window-concurrency", type=int, default=16)
    ap.add_argument("--max-tokens", type=int, default=65536)
    ap.add_argument("--reasoning-effort", default="high", choices=("low", "high", "max"))
    ap.add_argument("--extract-only", action="store_true")
    ap.add_argument("--load-only", action="store_true")
    ap.add_argument("--skip-backup", action="store_true")
    ap.add_argument("--force-load", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.extract_only and args.load_only:
        raise SystemExit("ERROR: --extract-only and --load-only are mutually exclusive")

    child_env = dict(os.environ, PYTHONUNBUFFERED="1")
    or_key = None
    start_spend = None

    if args.backend == "openrouter":
        target_model = args.model or OPENROUTER_MODEL
        workers = args.workers or 64
        max_inflight = args.max_inflight or 64
        or_key = read_pass_secret(args.pass_entry)
        key_info = openrouter_key_status(or_key)
        start_spend = float(key_info.get("usage", 0.0))
        child_env.update({
            "ECFS_LLM_PROVIDER": "openai",
            "ECFS_LLM_URL": OPENROUTER_URL,
            "ECFS_LLM_MODEL": target_model,
            "ECFS_LLM_API_KEY": or_key,
            "ECFS_LLM_RAMP_CALLS": "4",
            "ECFS_LLM_RAMP_INTERVAL": "0.5",
        })
        backend_desc = f"OpenRouter ({target_model}) | remaining=${float(key_info.get('limit_remaining', 0.0)):.2f}"
    else:
        target_model = args.model or config.LLM_MODEL
        workers = args.workers or 16
        max_inflight = args.max_inflight or 16
        child_env.update({
            "ECFS_LLM_PROVIDER": "openai",
            "ECFS_LLM_URL": config.LLM_URL,
            "ECFS_LLM_MODEL": target_model,
        })
        backend_desc = f"Local vLLM ({config.LLM_URL}, {target_model})"

    print("=" * 78)
    print("ECFS Surgical Truncation Healer")
    print(f"  Backend : {backend_desc}")
    print(f"  Mode    : {args.mode} | reasoning={args.reasoning_effort} | max_tokens={args.max_tokens}")
    print("=" * 78, flush=True)

    changed_dockets: list[str] = []
    t_all = time.monotonic()

    if not args.load_only:
        total_single = total_win = total_filings = 0
        plan = []
        for docket in args.dockets:
            s_sids, w_map = find_suspect_truncations(docket, mode=args.mode)
            w_cnt = sum(len(v) for v in w_map.values())
            n_fil = len(set(s_sids) | set(w_map.keys()))
            total_single += len(s_sids)
            total_win += w_cnt
            total_filings += n_fil
            print(f"  scan {docket:7s}: single_filings={len(s_sids):3d}  windows={w_cnt:4d}  affected_filings={n_fil:3d}")
            if n_fil:
                plan.append((docket, s_sids, w_map))
        print(f"  TOTAL targets: {total_single} single-window filings + {total_win} windows across {total_filings} filings\n", flush=True)

        for docket, s_sids, w_map in plan:
            before_pos = total_valid_positions(docket)
            retry_sids = reset_parse_error_targets(docket, s_sids, w_map, dry_run=args.dry_run)
            ext_cmd = [
                str(VENV_PYTHON), "tools/extract_positions.py", docket,
                "--cached-vectors-only",
                "--workers", str(workers),
                "--max-inflight", str(max_inflight),
                "--window-threshold", str(args.window_threshold),
                "--window-concurrency", str(args.window_concurrency),
                "--max-tokens", str(args.max_tokens),
                "--reasoning-effort", args.reasoning_effort,
            ]
            if args.dry_run:
                print(f"  [DRY-RUN] heal {docket}: {len(retry_sids)} filings via {' '.join(ext_cmd)}")
                changed_dockets.append(docket)
                continue

            sids_file = config.ENRICH_ROOT / docket / ".heal_truncated_sids.txt"
            sids_file.write_text("\n".join(retry_sids) + "\n")
            try:
                run_cmd(ext_cmd + ["--sids-file", str(sids_file)], env=child_env, dry_run=False)
            finally:
                sids_file.unlink(missing_ok=True)

            stats = summarize_docket_quality(docket)
            after_pos = stats["valid_positions"]
            print(
                f"  HEALED {docket}: valid_pos {before_pos} -> {after_pos} ({after_pos - before_pos:+d}) | "
                f"parse_err={stats['parse_errors']} | win_parse_err={stats['win_parse_errors']}",
                flush=True,
            )
            check_extraction_quality(stats)
            if stats["win_parse_errors"]:
                raise RuntimeError(f"{docket}: {stats['win_parse_errors']} window parse_error(s) remain")
            changed_dockets.append(docket)
    else:
        changed_dockets = list(args.dockets)

    if args.extract_only or not changed_dockets:
        if args.extract_only and changed_dockets:
            print(f"\nExtract-only complete. Reload with:\n  ./tools/heal_truncated_windows.py --load-only --dockets {' '.join(changed_dockets)}")
    else:
        print(f"\n=== PHASE 2: Canonicalize & Reload ({', '.join(changed_dockets)}) ===", flush=True)
        running = other_pipeline_running()
        if running and not args.force_load and not args.dry_run:
            print("ABORTING Phase 2: another pipeline is running:", file=sys.stderr)
            for r in running:
                print(f"  {r}", file=sys.stderr)
            print(f"Run once finished:\n  ./tools/heal_truncated_windows.py --load-only --dockets {' '.join(changed_dockets)}", file=sys.stderr)
            return 2

        for docket in changed_dockets:
            enrich_dir = config.ENRICH_ROOT / docket
            run_cmd(
                [str(VENV_PYTHON), "tools/canonicalize_recommendations.py",
                 docket, "--out-dir", str(enrich_dir), "--fresh"],
                env=child_env, dry_run=args.dry_run,
            )
        if not args.skip_backup:
            run_cmd(["bash", "load/backup_db.sh"], env=child_env, dry_run=args.dry_run)
        for docket in changed_dockets:
            run_cmd(
                [str(VENV_PYTHON), "load/load_enrichment.py", "--docket", docket, "--replace-docket"],
                env=child_env, dry_run=args.dry_run,
            )
            run_cmd(
                [str(VENV_PYTHON), "tools/extract_band_mentions.py", docket, "--load"],
                env=child_env, dry_run=args.dry_run,
            )
        run_cmd([str(VENV_PYTHON), "load/load_topics.py"], env=child_env, dry_run=args.dry_run)
        run_cmd([str(VENV_PYTHON), "tools/validate_graph.py"], env=child_env, dry_run=args.dry_run)

    dt = time.monotonic() - t_all
    print("\n" + "=" * 78)
    print(f"DONE in {dt/60:.1f} min ({dt:.0f}s)")
    if or_key and start_spend is not None and not args.dry_run:
        try:
            end_info = openrouter_key_status(or_key)
            print(f"OpenRouter spend this run: ~${max(0.0, float(end_info.get('usage', start_spend)) - start_spend):.4f} "
                  f"(remaining: ${float(end_info.get('limit_remaining', 0.0)):.2f})")
        except Exception:
            pass
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
