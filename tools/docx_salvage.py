#!/usr/bin/env python3
"""V2 Phase 1c: pandoc-salvage mislabeled .docx attachments quarantined by magic check.

Filers occasionally upload Word .docx files under a .pdf filename.
fetch_filing_texts.py quarantines them with 'not a PDF (magic check)'.
This tool runs `pandoc -f docx <file> -t plain` across all matching quarantined
attachments for each filing, verifies >= MIN_CHARS, writes `<file>.txt`, and
flips the manifest row(s) + .state.json to ok/done with `salvage: docx-pandoc`.

Usage: docx_salvage.py <docket> [--limit N] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.manifest import dedup_manifest_rows

TEXT_ROOT = config.RAW_ROOT / "ecfs-filing-text"
MIN_CHARS = 200


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def extract_docx_text(path: Path) -> str:
    pandoc = shutil.which("pandoc") or str(Path.home() / ".local" / "bin" / "pandoc")
    res = subprocess.run(
        [pandoc, "-f", "docx", str(path), "-t", "plain"],
        capture_output=True, text=True, timeout=120,
    )
    if res.returncode != 0:
        raise RuntimeError(f"pandoc rc={res.returncode}: {res.stderr[:160]}")
    return res.stdout


def find_magic_files(sid_dir: Path, latest_rows: list[dict], sid: str) -> list[tuple[str, Path]]:
    files = sorted(sid_dir.glob("*.pdf"))
    if not files:
        return []
    q_ns = [
        str(r.get("n"))
        for r in latest_rows
        if str(r.get("sid")) == sid
        and r.get("status") == "quarantined"
        and "magic check" in (r.get("quarantine_reason") or "")
    ]
    matched: list[tuple[str, Path]] = []
    for n_str in q_ns:
        for p in files:
            if p.name.startswith(f"{n_str}_"):
                matched.append((n_str, p))
                break
    if matched:
        return matched
    first = files[0]
    prefix = first.name.split("_", 1)[0] if "_" in first.name else "1"
    return [(prefix, first)]


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("docket")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    out_dir = TEXT_ROOT / args.docket
    state_path = out_dir / ".state.json"
    manifest_path = out_dir / "manifest.jsonl"
    if not state_path.exists():
        print(f"no state at {state_path}")
        return 1
    state = json.loads(state_path.read_text())
    rows = [json.loads(l) for l in manifest_path.open() if l.strip()] if manifest_path.exists() else []
    latest_rows = dedup_manifest_rows(rows)
    row_has_magic = {
        str(r.get("sid"))
        for r in latest_rows
        if r.get("status") == "quarantined" and "magic check" in (r.get("quarantine_reason") or "")
    }
    targets = [
        sid for sid, v in state.items()
        if v.get("status") == "quarantined"
        and ("magic check" in (v.get("reason") or "") or sid in row_has_magic)
    ]
    if args.limit:
        targets = targets[:args.limit]
    print(f"{args.docket}: {len(targets)} magic-check quarantine(s) to pandoc-salvage"
          + (" [DRY-RUN]" if args.dry_run else ""))
    if args.dry_run:
        return 0

    recovered = still_bad = 0
    for idx, sid in enumerate(targets, 1):
        items = find_magic_files(out_dir / sid, dedup_manifest_rows(rows), sid)
        if not items:
            still_bad += 1
            continue
        sid_recovered = False
        tot_chars = 0
        for n_str, src in items:
            try:
                text = extract_docx_text(src)
            except Exception as exc:
                print(f"  [{idx}/{len(targets)}] {sid} att{n_str}: pandoc failed: {exc}")
                continue
            chars = len(text.strip())
            if chars < MIN_CHARS:
                print(f"  [{idx}/{len(targets)}] {sid} att{n_str}: pandoc low-signal ({chars} chars)")
                continue
            src.with_suffix(".txt").write_text(text)
            ts = now()
            for row in rows:
                if (str(row.get("sid")) == sid
                        and str(row.get("n")) == n_str
                        and row.get("status") == "quarantined"):
                    row.update(status="ok", text_chars=chars, pages=1,
                               quarantine_reason=None, salvage="docx-pandoc", ts=ts)
            sid_recovered = True
            tot_chars += chars
            print(f"  [{idx}/{len(targets)}] {sid} att{n_str}: pandoc ok — {chars} chars ({src.name[:44]})")
        rem = [
            r for r in dedup_manifest_rows(rows)
            if str(r.get("sid")) == sid and r.get("status") == "quarantined"
        ]
        if sid_recovered and not rem:
            state[sid] = {"status": "done", "reason": None, "salvage": "docx-pandoc",
                          "pages": 1, "text_chars": tot_chars, "ts": now()}
            recovered += 1
        else:
            if rem:
                state[sid]["reason"] = "; ".join(
                    str(r.get("quarantine_reason") or "") for r in rem
                )[:300]
            if sid_recovered:
                recovered += 1
            still_bad += 1

    state_path.write_text(json.dumps(state, indent=1))
    manifest_path.write_text("".join(json.dumps(r) + "\n" for r in dedup_manifest_rows(rows)))
    print(f"{args.docket}: DOCX salvage DONE — {recovered} recovered, {still_bad} still quarantined")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
