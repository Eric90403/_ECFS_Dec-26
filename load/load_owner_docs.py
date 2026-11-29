#!/usr/bin/env python3
"""Owner-supplied document intake (D49) — e.g. the Dec 17 2026 draft R&O.

Documents Eric supplies by hand (drafts released on the FCC open-meeting
page are NOT on ECFS and hit the FR spine only after adoption). Provenance
class: doc_source='owner', plus a status tag (DRAFT) so downstream queries
can treat them as un-adopted until the FR/R&O supersedes them.

Usage:
  venv/bin/python load/load_owner_docs.py /path/to/file.pdf \\
      --docket 22-459 --title "Quadrennial Regulatory Review draft R&O" \\
      --doc-number FCC-26-XX --date 2026-12-17 --status DRAFT

  ...or via the drop manifest: raw/owner-docs/<event>/manifest.csv
  (file, docket, doc_number, title, date, status)

Keeps the file byte-identical in the raw cache; extracts text (pdftotext)
when available; creates Document + IN_PROCEEDING edges. Idempotent by
document_key ('owner:' + doc-number or filename stem).
"""
from __future__ import annotations

import argparse
import csv
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver, run

CACHE = config.RAW_ROOT / "owner-docs"

def load_one(src: Path, event: str, docket: str, doc_number: str,
             title: str, date: str, status: str, doc_type: str) -> str:
    key = f"owner:{doc_number or src.stem}"
    dest_dir = CACHE / event
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if not dest.exists():
        shutil.copy2(src, dest)
    text = None
    if dest.suffix.lower() == ".pdf":
        try:
            out = subprocess.run(["pdftotext", str(dest), "-"],
                                  capture_output=True, timeout=300)
            if out.returncode == 0 and out.stdout.strip():
                text = out.stdout.decode("utf-8", errors="replace")
        except FileNotFoundError:
            pass
    if text:
        tpath = dest.with_suffix(".txt")
        if not tpath.exists():
            tpath.write_text(text)
    manifest = dest_dir / "manifest.csv"
    new_row = {"file": src.name, "docket": docket, "doc_number": doc_number,
               "title": title, "date": date, "status": status,
               "document_key": key}
    rows = []
    if manifest.exists():
        rows = [r for r in csv.DictReader(manifest.open(newline=""))
                if r.get("document_key") != key]
    rows.append(new_row)
    with manifest.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(new_row.keys()))
        w.writeheader()
        w.writerows(rows)
    with driver().session() as s:
        s.execute_write(lambda tx: tx.run(
            """
            MERGE (d:Document {document_key: $key})
              SET d.doc_source = 'owner', d.title = $title,
                  d.date = $date, d.doc_type = $doc_type,
                  d.status = $status, d.doc_number = $doc_number,
                  d.provenance = 'owner-supplied',
                  d.file = $file
            WITH d
            UNWIND $dockets AS dk
            MERGE (p:Proceeding {bureau_id: dk})
            MERGE (d)-[:IN_PROCEEDING {source: 'owner'}]->(p)
            """, key=key, title=title, date=date, doc_type=doc_type,
            status=status, doc_number=doc_number,
            file=str(dest), dockets=[d.strip() for d in docket.split(",") if d.strip()]))
    print(f"loaded {key} status={status} -> {docket} ({dest})")
    return key

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file", nargs="?", help="path to the supplied document file")
    ap.add_argument("--event", default="2026-12-17-openmeeting")
    ap.add_argument("--docket", default="22-459")
    ap.add_argument("--doc-number", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--date", default="")
    ap.add_argument("--status", default="DRAFT")
    ap.add_argument("--doc-type", default="DRAFT R&O")
    a = ap.parse_args()
    if a.file:
        load_one(Path(a.file).expanduser().resolve(), a.event, a.docket,
                 a.doc_number, a.title, a.date, a.status, a.doc_type)
        return 0
    # no args: process any manifest rows not yet loaded
    for mf in sorted(CACHE.glob("*/manifest.csv")):
        event = mf.parent.name
        keys = {r["document_key"] for r in csv.DictReader(mf.open(newline=""))}
        for r in csv.DictReader(mf.open(newline="")):
            f = mf.parent / r["file"]
            if r["document_key"] in keys and f.exists():
                load_one(f, event, r["docket"], r.get("doc_number", ""),
                         r.get("title", ""), r.get("date", ""),
                         r.get("status", "DRAFT"), r.get("doc_type", "DRAFT R&O"))
    return 0

if __name__ == "__main__":
    sys.exit(main())
