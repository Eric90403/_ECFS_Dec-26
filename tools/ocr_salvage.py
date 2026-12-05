#!/usr/bin/env python3
"""V2 Phase 1b: OCR-salvage the low-signal (scanned-image) quarantine.

fetch_filing_texts.py quarantines any attachment whose pdftotext output is
below MIN_TEXT_CHARS — in practice, scanned-image PDFs with no text layer
(D29 degraded-text risk). This tool recovers them: rasterize each page with
pdftoppm, OCR with tesseract (LSTM), rejoin with form-feed separators so the
output is homogeneous with the pdftotext corpus, then flip the manifest row
and state to done with a `salvage: ocr` marker. Originals (the scanned PDF)
are kept; only the garbage low-signal .txt is overwritten.

Reads/writes the same per-docket tree as fetch_filing_texts.py:
  raw/ecfs-filing-text/<docket>/{.state.json, manifest.jsonl, <sid>/*.pdf}

Only sids whose quarantine reason is 'low-signal' are touched — the
'magic check' (mislabeled docx) quarantine is handled by the pandoc salvage,
not here. Re-runnable: already-done sids are skipped.

Usage: ocr_salvage.py <docket> [--dpi 300] [--psm 3] [--limit N] [--dry-run]
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config

TEXT_ROOT = config.RAW_ROOT / "ecfs-filing-text"
MIN_OCR_CHARS = 200  # below this, OCR also failed to recover -> stay quarantined


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ocr_pdf(pdf: Path, dpi: int, psm: str) -> tuple[str, int]:
    """Rasterize + OCR a scanned PDF. Returns (text, pages)."""
    with tempfile.TemporaryDirectory() as td:
        prefix = Path(td) / "page"
        r = subprocess.run(
            ["pdftoppm", "-r", str(dpi), "-png", str(pdf), str(prefix)],
            capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise RuntimeError(f"pdftoppm rc={r.returncode}: {r.stderr[:120]}")
        pages = sorted(Path(td).glob("page-*.png"))
        if not pages:
            raise RuntimeError("pdftoppm produced no pages")
        chunks = []
        for pg in pages:
            t = subprocess.run(
                ["tesseract", str(pg), "stdout", "-l", "eng", "--psm", psm,
                 "--oem", "1"],
                capture_output=True, text=True, timeout=300)
            chunks.append(t.stdout.strip())
        # form-feed join == pdftotext convention, keeps corpus homogeneous
        return "\f".join(chunks), len(pages)


def main() -> int:
    argv = sys.argv[1:]
    flags: dict[str, Any] = {}
    args: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
                flags[k] = v
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                flags[k] = argv[i + 1]
                i += 1
            else:
                flags[k] = True
        else:
            args.append(a)
        i += 1
    if not args:
        print(__doc__)
        return 1
    docket = args[0]
    dpi = int(flags.get("dpi", 300))
    psm = str(flags.get("psm", 3))
    limit = int(flags.get("limit", 0) or 0)
    dry = "dry-run" in flags

    out_dir = TEXT_ROOT / docket
    state_path = out_dir / ".state.json"
    manifest_path = out_dir / "manifest.jsonl"
    if not state_path.exists():
        print(f"no state at {state_path}")
        return 1
    state = json.loads(state_path.read_text())
    rows = [json.loads(l) for l in manifest_path.open()] if manifest_path.exists() else []

    # low-signal quarantines only (magic-check/docx quarantine is pandoc's job)
    targets = [sid for sid, v in state.items()
               if v["status"] == "quarantined" and "low-signal" in (v.get("reason") or "")]
    if limit:
        targets = targets[:limit]
    print(f"{docket}: {len(targets)} low-signal quarantine(s) to OCR"
          + (" [DRY-RUN]" if dry else ""))
    if dry:
        for sid in targets:
            pdfs = list((out_dir / sid).glob("*.pdf"))
            print(f"  would OCR {sid}: {[p.name for p in pdfs]}")
        return 0

    recovered = still_bad = 0
    for n, sid in enumerate(targets, 1):
        pdfs = list((out_dir / sid).glob("*.pdf"))
        if not pdfs:
            print(f"  [{n}/{len(targets)}] {sid}: no PDF on disk, skip")
            continue
        pdf = pdfs[0]
        try:
            text, pages = ocr_pdf(pdf, dpi, psm)
        except Exception as e:
            print(f"  [{n}/{len(targets)}] {sid}: OCR FAILED {type(e).__name__}: {str(e)[:90]}")
            still_bad += 1
            continue
        chars = len(text.strip())
        if chars < MIN_OCR_CHARS:
            print(f"  [{n}/{len(targets)}] {sid}: OCR low-signal again ({chars} chars) — stays quarantined")
            still_bad += 1
            continue
        # overwrite the garbage low-signal .txt; keep the scanned PDF
        txt = pdf.with_suffix(".txt")
        txt.write_text(text)
        ts = now()
        for row in rows:
            if row["sid"] == sid and row["status"] == "quarantined":
                row.update(status="ok", text_chars=chars, pages=pages,
                           quarantine_reason=None, salvage="ocr", ts=ts)
        state[sid] = {"status": "done", "reason": None, "salvage": "ocr",
                      "pages": pages, "text_chars": chars, "ts": ts}
        recovered += 1
        print(f"  [{n}/{len(targets)}] {sid}: OCR ok — {pages}pp, {chars} chars "
              f"({pdf.name[:44]})")

    if not dry:
        state_path.write_text(json.dumps(state, indent=1))
        manifest_path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"{docket}: OCR salvage DONE — {recovered} recovered, {still_bad} still quarantined")
    return 0


if __name__ == "__main__":
    sys.exit(main())
