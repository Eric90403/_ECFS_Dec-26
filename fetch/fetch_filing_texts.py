#!/usr/bin/env python3
"""V2 Phase 1: fetch filer-uploaded attachments for one docket's STANDARD
filings (D52: standard-only is the default for everything), extract text,
and build the Phase 2/3 worklist manifest.

Source of truth: raw/ecfs-filings/<docket>/*.jsonl (the walked records).
Attachment metadata: ecfsapi /documents?id_submission={sid} (file_name,
location -> attachment number n). Binaries: the D50 plural route
https://www.fcc.gov/ecfs/documents/{sid}/{n} via lib/fetch (full pinned
headers + D25 pacing + Akamai cooldowns; bare curl trips the header gate).
Text: pdftotext -layout per PDF.

Storage: raw/ecfs-filing-text/<docket>/<sid>/<n>_<safe_name>.pdf + .txt
Resumability: .state.json per sid (done|quarantined) — re-runs skip.
Manifest: manifest.jsonl, one row per attachment: sid, n, file_name,
bytes, text_chars, pages, filer_raw, type, date_received, status,
quarantine_reason, ts — the Phase 2 chunker and Phase 3 extractor consume it.

Doctrine: one filing's failure never kills the pass (quarantine + continue,
D25/D26); low-signal text (degraded/RIPS-era PDFs) quarantines loudly
instead of embedding garbage (D29 pattern); exit 2 = partial (WARN), mirroring
fetch_filings_docket.py so etl_daily.sh semantics carry over.

Usage: fetch_filing_texts.py <docket> [--limit N] [--dry-run]
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from typing import Any
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.fetch import fetch_json, save, FetchError
from lib.manifest import load_ok_manifest_rows
from lib.normalize import is_commission_document
from lib.rf_health_filter import (load_filter, match_record,
                                   record_filer_names, write_excluded_audit)

TEXT_ROOT = config.RAW_ROOT / "ecfs-filing-text"
MAX_BYTES = 50 * 1024 * 1024        # oversize guard -> quarantine
MIN_TEXT_CHARS = 200                # low-signal guard -> quarantine 'degraded'


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_name(name: str) -> str:
    stem = re.sub(r"\.(pdf|PDF)$", "", (name or "").strip())  # avoid .pdf.pdf
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", stem or "attachment")
    return s[:80] or "attachment"


def att_number(doc: dict) -> str | None:
    m = re.search(r"/document/\d+/(\d+)", doc.get("location") or "")
    return m.group(1) if m else None


def standard_sids(docket: str, *, collection=None,
                  excluded_out: list[dict] | None = None) -> list[dict]:
    """Standard filings only (D52): walk raw records, skip express and
    confirmed RF-health-nut exclusions before any attachment conversion."""
    collection = collection or load_filter()
    seen: dict[str, dict] = {}
    excluded_seen: set[str] = set()
    root = config.RAW_ROOT / "ecfs-filings" / docket
    for f in sorted(root.glob("*.jsonl")):
        for line in f.open():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = str(r.get("id_submission") or "")
            if not sid or sid in seen or sid in excluded_seen:
                continue
            if r.get("express_comment") == 1:
                continue
            if is_commission_document(r):
                continue
            cluster = match_record(r, collection)
            if cluster is not None:
                excluded_seen.add(sid)
                if excluded_out is not None:
                    names = record_filer_names(r)
                    matched_name = next(
                        (n for n in names if cluster.matches_name(n)), names[0] if names else None)
                    docs = r.get("documents") or []
                    excluded_out.append({
                        "sid": sid,
                        "docket": docket,
                        "cluster_id": cluster.id,
                        "canonical_name": cluster.canonical_name,
                        "matched_name": matched_name,
                        "filer_names": names,
                        "type": (r.get("submissiontype") or {}).get("short"),
                        "date_received": r.get("date_received"),
                        "pages": r.get("total_page_count"),
                        "filenames": [
                            d.get("filename") or d.get("description")
                            for d in docs if isinstance(d, dict)
                        ][:20],
                        "reason": "rf_health_nut_preconversion",
                        "ts": now(),
                    })
                continue
            seen[sid] = {
                "sid": sid,
                "filer_raw": ((r.get("filers") or [{}])[0].get("name")
                              if r.get("filers") else None),
                "type": (r.get("submissiontype") or {}).get("short"),
                "date_received": r.get("date_received"),
            }
    return list(seen.values())


def pdftotext(pdf: Path, txt: Path) -> tuple[int, str | None]:
    """Returns (page_estimate, error). page_estimate = form-feed count + 1."""
    try:
        r = subprocess.run(["pdftotext", "-layout", str(pdf), str(txt)],
                           capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return 0, "pdftotext timeout"
    if r.returncode != 0:
        return 0, f"pdftotext rc={r.returncode}: {r.stderr[:120]}"
    data = txt.read_bytes()
    pages = data.count(b"\f") + 1
    return pages, None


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
    limit = int(flags.get("limit", 0) or 0)
    dry = "dry-run" in flags

    excluded_rows: list[dict] = []
    filings = standard_sids(docket, excluded_out=excluded_rows)
    if limit:
        filings = filings[:limit]
    out_dir = TEXT_ROOT / docket
    state_path = out_dir / ".state.json"
    manifest_path = out_dir / "manifest.jsonl"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}

    todo = [f for f in filings if state.get(f["sid"], {}).get("status") != "done"]
    print(f"{docket}: {len(filings)} standard filings in raw, "
          f"{len(excluded_rows)} excluded (RF-health), "
          f"{len(state)} already done, {len(todo)} to fetch"
          + (" [DRY-RUN]" if dry else ""))
    if dry:
        for f in todo[:10]:
            print(f"  would fetch {f['sid']} [{f['type']}] {f['filer_raw']!r}")
        return 0
    out_dir.mkdir(parents=True, exist_ok=True)
    if excluded_rows:
        write_excluded_audit(out_dir / "manifest_excluded.jsonl", excluded_rows)
    existing_ok = {
        (str(r.get("sid")), str(r.get("n")))
        for r in load_ok_manifest_rows(manifest_path)
    }

    done = quarantined = atts_ok = 0
    for i, f in enumerate(todo, 1):
        sid = f["sid"]
        try:
            meta = fetch_json(
                f"{config.ECFS_KEYLESS_BASE}/documents?id_submission={sid}")
        except Exception as e:
            state[sid] = {"status": "quarantined",
                          "reason": f"metadata: {type(e).__name__}: {e}"[:200],
                          "ts": now()}
            state_path.write_text(json.dumps(state, indent=1))
            quarantined += 1
            print(f"  [{i}/{len(todo)}] {sid} META-QUARANTINE: {str(e)[:80]}")
            continue
        sid_dir = out_dir / sid
        rows = []
        sid_status = "done"
        sid_reasons: list[str] = []
        for doc in meta or []:
            n = att_number(doc)
            if not n:
                continue
            fname = doc.get("file_name") or f"attachment_{n}"
            pdf = sid_dir / f"{n}_{safe_name(fname)}.pdf"
            txt = pdf.with_suffix(".txt")
            if ((sid, str(n)) in existing_ok
                    and txt.exists()
                    and txt.stat().st_size >= MIN_TEXT_CHARS):
                continue
            url = f"https://www.fcc.gov/ecfs/documents/{sid}/{n}"
            try:
                if pdf.exists() and pdf.stat().st_size > 0:
                    pass  # resumable: keep prior download
                else:
                    save(url, pdf)
                size = pdf.stat().st_size
                if size > MAX_BYTES:
                    pdf.unlink(missing_ok=True)
                    raise FetchError(f"oversize {size}B")
                if pdf.read_bytes()[:5] != b"%PDF-":
                    raise FetchError("not a PDF (magic check)")
                pages, err = pdftotext(pdf, txt)
                chars = txt.stat().st_size if txt.exists() else 0
                if err or chars < MIN_TEXT_CHARS:
                    raise FetchError(err or f"low-signal text ({chars} chars)")
                rows.append({"sid": sid, "n": n, "file_name": fname,
                             "bytes": size, "text_chars": chars, "pages": pages,
                             "filer_raw": f["filer_raw"], "type": f["type"],
                             "date_received": f["date_received"],
                             "status": "ok", "quarantine_reason": None,
                             "ts": now()})
                existing_ok.add((sid, str(n)))
                atts_ok += 1
            except Exception as e:
                sid_status = "quarantined"
                att_reason = f"att {n}: {type(e).__name__}: {e}"[:200]
                sid_reasons.append(att_reason)
                rows.append({"sid": sid, "n": n, "file_name": fname,
                             "bytes": None, "text_chars": None, "pages": None,
                             "filer_raw": f["filer_raw"], "type": f["type"],
                             "date_received": f["date_received"],
                             "status": "quarantined",
                             "quarantine_reason": att_reason, "ts": now()})
                print(f"  [{i}/{len(todo)}] {sid} att{n} QUARANTINE: {att_reason[:100]}")
                continue  # process remaining attachments instead of truncating 2..N (D80)
        sid_reason = "; ".join(sid_reasons)[:300] if sid_reasons else None
        state[sid] = {"status": sid_status, "reason": sid_reason, "ts": now()}
        state_path.write_text(json.dumps(state, indent=1))
        with manifest_path.open("a") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")
        if sid_status == "done":
            done += 1
            if i % 25 == 0 or i == len(todo):
                print(f"  [{i}/{len(todo)}] progress: {done} done, "
                      f"{quarantined} quarantined, {atts_ok} attachments")
        else:
            quarantined += 1

    print(f"{docket}: DONE — {done} filings ok, {quarantined} quarantined, "
          f"{atts_ok} attachments extracted -> {out_dir}")
    return 2 if quarantined else 0


if __name__ == "__main__":
    sys.exit(main())
