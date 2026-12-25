#!/usr/bin/env python3
"""End-to-end resumable docket orchestrator & autonomous incremental runner (D80).

Supports three execution modes:
  1. Human-gated onboarding (default): pauses cleanly with exit code 10 at human
     approval gates (`issue_spine` required; `pilot_eval` skippable via
     `--skip-pilot`; `entity_hygiene` deferred by default unless
     `--require-entity-gate` is passed).
  2. Single-command unattended onboarding (`--auto`): auto-approves
     `issue_spine` and skips `pilot_extract` to run Stages 0-8 end-to-end in
     one invocation while keeping all automated quality, backup, and 20/20 graph
     validation guards active.
  3. Autonomous ECFS monitor mode (`--incremental`): requires `issue_spine`
     already approved; re-runs delta stages (`preflight`, `v1_ingest`,
     `entity_hygiene`, `fetch_and_salvage`, `chunk_and_index`, `full_extract`,
     `load_and_verify`) without stopping Neo4j or blocking on human gates.

Usage:
  venv/bin/python tools/run_docket_pipeline.py 26-263 --enroll --auto
  venv/bin/python tools/run_docket_pipeline.py 26-263 --enroll --pilot-size 10
  venv/bin/python tools/run_docket_pipeline.py 26-263 --approve issue_spine --pilot-size 10
  venv/bin/python tools/run_docket_pipeline.py 26-263 --approve pilot_eval
  venv/bin/python tools/run_docket_pipeline.py 26-263 --incremental
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fetch.fetch_filing_texts import standard_sids
from fetch.fetch_filings_docket import enroll_docket_in_registry, mark_docket_v2_enriched
from lib import anchor_docs, config
from lib.manifest import load_latest_manifest_rows, load_ok_manifest_rows
from lib.pipeline_state import GATES, STAGES, PipelineState
from load.load_truth_spine import load_staff_docs
from tools.chunk_filing_texts import resolve_bureau_code
from tools.index_chunks_qdrant import load_chunks, prepare_chunks

EXIT_WAITING_GATE = 10
INCREMENTAL_SKIP_STAGES = {"issue_spine", "pilot_extract"}


@dataclass
class StageResult:
    metrics: dict[str, Any] = field(default_factory=dict)
    paused_gate: str | None = None


@dataclass
class PipelineContext:
    docket: str
    state: PipelineState
    incremental: bool = False
    enroll: bool = False
    require_entity_gate: bool = False
    skip_pilot: bool = False
    pilot_size: int = 15
    workers: int = 52
    max_inflight: int = 52
    window_threshold: int = 20
    window_concurrency: int = 6
    max_tokens: int = 65536
    reasoning_effort: str = "high"
    max_pos_error_rate: float = 0.15
    allow_high_errors: bool = False
    sync_fr: bool = False
    skip_backup: bool = False
    anchors: list[str] | None = None
    force_stage: str | None = None
    dry_run: bool = False
    api_base: str = field(
        default_factory=lambda: os.environ.get("ECFS_RESEARCH_API_URL", "http://127.0.0.1:8005").rstrip("/")
    )

    @property
    def enrich_dir(self) -> Path:
        return config.ENRICH_ROOT / self.docket


def _service_health_url(endpoint_url: str) -> str:
    parsed = urllib.parse.urlparse(endpoint_url)
    return f"{parsed.scheme}://{parsed.netloc}/health"


def _http_json(url: str, *, method: str = "GET", payload: dict | None = None,
               timeout: int = 30) -> tuple[int, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        body = json.loads(raw) if raw.strip().startswith(("{", "[")) else raw
        return resp.status, body


def _run_cmd(cmd: list[str], *, allowed_rc: tuple[int, ...] = (0,),
             dry_run: bool = False) -> int:
    pretty = " ".join(str(x) for x in cmd)
    if dry_run:
        print(f"  [DRY-RUN] {pretty}")
        return 0
    print(f"  $ {pretty}", flush=True)
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env)
    if proc.returncode not in allowed_rc:
        raise RuntimeError(f"command failed (rc={proc.returncode}): {pretty}")
    return proc.returncode


def _py(*script_and_args: str) -> list[str]:
    return [sys.executable, *script_and_args]


def _csv_data_rows(path: Path) -> int:
    if not path.exists():
        return 0
    with path.open(newline="", encoding="utf-8", errors="replace") as fh:
        return sum(1 for _ in csv.DictReader(fh))


def audit_extractions(ext_dir: Path) -> dict[str, Any]:
    """Compute filing-level, window-level, and position-level validation metrics."""
    files = sorted(ext_dir.glob("*.json")) if ext_dir.exists() else []
    total_filings = len(files)
    filings_with_errors = 0
    parse_errors = 0
    window_parse_errors = 0
    total_positions = 0
    valid_positions = 0
    for fpath in files:
        data = json.loads(fpath.read_text())
        errs = data.get("validation_errors") or []
        if errs:
            filings_with_errors += 1
        if data.get("parse_error") or any(str(e).startswith("parse_error:") for e in errs):
            parse_errors += 1
        positions = data.get("positions") or []
        total_positions += len(positions)
        valid_idx = data.get("valid_position_indices")
        if valid_idx is None:
            valid_positions += 0 if errs else len(positions)
        else:
            valid_positions += len(valid_idx)
    if ext_dir.exists():
        for wpath in sorted(ext_dir.glob("*/w*.json")):
            wdata = json.loads(wpath.read_text())
            werrs = wdata.get("validation_errors") or []
            if wdata.get("parse_error") or any(str(e).startswith("parse_error:") for e in werrs):
                window_parse_errors += 1
    invalid_positions = max(0, total_positions - valid_positions)
    return {
        "total_filings": total_filings,
        "filings_with_errors": filings_with_errors,
        "filing_error_rate": round(filings_with_errors / total_filings, 4) if total_filings else 0.0,
        "parse_errors": parse_errors,
        "window_parse_errors": window_parse_errors,
        "total_positions": total_positions,
        "valid_positions": valid_positions,
        "invalid_positions": invalid_positions,
        "pos_error_rate": round(invalid_positions / total_positions, 4) if total_positions else 0.0,
    }


def check_extraction_quality(
    stats: dict[str, Any],
    *,
    max_pos_error_rate: float = 0.15,
    allow_high_errors: bool = False,
) -> None:
    if allow_high_errors or stats["total_filings"] == 0:
        return
    if stats["parse_errors"] > 0:
        raise RuntimeError(
            f"extraction quality guard failed: {stats['parse_errors']} filing(s) hit unrecovered parse_error"
        )
    if stats.get("window_parse_errors", 0) > 0:
        raise RuntimeError(
            f"extraction quality guard failed: {stats['window_parse_errors']} window(s) hit unrecovered parse_error"
        )
    if stats["valid_positions"] == 0:
        raise RuntimeError(
            f"extraction quality guard failed: 0 valid positions across {stats['total_filings']} filing(s)"
        )
    if stats["pos_error_rate"] > max_pos_error_rate:
        raise RuntimeError(
            f"extraction quality guard failed: position error rate "
            f"{stats['pos_error_rate']:.1%} exceeds --max-pos-error-rate {max_pos_error_rate:.1%} "
            f"({stats['invalid_positions']}/{stats['total_positions']} invalid)"
        )


# ---------------------------------------------------------------- stage handlers

def stage_preflight(ctx: PipelineContext) -> StageResult:
    if ctx.dry_run:
        return StageResult(metrics={"dry_run": True})

    checks: dict[str, str] = {}
    from lib.graph import run as graph_run
    res = graph_run("RETURN 1 AS ok")
    if not res or res[0].get("ok") != 1:
        raise RuntimeError("Neo4j preflight query failed")
    checks["neo4j"] = "ok"

    endpoints = {
        "qdrant": f"{config.QDRANT_URL.rstrip('/')}/collections",
        "research_api": f"{ctx.api_base}/health",
        "embed": _service_health_url(config.EMBED_URL),
        "rerank": _service_health_url(config.RERANK_URL),
    }
    if config.LLM_PROVIDER != "bedrock":
        endpoints["llm"] = _service_health_url(config.LLM_URL)

    for name, url in endpoints.items():
        try:
            code, _ = _http_json(url, timeout=15)
        except Exception as exc:
            raise RuntimeError(f"preflight {name} ({url}) failed: {exc}") from exc
        if code != 200:
            raise RuntimeError(f"preflight {name} ({url}) returned HTTP {code}")
        checks[name] = "ok"

    enrolled_changed = False
    if ctx.enroll:
        enrolled_changed = enroll_docket_in_registry(
            ctx.docket, bureau=resolve_bureau_code(ctx.docket)
        )
    checks["enrolled_changed"] = str(enrolled_changed)
    return StageResult(metrics=checks)


def _resolve_docket_title(docket: str) -> str:
    raw_dir = config.RAW_ROOT / "ecfs-filings" / docket
    if not raw_dir.exists():
        return ""
    for path in sorted(raw_dir.glob("*.jsonl")):
        for line in path.open(errors="replace"):
            try:
                rec = json.loads(line)
            except Exception:
                continue
            for proc in rec.get("proceedings") or []:
                if proc.get("name") == docket and (proc.get("description") or "").strip():
                    return str(proc["description"]).strip()
    return ""


def stage_v1_ingest(ctx: PipelineContext) -> StageResult:
    _run_cmd(_py("fetch/fetch_filings_docket.py", ctx.docket), dry_run=ctx.dry_run)
    if ctx.enroll and not ctx.dry_run:
        enroll_docket_in_registry(
            ctx.docket,
            bureau=resolve_bureau_code(ctx.docket),
            title=_resolve_docket_title(ctx.docket),
        )
    _run_cmd(_py("load/load_filings.py", ctx.docket), dry_run=ctx.dry_run)
    _run_cmd(_py("load/load_bureaus.py", ctx.docket), dry_run=ctx.dry_run)
    if not ctx.dry_run:
        staff_n = load_staff_docs(docket_filter=ctx.docket)
    else:
        staff_n = 0
    if ctx.sync_fr:
        _run_cmd(_py("fetch/fetch_fr.py"), dry_run=ctx.dry_run)
        _run_cmd(_py("load/load_fr.py"), dry_run=ctx.dry_run)
        _run_cmd(_py("load/load_taxonomy.py"), dry_run=ctx.dry_run)
        _run_cmd(_py("load/load_agency_signals.py"), dry_run=ctx.dry_run)
    _run_cmd(_py("tools/validate_graph.py"), dry_run=ctx.dry_run)
    party_sids = len(standard_sids(ctx.docket)) if not ctx.dry_run else 0
    return StageResult(metrics={"party_filings": party_sids, "staff_docs": staff_n})


def stage_entity_hygiene(ctx: PipelineContext) -> StageResult:
    enrich = ctx.enrich_dir
    enrich.mkdir(parents=True, exist_ok=True)
    filer_csv = enrich / "filer_merge_candidates.csv"
    lf_csv = enrich / "lawfirm_merge_candidates.csv"

    _run_cmd(_py("tools/verify_filers.py", "harvest", "--docket", ctx.docket), dry_run=ctx.dry_run)
    _run_cmd(
        _py("tools/verify_filers.py", "search", "--docket", ctx.docket,
            "--tier", "1", "--provider", "brave", "--workers", "8"),
        dry_run=ctx.dry_run,
    )
    _run_cmd(_py("tools/verify_lawfirms.py", "harvest", "--docket", ctx.docket), dry_run=ctx.dry_run)
    _run_cmd(
        _py("tools/verify_lawfirms.py", "search", "--docket", ctx.docket, "--provider", "brave"),
        dry_run=ctx.dry_run,
    )
    _run_cmd(
        _py("tools/verify_lawfirms.py", "scrape", "--docket", ctx.docket, "--wiki-only"),
        dry_run=ctx.dry_run,
    )
    _run_cmd(
        _py("tools/synthesize_filers.py", "--docket", ctx.docket, "--out", str(filer_csv)),
        dry_run=ctx.dry_run,
    )
    _run_cmd(
        _py("tools/synthesize_lawfirms.py", "--docket", ctx.docket, "--out", str(lf_csv)),
        dry_run=ctx.dry_run,
    )

    f_rows = _csv_data_rows(filer_csv) if not ctx.dry_run else 0
    lf_rows = _csv_data_rows(lf_csv) if not ctx.dry_run else 0
    total = f_rows + lf_rows
    ctx.state.set_pending_entity_candidates(
        filer_rows=f_rows,
        lawfirm_rows=lf_rows,
        files=[str(filer_csv), str(lf_csv)],
    )

    if ctx.state.is_gate_approved("entity_merges"):
        _run_cmd(_py("load/apply_aliases.py"), dry_run=ctx.dry_run)
        _run_cmd(_py("tools/validate_graph.py"), dry_run=ctx.dry_run)
        return StageResult(metrics={"filer_candidates": f_rows, "lawfirm_candidates": lf_rows, "aliases_applied": True})

    if total > 0 and ctx.require_entity_gate and not ctx.incremental:
        ctx.state.mark_waiting_gate(
            "entity_hygiene",
            gate="entity_merges",
            review_files=[str(filer_csv), str(lf_csv)],
            summary=f"{total} entity merge candidate(s) ({f_rows} filer, {lf_rows} law firm)",
        )
        return StageResult(paused_gate="entity_merges")

    if total > 0:
        print(
            f"  [entity_hygiene] deferred {total} merge candidate(s) "
            f"({f_rows} filer -> {filer_csv}, {lf_rows} law firm -> {lf_csv}); "
            f"apply anytime via tools/apply_review_decisions.py --worksheet <csv>"
        )
    return StageResult(metrics={"filer_candidates": f_rows, "lawfirm_candidates": lf_rows, "deferred": True})


def _is_content_quarantine(reason: str) -> bool:
    low = (reason or "").lower()
    return any(tok in low for tok in ("low-signal", "magic check", "oversize"))


def stage_fetch_and_salvage(ctx: PipelineContext) -> StageResult:
    _run_cmd(_py("fetch/fetch_filing_texts.py", ctx.docket), allowed_rc=(0, 2), dry_run=ctx.dry_run)
    if ctx.dry_run:
        return StageResult(metrics={"dry_run": True})

    text_dir = config.RAW_ROOT / "ecfs-filing-text" / ctx.docket
    state_path = text_dir / ".state.json"
    manifest_path = text_dir / "manifest.jsonl"
    fstate = json.loads(state_path.read_text()) if state_path.exists() else {}
    mrows = load_latest_manifest_rows(manifest_path)

    has_magic = any("magic check" in (v.get("reason") or "") for v in fstate.values() if v.get("status") == "quarantined") or any(
        "magic check" in (r.get("quarantine_reason") or "") for r in mrows if r.get("status") == "quarantined"
    )
    if has_magic:
        _run_cmd(_py("tools/docx_salvage.py", ctx.docket))

    fstate = json.loads(state_path.read_text()) if state_path.exists() else {}
    mrows = load_latest_manifest_rows(manifest_path)
    has_low = any("low-signal" in (v.get("reason") or "") for v in fstate.values() if v.get("status") == "quarantined") or any(
        "low-signal" in (r.get("quarantine_reason") or "") for r in mrows if r.get("status") == "quarantined"
    )
    if has_low:
        _run_cmd(_py("tools/ocr_salvage.py", ctx.docket))

    fstate = json.loads(state_path.read_text()) if state_path.exists() else {}
    transient = [
        sid for sid, v in fstate.items()
        if v.get("status") == "quarantined" and not _is_content_quarantine(v.get("reason") or "")
    ]
    if transient:
        print(f"  retrying {len(transient)} transient fetch quarantine(s)...")
        _run_cmd(_py("fetch/fetch_filing_texts.py", ctx.docket), allowed_rc=(0, 2))
        fstate = json.loads(state_path.read_text()) if state_path.exists() else {}

    done = sum(1 for v in fstate.values() if v.get("status") == "done")
    quarantined = sum(1 for v in fstate.values() if v.get("status") == "quarantined")
    salvaged_ocr = sum(1 for v in fstate.values() if v.get("salvage") == "ocr")
    salvaged_docx = sum(1 for v in fstate.values() if v.get("salvage") == "docx-pandoc")
    expected_party = len(standard_sids(ctx.docket))
    if expected_party > 0 and done == 0:
        raise RuntimeError(f"{ctx.docket}: 0/{expected_party} party filings succeeded text extraction")
    return StageResult(metrics={
        "done": done,
        "quarantined": quarantined,
        "salvaged_ocr": salvaged_ocr,
        "salvaged_docx": salvaged_docx,
    })


def _qdrant_collection_points(collection: str) -> int | None:
    url = f"{config.QDRANT_URL.rstrip('/')}/collections/{collection}"
    try:
        code, body = _http_json(url, timeout=15)
        if code == 200 and isinstance(body, dict):
            return int((body.get("result") or {}).get("points_count") or 0)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return None


def stage_chunk_and_index(ctx: PipelineContext) -> StageResult:
    _run_cmd(_py("tools/chunk_filing_texts.py", ctx.docket), dry_run=ctx.dry_run)
    collection = config.docket_collection(ctx.docket)
    existing_pts = None if ctx.dry_run else _qdrant_collection_points(collection)

    idx_cmd = _py("tools/index_chunks_qdrant.py", "--docket", ctx.docket, "--batch", "128")
    if existing_pts is not None:
        idx_cmd.append("--reuse-vectors")
    _run_cmd(idx_cmd, dry_run=ctx.dry_run)
    if ctx.dry_run:
        return StageResult(metrics={"dry_run": True, "collection": collection})

    chunks, meta = load_chunks(ctx.docket)
    expected = len(prepare_chunks(chunks, meta, min_words=2))
    actual = _qdrant_collection_points(collection) or 0
    if expected > 0 and actual != expected:
        raise RuntimeError(
            f"Qdrant point-count mismatch on {collection}: expected {expected} prepared chunks, got {actual}"
        )
    return StageResult(metrics={
        "collection": collection,
        "raw_chunks": len(chunks),
        "points_count": actual,
    })


def issue_spine_incomplete_reasons(
    meta: dict[str, Any] | None,
    anchor_plan: dict[str, Any] | None = None,
) -> list[str]:
    """Return reasons an issue_spine extraction must not auto-approve."""
    reasons: list[str] = []
    if isinstance(meta, dict) and meta:
        if meta.get("truncated"):
            reasons.append("anchor source was truncated")
        cov = meta.get("coverage_ratio")
        if isinstance(cov, (int, float)) and cov < 1.0:
            reasons.append(f"anchor coverage {cov:.1%} < 100%")
        chunks_total = meta.get("chunks_total")
        chunks_ok = meta.get("chunks_succeeded")
        if isinstance(chunks_total, int) and isinstance(chunks_ok, int) and chunks_ok < chunks_total:
            reasons.append(f"only {chunks_ok}/{chunks_total} anchor chunks succeeded")
    if isinstance(anchor_plan, dict):
        adv_docs = [d for d in (anchor_plan.get("documents") or []) if d.get("adversarial")]
        if anchor_plan.get("has_adversarial_petitions") or adv_docs:
            reasons.append(
                f"{len(adv_docs) or 'adversarial'} adversarial petition anchor(s) "
                f"(e.g. Petition to Deny/Stay) — verify single-polarity issue framing"
            )
    return reasons


def stage_issue_spine(ctx: PipelineContext) -> StageResult:
    enrich = ctx.enrich_dir
    issues_path = enrich / "issues.json"
    meta_path = enrich / "issues_meta.json"
    if ctx.dry_run:
        return StageResult(metrics={"dry_run": True})

    manifest_path = anchor_docs.materialize_anchors(ctx.docket, overrides=ctx.anchors)
    anchor_plan = json.loads(manifest_path.read_text())
    if not issues_path.exists() or ctx.force_stage == "issue_spine":
        _run_cmd(_py(
            "tools/extract_issues.py",
            ctx.docket,
            "--anchor-manifest",
            str(manifest_path),
            "--reasoning-effort",
            ctx.reasoning_effort,
        ))
    if not issues_path.exists():
        raise RuntimeError(f"missing {issues_path} after extract_issues.py")
    issues = json.loads(issues_path.read_text())
    if not issues:
        raise RuntimeError(f"{issues_path} contains 0 issues")

    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    incomplete_reasons = issue_spine_incomplete_reasons(meta, anchor_plan)
    anchor_files = [d.get("text_path") or d.get("url") or "" for d in anchor_plan.get("documents", [])]
    review_files = [str(issues_path)]
    if meta_path.exists():
        review_files.append(str(meta_path))
    review_files.extend([str(manifest_path), *anchor_files])

    summary = (
        f"mode={anchor_plan.get('mode')} | {len(issues)} issues extracted "
        f"from {[d.get('label') for d in anchor_plan.get('documents', [])]}"
    )
    if meta:
        summary += (
            f" | strategy={meta.get('strategy')} | "
            f"coverage={float(meta.get('coverage_ratio', 1.0)):.1%}"
        )
    if incomplete_reasons:
        gate_info = (ctx.state.data.get("gates") or {}).get("issue_spine") or {}
        if gate_info.get("approved_by") != "owner":
            ctx.state.data.setdefault("gates", {})["issue_spine"] = {"approved": False}
            ctx.state.save()
        banner = (
            "INCOMPLETE ANCHOR COVERAGE"
            if any("truncated" in r or "coverage" in r or "chunks" in r for r in incomplete_reasons)
            else "ISSUE SPINE REVIEW REQUIRED"
        )
        summary = f"{banner} ({'; '.join(incomplete_reasons)}) | {summary}"

    if not ctx.state.is_gate_approved("issue_spine"):
        ctx.state.mark_waiting_gate(
            "issue_spine",
            gate="issue_spine",
            review_files=review_files,
            summary=summary,
        )
        return StageResult(paused_gate="issue_spine")

    metrics: dict[str, Any] = {"mode": anchor_plan.get("mode"), "issues": len(issues)}
    for key in ("strategy", "source_chars", "coverage_ratio", "chunks_total", "truncated"):
        if key in meta:
            metrics[key] = meta[key]
    return StageResult(metrics=metrics)


def stage_pilot_extract(ctx: PipelineContext) -> StageResult:
    if ctx.skip_pilot:
        return StageResult(metrics={"skipped": True})

    enrich = ctx.enrich_dir
    pilot_path = enrich / "pilot_sids.json"
    eval_path = enrich / "eval_samples.json"
    gold_dir = config.GOLD_ROOT / ctx.docket

    _run_cmd(_py("tools/select_pilot_sids.py", ctx.docket, "--size", str(ctx.pilot_size)), dry_run=ctx.dry_run)
    _run_cmd(
        _py(
            "tools/extract_positions.py",
            ctx.docket,
            "--sids-file", str(pilot_path),
            "--workers", str(ctx.workers),
            "--max-inflight", str(ctx.max_inflight),
            "--window-threshold", str(ctx.window_threshold),
            "--window-concurrency", str(ctx.window_concurrency),
            "--max-tokens", str(ctx.max_tokens),
            "--reasoning-effort", ctx.reasoning_effort,
        ),
        dry_run=ctx.dry_run,
    )
    _run_cmd(_py("tools/prepare_gold.py", "--docket", ctx.docket), dry_run=ctx.dry_run)
    _run_cmd(_py("tools/eval_samples.py", "--docket", ctx.docket), dry_run=ctx.dry_run)
    if ctx.dry_run:
        return StageResult(metrics={"dry_run": True})

    stats = audit_extractions(enrich / "extractions")
    summary = (
        f"pilot filings={stats['total_filings']} | valid_positions={stats['valid_positions']}/{stats['total_positions']} "
        f"(pos_error_rate={stats['pos_error_rate']:.1%}, filing_error_rate={stats['filing_error_rate']:.1%})"
    )
    if not ctx.state.is_gate_approved("pilot_eval"):
        ctx.state.mark_waiting_gate(
            "pilot_extract",
            gate="pilot_eval",
            review_files=[str(gold_dir), str(eval_path), str(pilot_path)],
            summary=summary,
        )
        return StageResult(paused_gate="pilot_eval")
    return StageResult(metrics=stats)


def stage_full_extract(ctx: PipelineContext) -> StageResult:
    enrich = ctx.enrich_dir
    enrich.mkdir(parents=True, exist_ok=True)
    ext_dir = enrich / "extractions"
    ext_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = config.RAW_ROOT / "ecfs-filing-text" / ctx.docket / "manifest.jsonl"
    ok_sids = sorted({str(r["sid"]) for r in load_ok_manifest_rows(manifest_path)}) if not ctx.dry_run else []
    if ctx.force_stage == "full_extract":
        remaining = ok_sids
    else:
        remaining = [sid for sid in ok_sids if not (ext_dir / f"{sid}.json").exists()]

    rem_file = enrich / "remaining_sids.txt"
    if not ctx.dry_run:
        rem_file.write_text("\n".join(remaining) + ("\n" if remaining else ""))

    if remaining or ctx.dry_run:
        ext_cmd = _py(
            "tools/extract_positions.py",
            ctx.docket,
            "--sids-file", str(rem_file),
            "--workers", str(ctx.workers),
            "--max-inflight", str(ctx.max_inflight),
            "--window-threshold", str(ctx.window_threshold),
            "--window-concurrency", str(ctx.window_concurrency),
            "--max-tokens", str(ctx.max_tokens),
            "--reasoning-effort", ctx.reasoning_effort,
        )
        if ctx.force_stage == "full_extract":
            ext_cmd.append("--fresh")
        _run_cmd(ext_cmd, dry_run=ctx.dry_run)
    else:
        print(f"  {ctx.docket}: 0 remaining filings to extract (all {len(ok_sids)} already extracted)")

    if ctx.dry_run:
        return StageResult(metrics={"dry_run": True})

    stats = audit_extractions(ext_dir)
    print(
        f"  extraction audit: filings={stats['total_filings']} "
        f"(filing_err={stats['filing_error_rate']:.1%}), "
        f"positions={stats['valid_positions']}/{stats['total_positions']} valid "
        f"(pos_err={stats['pos_error_rate']:.1%}, parse_errors={stats['parse_errors']})"
    )
    check_extraction_quality(
        stats,
        max_pos_error_rate=ctx.max_pos_error_rate,
        allow_high_errors=ctx.allow_high_errors,
    )

    rec_path = enrich / "recommendations.json"
    if not ctx.incremental or remaining or not rec_path.exists():
        _run_cmd(_py("tools/canonicalize_recommendations.py", ctx.docket, "--out-dir", str(enrich)))
    return StageResult(metrics={**stats, "newly_extracted": len(remaining)})


def _verify_live_api(ctx: PipelineContext) -> dict[str, Any]:
    collection = config.docket_collection(ctx.docket)
    issues_path = ctx.enrich_dir / "issues.json"
    issues = json.loads(issues_path.read_text()) if issues_path.exists() else []
    probe_query = issues[0]["name"] if issues else f"Docket {ctx.docket}"

    last_err: Exception | None = None
    for attempt in range(4):
        try:
            c1, dossier = _http_json(f"{ctx.api_base}/docket/{ctx.docket}/dossier", timeout=20)
            c2, pos = _http_json(f"{ctx.api_base}/docket/{ctx.docket}/positions", timeout=20)
            c3, grag = _http_json(
                f"{ctx.api_base}/search/graphrag",
                method="POST",
                payload={"query": probe_query, "collection": collection, "top_k": 5, "rerank": True},
                timeout=60,
            )
            if (c1, c2, c3) != (200, 200, 200):
                raise RuntimeError(f"unexpected HTTP codes {(c1, c2, c3)}")
            if not dossier.get("filing_counts"):
                raise RuntimeError(f"/docket/{ctx.docket}/dossier returned empty filing_counts")
            if not pos.get("positions"):
                raise RuntimeError(f"/docket/{ctx.docket}/positions returned 0 rows")
            results = grag.get("results") or []
            if not results or not any(r.get("graph_context") for r in results):
                raise RuntimeError(f"/search/graphrag on {collection} returned unhydrated results")
            return {
                "dossier_ok": True,
                "position_rows": len(pos["positions"]),
                "graphrag_hits": len(results),
            }
        except Exception as exc:
            last_err = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"live :8005 smoke verification failed after 4 attempts: {last_err}")


def stage_load_and_verify(ctx: PipelineContext) -> StageResult:
    if not ctx.incremental and not ctx.skip_backup:
        _run_cmd(["bash", "load/backup_db.sh"], dry_run=ctx.dry_run)

    load_cmd = _py("load/load_enrichment.py", "--docket", ctx.docket)
    if not ctx.incremental:
        load_cmd.append("--replace-docket")
    _run_cmd(load_cmd, dry_run=ctx.dry_run)
    _run_cmd(
        _py("tools/extract_band_mentions.py", ctx.docket, "--load"),
        dry_run=ctx.dry_run,
    )
    if not ctx.incremental:
        # --replace-docket detaches/recreates :Issue nodes; restore curated
        # (:Issue)-[:MAPS_TO_TOPIC]->(:Topic) crosswalk edges immediately.
        _run_cmd(_py("load/load_topics.py"), dry_run=ctx.dry_run)
    # W20 compares live :Issue dockets against dockets.yaml. The newly loaded
    # spine is already in Neo4j, but the registry flag must only persist after
    # load + validation + live API verification all succeed; allow this docket
    # as pending for the onboarding validation pass.
    validate_cmd = _py("tools/validate_graph.py")
    if ctx.enroll:
        validate_cmd += ["--pending-v2-enriched", ctx.docket]
    _run_cmd(validate_cmd, dry_run=ctx.dry_run)
    if ctx.dry_run:
        return StageResult(metrics={"dry_run": True})
    api_metrics = _verify_live_api(ctx)
    if ctx.enroll:
        mark_docket_v2_enriched(ctx.docket)
    return StageResult(metrics=api_metrics)


STAGE_HANDLERS: dict[str, Callable[[PipelineContext], StageResult]] = {
    "preflight": stage_preflight,
    "v1_ingest": stage_v1_ingest,
    "entity_hygiene": stage_entity_hygiene,
    "fetch_and_salvage": stage_fetch_and_salvage,
    "chunk_and_index": stage_chunk_and_index,
    "issue_spine": stage_issue_spine,
    "pilot_extract": stage_pilot_extract,
    "full_extract": stage_full_extract,
    "load_and_verify": stage_load_and_verify,
}


def _print_status(state: PipelineState) -> None:
    print(f"=== Pipeline State: {state.docket} ({state.path}) ===")
    for s in STAGES:
        info = state.data.get("stages", {}).get(s, {"status": "pending"})
        st = info.get("status", "pending")
        extra = ""
        if st == "waiting_gate":
            extra = f" [gate={info.get('gate')}: {info.get('summary')}]"
        elif st == "failed":
            extra = f" [error={info.get('error')}]"
        elif info.get("metrics"):
            extra = f" {info['metrics']}"
        print(f"  {s:20s} : {st:13s}{extra}")
    print("Gates:")
    for g in GATES:
        ginfo = state.data.get("gates", {}).get(g, {"approved": False})
        print(f"  {g:20s} : {'APPROVED' if ginfo.get('approved') else 'unapproved'}")
    pend = state.pending_entity_candidates
    if pend.get("total"):
        print(f"Deferred ER candidates : {pend['total']} ({pend['filer_rows']} filer, {pend['lawfirm_rows']} law firm)")


def _print_gate_pause(docket: str, stage: str, gate: str, state: PipelineState) -> None:
    info = state.data.get("stages", {}).get(stage, {})
    print("\n" + "=" * 78)
    print(f"PAUSED AT HUMAN GATE: {gate} (stage: {stage}, docket: {docket})")
    print(f"Summary: {info.get('summary', '')}")
    print("Review artifacts:")
    for f in info.get("review_files") or []:
        print(f"  - {f}")
    print(f"\nTo approve and resume:\n  venv/bin/python tools/run_docket_pipeline.py {docket} --approve {gate}")
    print("=" * 78)


def run_pipeline(
    docket: str,
    *,
    state_path: Path | None = None,
    from_stage: str | None = None,
    until_stage: str | None = None,
    **ctx_kwargs: Any,
) -> int:
    state = PipelineState.load(docket, path=state_path)
    ctx = PipelineContext(docket=docket, state=state, **ctx_kwargs)

    if ctx.incremental and not state.is_gate_approved("issue_spine"):
        msg = f"{docket}: --incremental requires approved 'issue_spine' gate; onboard the docket first"
        print(f"ERROR: {msg}", file=sys.stderr)
        return 1

    start_idx = STAGES.index(from_stage) if from_stage else 0
    end_idx = STAGES.index(until_stage) if until_stage else len(STAGES) - 1
    selected = STAGES[start_idx:end_idx + 1]

    for stage in selected:
        if ctx.incremental and stage in INCREMENTAL_SKIP_STAGES:
            continue
        if (not ctx.incremental
                and state.stage_status(stage) == "completed"
                and ctx.force_stage != stage):
            continue

        print(f"\n>>> [{docket}] Stage: {stage}" + (" (incremental)" if ctx.incremental else ""), flush=True)
        if not ctx.dry_run:
            state.mark_running(stage)
        try:
            result = STAGE_HANDLERS[stage](ctx)
        except Exception as exc:
            if not ctx.dry_run:
                state.mark_failed(stage, str(exc))
            print(f"STAGE FAILED [{stage}]: {exc}", file=sys.stderr)
            return 1

        if result.paused_gate:
            _print_gate_pause(docket, stage, result.paused_gate, state)
            return EXIT_WAITING_GATE

        if not ctx.dry_run:
            state.mark_completed(stage, metrics=result.metrics)
        print(f"<<< [{docket}] {stage} completed: {result.metrics}", flush=True)

    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("docket", help="FCC docket number (e.g. 26-263)")
    ap.add_argument("--auto", action="store_true",
                    help="Single-command zero-pause onboarding (auto-approves issue_spine & skips pilot_extract)")
    ap.add_argument("--incremental", action="store_true",
                    help="Autonomous delta run for already-onboarded dockets (skips onboarding gates & DB stop)")
    ap.add_argument("--enroll", action="store_true",
                    help="Idempotently add docket to dockets.yaml for daily ETL sync")
    ap.add_argument("--approve", action="append", choices=GATES, default=[],
                    help="Record approval for a human gate before running (repeatable)")
    ap.add_argument("--note", default="", help="Optional approval note recorded in pipeline_state.json")
    ap.add_argument("--require-entity-gate", action="store_true",
                    help="Pause at Stage 2 when merge candidates exist (default: defer safely)")
    ap.add_argument("--from-stage", choices=STAGES, default=None)
    ap.add_argument("--until-stage", choices=STAGES, default=None)
    ap.add_argument("--force-stage", choices=STAGES, default=None,
                    help="Force re-execution of a previously completed stage")
    ap.add_argument("--anchor", action="append", default=None,
                    help="Explicit ROLE:PATH_OR_URL anchor override (repeatable)")
    ap.add_argument("--pilot-size", type=int, default=15)
    ap.add_argument("--skip-pilot", action="store_true")
    ap.add_argument("--workers", type=int, default=16,
                    help="Filing worker threads (default 16 running on local vLLM)")
    ap.add_argument("--max-inflight", type=int, default=16,
                    help="Global cap on concurrent LLM HTTP calls (default 16)")
    ap.add_argument("--window-threshold", type=int, default=20,
                    help="Window filings exceeding N chunks (default 20, D79/D80 anti-bail setting)")
    ap.add_argument("--window-concurrency", type=int, default=6)
    ap.add_argument("--max-tokens", type=int, default=65536,
                    help="Max completion tokens for position extraction (default 65536)")
    ap.add_argument("--reasoning-effort", default="high",
                    help="Reasoning effort for :8011 (low/high/max; default high)")
    ap.add_argument("--max-pos-error-rate", type=float, default=0.15)
    ap.add_argument("--allow-high-errors", action="store_true")
    ap.add_argument("--sync-fr", action="store_true")
    ap.add_argument("--skip-backup", action="store_true")
    ap.add_argument("--state-path", type=Path, default=None)
    ap.add_argument("--status", action="store_true", help="Print current pipeline_state.json and exit 0")
    ap.add_argument("--dry-run", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    state = PipelineState.load(args.docket, path=args.state_path)
    if args.auto and not state.is_gate_approved("issue_spine"):
        state.approve_gate(
            "issue_spine",
            approved_by="auto",
            note=args.note or "--auto unattended run",
        )
    for gate in args.approve:
        state.approve_gate(gate, approved_by="owner", note=args.note)
    if args.status:
        _print_status(state)
        return 0
    return run_pipeline(
        args.docket,
        state_path=args.state_path,
        from_stage=args.from_stage,
        until_stage=args.until_stage,
        incremental=args.incremental,
        enroll=args.enroll,
        require_entity_gate=args.require_entity_gate,
        skip_pilot=bool(args.skip_pilot or args.auto),
        pilot_size=args.pilot_size,
        workers=args.workers,
        max_inflight=args.max_inflight,
        window_threshold=args.window_threshold,
        window_concurrency=args.window_concurrency,
        max_tokens=args.max_tokens,
        reasoning_effort=args.reasoning_effort,
        max_pos_error_rate=args.max_pos_error_rate,
        allow_high_errors=args.allow_high_errors,
        sync_fr=args.sync_fr,
        skip_backup=args.skip_backup,
        anchors=args.anchor,
        force_stage=args.force_stage,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    raise SystemExit(main())
