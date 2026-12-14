"""Bureau layer (DATA_MODEL W1/W2 fix, D32).

Sources (raw cache only, deterministic):
- proceedings[].bureau_code/bureau_name on filing records -> Bureau nodes +
  (Proceeding)-[:ADMINISTERED_BY {source}]->(Bureau)
- bureaus[].code/name/edocs_bureau_code on staff-upload records ->
  Filing.bureaus property + Bureau.edocs_bureau_code

W2 correction in the same pass (re-derivable from raw any time):
- DELETE FILED_BY edges FROM staff uploads (is_staff_upload=1) — a Bureau is
  not a party filer; party-less staff filings keep their bureau links as the
  Filing.bureaus property.
- PRUNE Filer nodes left with no FILED_BY and no REPRESENTED_BY incoming.

Idempotent: re-running deletes nothing real (MERGE + property re-SET).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver, run
from lib.normalize import is_commission_document

def scan_raw(docket_filter: str | None = None):
    """(code, name, edocs_code) tuples for bureaus + per-docket bureau map +
    per-staff-filing bureau codes, from raw filings caches."""
    bureaus: dict[str, dict] = {}
    docket_bureau: dict[str, str] = {}
    filing_bureaus: dict[str, list] = {}
    root = config.RAW_ROOT / "ecfs-filings"
    dirs = ([root / docket_filter] if docket_filter and (root / docket_filter).is_dir()
            else ([] if docket_filter else [d for d in sorted(root.iterdir()) if d.is_dir()]))
    for d in dirs:
        for f in sorted(d.glob("*.jsonl")):
            for line in f.open():
                r = json.loads(line)
                sid = str(r.get("id_submission") or "")
                for p in r.get("proceedings") or []:
                    code, name = p.get("bureau_code"), p.get("bureau_name")
                    if code:
                        bureaus.setdefault(code, {})
                        if name:
                            bureaus[code]["name"] = name
                        dk = p.get("name")
                        if dk:
                            docket_bureau[dk] = code
                if is_commission_document(r):
                    codes = sorted({b.get("code") for b in (r.get("bureaus") or [])
                                     if b.get("code")})
                    for b in r.get("bureaus") or []:
                        code = b.get("code")
                        if code:
                            bureaus.setdefault(code, {})
                            if b.get("name"):
                                bureaus[code]["name"] = b.get("name")
                            if b.get("edocs_bureau_code"):
                                bureaus[code]["edocs_bureau_code"] = b.get("edocs_bureau_code")
                    if sid and codes:
                        filing_bureaus[sid] = codes
    return bureaus, docket_bureau, filing_bureaus

def main(docket_filter: str | None = None):
    bureaus, docket_bureau, filing_bureaus = scan_raw(docket_filter=docket_filter)
    print(f"bureaus: {len(bureaus)}, dockets with bureau: {len(docket_bureau)}, "
          f"staff filings with bureaus: {len(filing_bureaus)}")
    with driver().session() as s:
        s.execute_write(lambda tx: tx.run(
            """
            UNWIND $rows AS row
            MERGE (b:Bureau {code: row.code})
              SET b.name = coalesce(row.name, b.name),
                  b.edocs_bureau_code = coalesce(row.edocs, b.edocs_bureau_code)
            """,
            rows=[{"code": c, "name": v.get("name"),
                    "edocs": v.get("edocs_bureau_code")}
                   for c, v in sorted(bureaus.items())]))
        s.execute_write(lambda tx: tx.run(
            """
            UNWIND $rows AS row
            MATCH (p:Proceeding {bureau_id: row.docket})
            MATCH (b:Bureau {code: row.code})
            MERGE (p)-[e:ADMINISTERED_BY]->(b)
              SET e.source = 'ecfs'
            """,
            rows=[{"docket": dk, "code": c} for dk, c in sorted(docket_bureau.items())]))
        s.execute_write(lambda tx: tx.run(
            """
            UNWIND $rows AS row
            MATCH (f:Filing {submission_id: row.sid})
            SET f.bureaus = row.codes
            """,
            rows=[{"sid": sid, "codes": codes}
                  for sid, codes in sorted(filing_bureaus.items())]))
        # W2: staff uploads are not party filings
        n1 = s.execute_write(lambda tx: tx.run(
            "MATCH (:Filing {is_staff_upload:1})-[r:FILED_BY]->() DELETE r "
            "RETURN count(r) AS c").single()["c"])
        n2 = s.execute_write(lambda tx: tx.run(
            """
            MATCH (x:Filer)
            WHERE NOT (:Filing)-[:FILED_BY]->(x)
              AND NOT (:Filing)-[:REPRESENTED_BY]->(x)
            DETACH DELETE x
            RETURN count(x) AS c
            """).single()["c"])
        print(f"W2: deleted {n1} staff FILED_BY edges, pruned {n2} evidence-less Filers")
    print("Bureau nodes:", run("MATCH (b:Bureau) RETURN count(b) AS c")[0]["c"])
    print("ADMINISTERED_BY:", run("MATCH ()-[r:ADMINISTERED_BY]->() RETURN count(r) AS c")[0]["c"])

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)