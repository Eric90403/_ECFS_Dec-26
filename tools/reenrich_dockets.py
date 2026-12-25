#!/usr/bin/env python3
"""Re-enrich ECFS dockets with Mistral 5 Nano via OpenRouter or local vLLM.

Safe, resumable orchestrator that:
  1. Keeps .env / lib/config.py untouched (local vLLM :8011 remains default for
     all future work; OpenRouter env vars are scoped ONLY to child processes).
  2. Archives existing extractions/state/recommendations per docket before
     overwriting (never deletes prior outputs).
  3. Preserves each docket's approved issues.json and issue_vectors.json
     (stable issue_ids; passes --cached-vectors-only so local GPU embedder is
     untouched during extraction).
  4. Runs extract_positions.py at high parallelism against OpenRouter's
     mistralai/mistral-5-nano endpoint (supports resuming cleanly if stopped).
  5. Audits each docket's extraction quality (with targeted parse-error retry)
     before canonicalizing recommendations (--fresh), reloading Neo4j
     (--replace-docket), restoring MAPS_TO_TOPIC crosswalks, and running
     validate_graph.py.

Usage:
  ./tools/reenrich_dockets.py --dry-run
  ./tools/reenrich_dockets.py --dockets 26-263 25-322
  ./tools/reenrich_dockets.py --extract-only     # safe while another docket loads Neo4j
  ./tools/reenrich_dockets.py --load-only --dockets 26-263
  ./tools/reenrich_dockets.py --backend local --force-reextract --dockets 24-99
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = ROOT / "venv" / "bin" / "python"

# Auto-reexec into project venv so the script works directly from any shell.
# Compare sys.prefix (not resolved binary, which symlinks to system python3).
if VENV_PYTHON.exists() and Path(sys.prefix).resolve() != (ROOT / "venv").resolve():
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])

sys.path.insert(0, str(ROOT))

from fetch.fetch_filings_docket import mark_docket_v2_enriched
from lib import config
from lib.manifest import load_ok_manifest_rows
from tools.run_docket_pipeline import audit_extractions, check_extraction_quality

# Ordered smallest -> largest filing count for rapid early verification.
DEFAULT_DOCKETS = [
    "26-263",  # 29 filings
    "25-322",  # 42 filings
    "25-168",  # 50 filings
    "25-331",  # 72 filings
    "26-54",   # 90 filings
    "22-459",  # 226 filings
    "25-306",  # 252 filings
    "25-110",  # 269 filings
]

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_KEY_INFO_URL = "https://openrouter.ai/api/v1/key"
OPENROUTER_MODEL = "mistralai/mistral-5-nano"
OPENROUTER_PASS_ENTRY = "openrouter/hermes"


def read_pass_secret(entry: str) -> str:
    try:
        out = subprocess.check_output(
            ["pass", "show", entry], text=True, stderr=subprocess.PIPE
        )
    except Exception as exc:
        raise RuntimeError(f"failed to read pass entry {entry!r}: {exc}") from exc
    key = out.strip().splitlines()[0].strip() if out.strip() else ""
    if not key:
        raise RuntimeError(f"pass entry {entry!r} returned empty secret")
    return key


def openrouter_key_status(api_key: str) -> dict:
    req = urllib.request.Request(
        OPENROUTER_KEY_INFO_URL,
        headers={"Authorization": f"Bearer {api_key}"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8")).get("data", {})


def qdrant_points(collection: str) -> int | None:
    url = f"{config.QDRANT_URL.rstrip('/')}/collections/{collection}"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return int((body.get("result") or {}).get("points_count") or 0)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def manifest_ok_sids(docket: str) -> list[str]:
    mpath = config.RAW_ROOT / "ecfs-filing-text" / docket / "manifest.jsonl"
    if not mpath.exists():
        raise RuntimeError(f"missing manifest: {mpath}")
    return sorted({str(row["sid"]) for row in load_ok_manifest_rows(mpath)})


def inspect_existing_extractions(docket: str) -> tuple[int, dict[str, int]]:
    ext_dir = config.ENRICH_ROOT / docket / "extractions"
    counts: dict[str, int] = {}
    if not ext_dir.exists():
        return 0, counts
    files = sorted(ext_dir.glob("*.json"))
    for fp in files:
        try:
            ext = json.loads(fp.read_text()).get("extractor", "unknown")
        except Exception:
            ext = "corrupt"
        counts[ext] = counts.get(ext, 0) + 1
    return len(files), counts


def other_pipeline_running() -> list[str]:
    """Detect concurrent run_docket_pipeline.py or load_enrichment.py processes."""
    me = os.getpid()
    matches: list[str] = []
    out = subprocess.check_output(["ps", "-eo", "pid,args"], text=True)
    for line in out.splitlines()[1:]:
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        pid, cmd = int(parts[0]), parts[1]
        if pid == me:
            continue
        if any(k in cmd for k in ("run_docket_pipeline.py", "load_enrichment.py")):
            matches.append(f"pid={pid}: {cmd[:110]}")
    return matches


def archive_previous_enrichment(
    docket: str, target_model: str, *, force: bool = False, dry_run: bool
) -> Path | None:
    enrich_dir = config.ENRICH_ROOT / docket
    n_files, models = inspect_existing_extractions(docket)
    if n_files == 0:
        return None
    non_target = {m: c for m, c in models.items() if m != target_model}
    if not non_target and not force:
        # Already target_model (partial or complete run) -> resume, do NOT archive.
        return None

    ts = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    archive_dir = enrich_dir / f"archive-pre-reenrich-{ts}"
    items = [
        "extractions",
        ".extract_state.json",
        "recommendations.json",
        "recommendation_vectors.json",
    ]
    present = [name for name in items if (enrich_dir / name).exists()]
    if dry_run:
        print(f"  [DRY-RUN] archive {present} -> {archive_dir} (existing extractors: {models})")
        return archive_dir

    archive_dir.mkdir(parents=True, exist_ok=False)
    for name in present:
        shutil.move(str(enrich_dir / name), str(archive_dir / name))
    (enrich_dir / "extractions").mkdir(parents=True, exist_ok=True)
    print(f"  archived {present} -> {archive_dir.name} (old extractors: {models})", flush=True)
    return archive_dir


def run_cmd(cmd: list[str], *, env: dict[str, str], dry_run: bool) -> None:
    pretty = " ".join(str(x) for x in cmd)
    if dry_run:
        print(f"  [DRY-RUN] {pretty}")
        return
    print(f"  $ {pretty}", flush=True)
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"command failed (rc={proc.returncode}): {pretty}")


def find_parse_error_targets(docket: str) -> tuple[list[str], dict[str, list[Path]]]:
    """Return (top_level_bad_sids, {sid: [bad_window_paths]}) for a docket."""
    ext_dir = config.ENRICH_ROOT / docket / "extractions"
    top_bad: list[str] = []
    win_bad: dict[str, list[Path]] = {}
    if not ext_dir.exists():
        return top_bad, win_bad
    for fp in sorted(ext_dir.glob("*.json")):
        try:
            obj = json.loads(fp.read_text())
        except Exception:
            top_bad.append(fp.stem)
            continue
        verrs = obj.get("validation_errors") or []
        if obj.get("parse_error") or any(str(e).startswith("parse_error:") for e in verrs):
            top_bad.append(fp.stem)
    for wf in sorted(ext_dir.glob("*/w*.json")):
        try:
            obj = json.loads(wf.read_text())
        except Exception:
            win_bad.setdefault(wf.parent.name, []).append(wf)
            continue
        verrs = obj.get("validation_errors") or []
        if obj.get("parse_error") or any(str(e).startswith("parse_error:") for e in verrs):
            win_bad.setdefault(wf.parent.name, []).append(wf)
    return top_bad, win_bad


def reset_parse_error_targets(
    docket: str, top_bad: list[str], win_bad: dict[str, list[Path]], *, dry_run: bool
) -> list[str]:
    """Clear only failed filings/windows from disk & .extract_state.json for targeted retry."""
    enrich_dir = config.ENRICH_ROOT / docket
    ext_dir = enrich_dir / "extractions"
    state_path = enrich_dir / ".extract_state.json"
    retry_sids = sorted(set(top_bad) | set(win_bad.keys()))
    if not retry_sids:
        return []
    if dry_run:
        bad_w_cnt = sum(len(v) for v in win_bad.values())
        print(f"  [DRY-RUN] would reset {len(top_bad)} top-level + {bad_w_cnt} bad windows "
              f"across {len(retry_sids)} filings in {docket}")
        return retry_sids

    state = json.loads(state_path.read_text()) if state_path.exists() else {"done": [], "windows_done": []}
    done = set(state.get("done") or [])
    windows_done = set(state.get("windows_done") or [])

    for sid in retry_sids:
        done.discard(sid)
        merged_file = ext_dir / f"{sid}.json"
        if merged_file.exists():
            merged_file.unlink()
    for sid, wfiles in win_bad.items():
        for wf in wfiles:
            try:
                widx = int(wf.stem[1:])
                prefix = f"{sid}#{widx}:"
                windows_done = {w for w in windows_done if not w.startswith(prefix)}
            except ValueError:
                pass
            if wf.exists():
                wf.unlink()

    tmp = state_path.with_name(f"{state_path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"done": sorted(done), "windows_done": sorted(windows_done)}))
    tmp.replace(state_path)
    return retry_sids


def summarize_docket_quality(docket: str) -> dict:
    ext_dir = config.ENRICH_ROOT / docket / "extractions"
    stats = audit_extractions(ext_dir)
    top_bad, win_bad = find_parse_error_targets(docket)
    stats["win_parse_errors"] = sum(len(v) for v in win_bad.values())
    stats["win_parse_error_filings"] = len(win_bad)
    args_total = 0
    other_args = 0
    ev_total = 0
    for fp in sorted(ext_dir.glob("*.json")):
        obj = json.loads(fp.read_text())
        for pos in obj.get("positions") or []:
            if not isinstance(pos, dict):
                continue
            for arg in pos.get("arguments") or []:
                if not isinstance(arg, dict):
                    continue
                args_total += 1
                if arg.get("arg_type") == "other":
                    other_args += 1
                ev_total += len(arg.get("evidence_spans") or [])
    stats["args_total"] = args_total
    stats["other_pct"] = round(other_args / args_total * 100, 1) if args_total else 0.0
    stats["ev_per_arg"] = round(ev_total / args_total, 2) if args_total else 0.0
    return stats


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--dockets", nargs="+", default=DEFAULT_DOCKETS,
        help=f"Dockets to re-enrich (default: {' '.join(DEFAULT_DOCKETS)})",
    )
    ap.add_argument(
        "--backend", choices=("openrouter", "local"), default="openrouter",
        help="LLM backend for this run only (default: openrouter; .env stays on local vLLM)",
    )
    ap.add_argument(
        "--model", default=None,
        help="Override model name (default: mistralai/mistral-5-nano for openrouter, "
             "config.LLM_MODEL for local)",
    )
    ap.add_argument(
        "--pass-entry", default=OPENROUTER_PASS_ENTRY,
        help=f"pass(1) entry for OpenRouter API key (default: {OPENROUTER_PASS_ENTRY})",
    )
    ap.add_argument(
        "--workers", type=int, default=None,
        help="Filing worker threads (default: 64 for openrouter, 16 for local)",
    )
    ap.add_argument(
        "--max-inflight", type=int, default=None,
        help="Global cap on concurrent LLM calls (default: 64 for openrouter, 16 for local)",
    )
    ap.add_argument("--window-threshold", type=int, default=20)
    ap.add_argument("--window-concurrency", type=int, default=8)
    ap.add_argument("--max-tokens", type=int, default=65536)
    ap.add_argument("--reasoning-effort", default="high", choices=("low", "high", "max", "off"))
    ap.add_argument("--max-pos-error-rate", type=float, default=0.15)
    ap.add_argument("--allow-high-errors", action="store_true")
    ap.add_argument("--extract-only", action="store_true",
                    help="Extract + audit only (skip canonicalize/Neo4j backup/load)")
    ap.add_argument("--load-only", action="store_true",
                    help="Skip extraction; run canonicalize (--fresh) + backup + Neo4j reload + validate")
    ap.add_argument("--skip-backup", action="store_true",
                    help="Skip load/backup_db.sh before Neo4j reload")
    ap.add_argument("--force-load", action="store_true",
                    help="Allow Neo4j backup/reload even if another pipeline process is running")
    ap.add_argument("--force-reextract", action="store_true",
                    help="Archive and re-extract even if existing files already match the target model")
    ap.add_argument("--dry-run", action="store_true",
                    help="Validate preflight and print planned actions without modifying files or calling LLM")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.extract_only and args.load_only:
        raise SystemExit("ERROR: --extract-only and --load-only are mutually exclusive")

    # Configure backend-scoped child env (never mutates .env or config.py).
    child_env = dict(os.environ, PYTHONUNBUFFERED="1")
    start_spend = None
    or_key = None

    if args.backend == "openrouter":
        target_model = args.model or OPENROUTER_MODEL
        workers = args.workers or 64
        max_inflight = args.max_inflight or 64
        or_key = read_pass_secret(args.pass_entry)
        key_info = openrouter_key_status(or_key)
        start_spend = float(key_info.get("usage", 0.0))
        rem_usd = key_info.get("limit_remaining")
        child_env.update({
            "ECFS_LLM_PROVIDER": "openai",
            "ECFS_LLM_URL": OPENROUTER_URL,
            "ECFS_LLM_MODEL": target_model,
            "ECFS_LLM_API_KEY": or_key,
            "ECFS_LLM_RAMP_CALLS": "4",
            "ECFS_LLM_RAMP_INTERVAL": "0.5",
        })
        backend_desc = (
            f"OpenRouter ({target_model}) | key={key_info.get('label')} | "
            f"remaining_budget=${rem_usd:.2f}" if rem_usd is not None
            else f"OpenRouter ({target_model})"
        )
    else:
        target_model = args.model or config.LLM_MODEL
        workers = args.workers or 12
        max_inflight = args.max_inflight or 12
        child_env.update({
            "ECFS_LLM_PROVIDER": "openai",
            "ECFS_LLM_URL": config.LLM_URL,
            "ECFS_LLM_MODEL": target_model,
        })
        backend_desc = f"Local vLLM ({config.LLM_URL}, {target_model})"

    print("=" * 78)
    print(f"ECFS Re-Enrichment Orchestrator")
    print(f"  Backend      : {backend_desc}")
    print(f"  Dockets ({len(args.dockets)})  : {', '.join(args.dockets)}")
    print(f"  Parallelism  : workers={workers}, max_inflight={max_inflight}, "
          f"window_threshold={args.window_threshold}, window_concurrency={args.window_concurrency}")
    print(f"  Reasoning    : {args.reasoning_effort} (max_tokens={args.max_tokens})")
    print(f"  Mode         : {'extract-only' if args.extract_only else 'load-only' if args.load_only else 'extract + load'}")
    print(f"  Local default: .env untouched ({config.LLM_URL} / {config.LLM_MODEL})")
    print("=" * 78, flush=True)

    # --- Preflight validation across all selected dockets ---
    plan: list[tuple[str, int, int, dict[str, int]]] = []
    total_filings = 0
    for docket in args.dockets:
        enrich_dir = config.ENRICH_ROOT / docket
        issues_path = enrich_dir / "issues.json"
        vec_path = enrich_dir / "issue_vectors.json"
        if not issues_path.exists():
            raise SystemExit(f"PREFLIGHT FAIL: missing {issues_path}")
        if not vec_path.exists():
            raise SystemExit(f"PREFLIGHT FAIL: missing {vec_path}")
        sids = manifest_ok_sids(docket)
        coll = config.docket_collection(docket)
        pts = qdrant_points(coll)
        if pts is None or pts == 0:
            raise SystemExit(f"PREFLIGHT FAIL: Qdrant collection {coll} missing or empty")
        n_ext, models = inspect_existing_extractions(docket)
        plan.append((docket, len(sids), pts, models))
        total_filings += len(sids)
        print(f"  preflight {docket:7s}: manifest_ok={len(sids):4d}  qdrant={pts:6d}  existing_ext={n_ext:4d} {models}")
    print(f"  TOTAL filings across {len(args.dockets)} dockets: {total_filings}", flush=True)

    t_all = time.monotonic()

    # --- Phase 1: Extraction + Audit ---
    if not args.load_only:
        print("\n=== PHASE 1: Extraction & Quality Audit ===", flush=True)
        for idx, (docket, expected_n, _, _) in enumerate(plan, 1):
            t0 = time.monotonic()
            print(f"\n[{idx}/{len(plan)}] Docket {docket} ({expected_n} filings)", flush=True)

            archive_previous_enrichment(
                docket, target_model, force=args.force_reextract, dry_run=args.dry_run
            )

            ext_base_cmd = [
                str(VENV_PYTHON), "tools/extract_positions.py", docket,
                "--cached-vectors-only",
                "--workers", str(workers),
                "--max-inflight", str(max_inflight),
                "--window-threshold", str(args.window_threshold),
                "--window-concurrency", str(args.window_concurrency),
                "--max-tokens", str(args.max_tokens),
                "--reasoning-effort", args.reasoning_effort,
            ]

            n_now, models_now = inspect_existing_extractions(docket)
            if (not args.dry_run and not args.force_reextract and n_now >= expected_n
                    and set(models_now.keys()) == {target_model}):
                print(f"  already extracted ({n_now}/{expected_n} files with {target_model}); checking for parse errors...", flush=True)
            else:
                run_cmd(ext_base_cmd, env=child_env, dry_run=args.dry_run)

            # Auto-heal transient upstream blips (pass 1 at configured effort)
            # and reasoning-budget overflows on dense multi-issue windows
            # (pass 2 steps down to reasoning_effort=low with >=65536 max_tokens).
            for retry_pass in range(1, 3):
                top_bad, win_bad = find_parse_error_targets(docket)
                if not top_bad and not win_bad:
                    break
                bad_w_cnt = sum(len(v) for v in win_bad.values())
                retry_sids = reset_parse_error_targets(docket, top_bad, win_bad, dry_run=args.dry_run)
                retry_cmd = list(ext_base_cmd)
                note = ""
                if retry_pass == 2:
                    idx_eff = retry_cmd.index("--reasoning-effort")
                    retry_cmd[idx_eff + 1] = "low"
                    idx_mt = retry_cmd.index("--max-tokens")
                    retry_mt = max(args.max_tokens, 65536)
                    retry_cmd[idx_mt + 1] = str(retry_mt)
                    note = f" [fallback: reasoning=low, max_tokens={retry_mt}]"
                print(
                    f"  [retry {retry_pass}/2] {docket}: resetting {len(top_bad)} failed filings + "
                    f"{bad_w_cnt} failed windows ({len(retry_sids)} filings total){note}",
                    flush=True,
                )
                if args.dry_run:
                    break
                if retry_pass > 1:
                    time.sleep(5)
                retry_file = config.ENRICH_ROOT / docket / ".retry_parse_sids.txt"
                retry_file.write_text("\n".join(retry_sids) + "\n")
                run_cmd(retry_cmd + ["--sids-file", str(retry_file)], env=child_env, dry_run=False)
                retry_file.unlink(missing_ok=True)

            if not args.dry_run:
                stats = summarize_docket_quality(docket)
                dt = time.monotonic() - t0
                print(
                    f"  audit {docket} ({dt:.1f}s): filings={stats['total_filings']}/{expected_n} | "
                    f"valid_pos={stats['valid_positions']}/{stats['total_positions']} "
                    f"({100*(1-stats['pos_error_rate']):.1f}%) | parse_err={stats['parse_errors']} | "
                    f"win_parse_err={stats['win_parse_errors']} | "
                    f"other={stats['other_pct']}% | ev/arg={stats['ev_per_arg']}",
                    flush=True,
                )
                check_extraction_quality(
                    stats,
                    max_pos_error_rate=args.max_pos_error_rate,
                    allow_high_errors=args.allow_high_errors,
                )
                if stats["win_parse_errors"] and not args.allow_high_errors:
                    raise RuntimeError(
                        f"{docket}: {stats['win_parse_errors']} window(s) across "
                        f"{stats['win_parse_error_filings']} filing(s) still have unrecovered parse_error"
                    )

    if args.extract_only:
        print("\nExtract-only complete. To canonicalize & load into Neo4j later, run:")
        print(f"  ./tools/reenrich_dockets.py --load-only --dockets {' '.join(args.dockets)}")
    else:
        # --- Phase 2: Canonicalize + Single Neo4j Backup + Replace-Docket Reload + Validate ---
        print("\n=== PHASE 2: Canonicalize Recommendations & Reload Neo4j ===", flush=True)
        running = other_pipeline_running()
        if running and not args.force_load and not args.dry_run:
            print("ABORTING Phase 2: another pipeline/loader is currently running:", file=sys.stderr)
            for r in running:
                print(f"  {r}", file=sys.stderr)
            print(
                "\nAll extractions are safely saved on disk! Once the other run finishes, run:\n"
                f"  ./tools/reenrich_dockets.py --load-only --dockets {' '.join(args.dockets)}\n"
                "(or pass --force-load to proceed anyway).",
                file=sys.stderr,
            )
            return 2

        # Canonicalize all dockets first (uses local :8003 Stella embeddings, --fresh clears old vector cache).
        for docket in args.dockets:
            enrich_dir = config.ENRICH_ROOT / docket
            run_cmd(
                [str(VENV_PYTHON), "tools/canonicalize_recommendations.py",
                 docket, "--out-dir", str(enrich_dir), "--fresh"],
                env=child_env, dry_run=args.dry_run,
            )

        if not args.skip_backup:
            run_cmd(["bash", "load/backup_db.sh"], env=child_env, dry_run=args.dry_run)

        for docket in args.dockets:
            run_cmd(
                [str(VENV_PYTHON), "load/load_enrichment.py",
                 "--docket", docket, "--replace-docket"],
                env=child_env, dry_run=args.dry_run,
            )
            run_cmd(
                [str(VENV_PYTHON), "tools/extract_band_mentions.py", docket, "--load"],
                env=child_env, dry_run=args.dry_run,
            )

        run_cmd([str(VENV_PYTHON), "load/load_topics.py"], env=child_env, dry_run=args.dry_run)
        validate_cmd = [str(VENV_PYTHON), "tools/validate_graph.py"]
        for docket in args.dockets:
            validate_cmd += ["--pending-v2-enriched", docket]
        run_cmd(validate_cmd, env=child_env, dry_run=args.dry_run)
        if not args.dry_run:
            for docket in args.dockets:
                mark_docket_v2_enriched(docket)

    total_dt = time.monotonic() - t_all
    print("\n" + "=" * 78)
    print(f"DONE in {total_dt/60:.1f} min ({total_dt:.0f}s)")
    if or_key and start_spend is not None and not args.dry_run:
        try:
            end_info = openrouter_key_status(or_key)
            end_spend = float(end_info.get("usage", start_spend))
            print(f"OpenRouter spend this run: ~${max(0.0, end_spend - start_spend):.4f} "
                  f"(remaining monthly budget: ${float(end_info.get('limit_remaining', 0.0)):.2f})")
        except Exception:
            pass
    print("=" * 78, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
