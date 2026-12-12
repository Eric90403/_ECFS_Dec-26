"""Tier 2 loader: raw filing JSONL -> MERGE Filing nodes + filer edges.

Idempotent: MERGE on submission_id. Express filings load WITHOUT text_hash
(detail endpoint carries text_data; fetch_express_text.py fills it in
progressively, loader ingests the text JSONL when present).

Filers: exact norm_key auto-merge only (plan ER layer 1); raw name kept on
the FILED_BY edge. Lawfirms get Filer {kind:'law_firm'} + REPRESENTED_BY.
Multi-docket filings -> one FILED_IN edge per proceeding.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver
from lib.normalize import is_junk_lawfirm, normalize_name
from lib.er import load_aliases, alias_target
from lib.text_hash import text_hash
from fetch.fetch_filings_docket import to_utc

def docket_files() -> list[Path]:
    root = config.RAW_ROOT / "ecfs-filings"
    files = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.jsonl")):
            state = d / (f.stem + ".state.json")
            if state.exists():
                files.append(f)
    return files

def main(docket_filter: str | None = None):
    aliases = load_aliases()
    files = docket_files()
    if docket_filter:
        files = [f for f in files if f.parent.name == docket_filter]
    print(f"{len(files)} raw filing files")
    n = 0
    batch = []
    with driver().session() as s:
        def flush(rows):
            s.execute_write(lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (f:Filing {submission_id: row.submission_id})
                SET f.kind = row.kind,
                    f.type = row.type,
                    f.date_received = row.date_received,
                    f.date_submission = row.date_submission,
                    f.date_disseminated = row.date_disseminated,
                    f.is_staff_upload = row.is_staff_upload,
                    f.id_edocs = row.id_edocs,
                    f.doc_number = row.doc_number,
                    f.norm_version = row.norm_version,
                    f.bureaus = row.bureaus
                WITH f, row
                UNWIND row.dockets AS dk
                MERGE (p:Proceeding {bureau_id: dk})
                MERGE (f)-[r:FILED_IN]->(p)
                WITH f, row
                WHERE row.lawfirm_norm IS NOT NULL OR row.filer_norm IS NOT NULL
                FOREACH (_ IN CASE WHEN row.filer_norm IS NOT NULL AND row.is_staff_upload = 0 THEN [1] ELSE [] END |
                  MERGE (fl:Filer {norm_key: row.filer_norm})
                    ON CREATE SET fl.canonical_name = row.filer_name,
                                  fl.norm_version = row.norm_version
                    ON MATCH SET fl.norm_version = COALESCE(fl.norm_version, row.norm_version)
                  MERGE (f)-[fr:FILED_BY]->(fl)
                    ON CREATE SET fr.filer_name_raw = row.filer_raw
                )
                FOREACH (_ IN CASE WHEN row.lawfirm_norm IS NOT NULL THEN [1] ELSE [] END |
                  MERGE (lf:Filer {norm_key: row.lawfirm_norm})
                    ON CREATE SET lf.canonical_name = row.lawfirm, lf.kind = 'law_firm',
                                  lf.norm_version = row.norm_version
                    ON MATCH SET lf.norm_version = COALESCE(lf.norm_version, row.norm_version),
                                 lf.kind = CASE WHEN lf.kind IS NULL THEN 'law_firm' ELSE lf.kind END
                  MERGE (f)-[lr:REPRESENTED_BY]->(lf)
                    ON CREATE SET lr.filer_name_raw = row.lawfirm
                )
                """, rows=rows))
        def flush_filings(rows):
            s.execute_write(lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (f:Filing {submission_id: row.submission_id})
                SET f.text_hash = coalesce(row.text_hash, f.text_hash),
                    f.description = coalesce(row.description, f.description)
                """, rows=rows))
        for path in files:
            print(f"loading {path}")
            for line in path.open():
                r = json.loads(line)
                sid = str(r.get("id_submission") or "")
                if not sid:
                    continue
                express = r.get("express_comment") == 1
                dockets = sorted({p.get("name") for p in (r.get("proceedings") or [])
                                  if p.get("name")})
                lawfirms = r.get("lawfirms") or []
                filers = r.get("filers") or []
                filer_raw = filers[0].get("name") if filers else None
                filer_norm = (normalize_name(filer_raw) or None) if filer_raw else None
                lawfirm_raw = lawfirms[0].get("name") if lawfirms else None
                if lawfirm_raw and is_junk_lawfirm(lawfirm_raw):
                    lawfirm_raw = None
                lawfirm_norm = (normalize_name(lawfirm_raw) or None) if lawfirm_raw else None
                batch.append({
                    "submission_id": sid,
                    "kind": "express" if express else "standard",
                    "type": (r.get("submissiontype") or {}).get("short"),
                    "date_received": to_utc(r.get("date_received")) or None,
                    "date_submission": to_utc(r.get("date_submission")) or None,
                    "date_disseminated": to_utc(r.get("date_disseminated")) or None,
                    "is_staff_upload": 1 if r.get("is_staff_upload") == 1 else 0,
                    "id_edocs": r.get("id_edocs"),
                    "doc_number": r.get("delegated_authority_number") or None,
                    "dockets": dockets,
                    "bureaus": sorted({b.get("code") for b in (r.get("bureaus") or [])
                                       if b.get("code")}),
                    "lawfirm": lawfirm_raw if lawfirm_norm else None,
                    "lawfirm_norm": alias_target(lawfirm_norm, aliases) if lawfirm_norm else None,
                    "filer_name": aliases.get(filer_norm, filer_raw) if filer_norm else None,
                    "filer_norm": alias_target(filer_norm, aliases) if filer_norm else None,
                    "filer_raw": filer_raw if filer_norm else None,
                    "norm_version": config.NORM_VERSION,
                })
                if len(batch) >= 500:
                    flush(batch); n += len(batch); batch = []
        if batch:
            flush(batch); n += len(batch)
    print(f"merged {n} filings")

    # express text detail file, if any exists yet
    text_root = config.RAW_ROOT / "ecfs-filing-text"
    if text_root.exists():
        rows = []
        with driver().session() as s:
            def flush_text(rows):
                s.execute_write(lambda tx: tx.run(
                    """
                    UNWIND $rows AS row
                    MERGE (f:Filing {submission_id: row.submission_id})
                    SET f.text_hash = coalesce(row.text_hash, f.text_hash),
                        f.description = coalesce(row.description, f.description)
                    """, rows=rows))
            for f in sorted(text_root.glob("*.jsonl")):
                for line in f.open():
                    d = json.loads(line)
                    body = d.get("text_data")
                    if body is None:
                        continue
                    rows.append({
                        "submission_id": d["id_submission"],
                        "text_hash": text_hash(body),
                        "description": (body or "")[:300] or None,
                    })
                    if len(rows) >= 500:
                        flush_text(rows); rows = []
            if rows:
                flush_text(rows)
        print("express text hashes applied")

    for q, label in [
        ("MATCH (f:Filing) RETURN count(f) AS c", "Filing"),
        ("MATCH (x:Filer) RETURN count(x) AS c", "Filer"),
        ("MATCH (:Filing)-[:FILED_IN]->(:Proceeding) RETURN count(*) AS c", "FILED_IN"),
        ("MATCH (:Filing)-[:REPRESENTED_BY]->(:Filer) RETURN count(*) AS c", "REPRESENTED_BY"),
    ]:
        with driver().session() as s:
            print(label, s.run(q).single()["c"])

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
