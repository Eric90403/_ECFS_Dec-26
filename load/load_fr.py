"""FR loader: raw FR docs -> Document + Rulemaking + COMPRISES/IN_PROCEEDING.

Keying decisions (NOTES.md D15):
- Document.document_key = "fr:" + FR document_number.
- Rulemaking: RIN when the FR doc carries one (key "rin:"+RIN); FCC docs
  often have NO RIN, so no-RIN docs get a per-doc Rulemaking ("fronly:"+doc)
  holding COMPRISES to their dockets. No title parsing anywhere.
- IN_PROCEEDING edges from docket_ids strings parsed as
  "<bureau> Docket No. NN-NNN"; "FCC NN-NN"/"FR ID"/other strings skipped
  (FCC doc numbers are the Document's own identifier; FR ID is internal).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver, run

DOCKET_RE = re.compile(r"^([A-Z]{2,4})?\s*Docket No\.?\s*(\d{2,3}-\d+)$", re.I)

def parse_dockets(docket_ids):
    out = []
    for s in docket_ids or []:
        m = DOCKET_RE.match(s.strip())
        if m:
            out.append(m.group(2))
    return sorted(set(out))

def main():
    root = config.RAW_ROOT / "fr"
    runs = sorted(d for d in root.iterdir() if (d / "COMPLETE").exists())
    if not runs:
        raise RuntimeError("no COMPLETE fr run")
    src = runs[-1] / "fr-docs.jsonl"
    print(f"loading {src}")
    n = 0
    batch = []
    with driver().session() as s:
        def flush(rows):
            s.execute_write(lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (d:Document {document_key: row.key})
                  SET d.fr_document_number = row.fr_number,
                      d.doc_type = row.doc_type,
                      d.date = row.date,
                      d.citation = row.citation,
                      d.title = row.title,
                      d.url = row.url,
                      d.action = row.action,
                      d.cfr_parts = row.cfr_parts,
                      d.rin = row.rin,
                      d.doc_source = 'fr'
                WITH d, row
                UNWIND row.dockets AS dk
                MERGE (p:Proceeding {bureau_id: dk})
                MERGE (d)-[:IN_PROCEEDING]->(p)
                WITH d, row
                WHERE row.rm_key IS NOT NULL
                MERGE (rm:Rulemaking {key: row.rm_key})
                  ON CREATE SET rm.rin = row.rin, rm.name = row.title
                MERGE (rm)-[:ESTABLISHED_BY]->(d)
                WITH rm, row, d
                UNWIND row.dockets AS dk
                MERGE (p:Proceeding {bureau_id: dk})
                MERGE (rm)-[:COMPRISES {source:'fr'}]->(p)
                """, rows=rows))
        for line in src.open():
            r = json.loads(line)
            fr_number = r.get("document_number")
            if not fr_number:
                continue
            rin = (r.get("regulation_id_numbers") or [None])[0]
            dockets = parse_dockets(r.get("docket_ids"))
            parts = sorted({c.get("part") for c in (r.get("cfr_references") or [])
                            if c.get("part")})
            doc_type = r.get("type")
            batch.append({
                "key": f"fr:{fr_number}",
                "fr_number": fr_number,
                "doc_type": doc_type,
                "date": r.get("publication_date"),
                "citation": r.get("citation"),
                "title": (r.get("title") or "")[:500] or None,
                "url": r.get("html_url"),
                "action": (r.get("action") or "")[:300] or None,
                "cfr_parts": parts,
                "rin": rin,
                "dockets": dockets,
                "rm_key": f"rin:{rin}" if rin else (f"fronly:{fr_number}" if dockets else None),
            })
            if len(batch) >= 500:
                flush(batch); n += len(batch); batch = []
        if batch:
            flush(batch); n += len(batch)
    print(f"processed {n} FR docs")
    for q, label in [
        ("MATCH (d:Document {doc_source:'fr'}) RETURN count(d) AS c", "FR Document"),
        ("MATCH (r:Rulemaking) RETURN count(r) AS c", "Rulemaking"),
        ("MATCH (:Rulemaking)-[:COMPRISES]->(:Proceeding) RETURN count(*) AS c", "COMPRISES"),
        ("MATCH (:Document)-[:IN_PROCEEDING]->(:Proceeding) RETURN count(*) AS c", "IN_PROCEEDING"),
    ]:
        print(label, run(q)[0]["c"])

if __name__ == "__main__":
    main()
