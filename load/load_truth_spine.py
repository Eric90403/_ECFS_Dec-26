"""Truth-spine loader: eCFR RuleSections/Statutes, chunks_meta CITES,
AMENDED_BY joins, ECFS staff-doc Documents (task 8).

Sources (raw cache):
- raw/ecfr/{date}/sections.jsonl  (history + current text per section)
- /mnt/data/docs/*/chunks_meta.jsonl  (rule/statute signals per FCC doc)
- raw ecfs-filings (staff uploads with id_edocs / delegated_authority_number)

Idempotent MERGEs throughout.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.edocs import normalize_doc_number
from lib.graph import driver, run
from lib.normalize import is_commission_document

WORKSPACE_DOC = {  # /mnt/data/docs dir -> FCC document number (cite key)
    "fcc-14-50": "FCC-14-50",
    "fcc-14-191": "FCC-14-191",
    "fcc-15-78": "FCC-15-78",
    "fcc-15-1183": "DA-15-1183",
    "fcc-17-29": "FCC-17-29",
    "fcc-17-314": "DA-17-314",
}
# authoritative docket list per document, from the document headers
# (chunks_meta 'dockets' are noisy text-mined signals, NOT assignments)
WORKSPACE_DOCKETS = {
    "fcc-14-50": ["12-268", "12-269"],
    "fcc-14-191": ["14-252", "12-268"],
    "fcc-15-78": ["14-252", "12-268", "12-269"],
    "fcc-15-1183": ["14-252", "12-268", "12-269"],
    "fcc-17-29": ["03-185", "15-137", "12-268"],
    "fcc-17-314": ["14-252", "12-268", "12-269", "16-306"],
}

def stat_section(s: str) -> str:
    return s.split("(")[0]

def load_ecfr_sections() -> int:
    root = config.RAW_ROOT / "ecfr"
    runs = sorted(d for d in root.iterdir() if (d / "COMPLETE").exists())
    src = runs[-1] / "sections.jsonl"
    n = 0
    with driver().session() as s:
        for line in src.open():
            r = json.loads(line)
            hist = r.get("history") or []
            if not hist:
                continue
            latest = hist[-1]
            props = {
                "ecfr_id": f"47 CFR {r['ecfr_id']}",
                "section": r["ecfr_id"],
                "title": (latest.get("name") or "")[:300] or None,
                "part": latest.get("part"),
                "current_text_date": r.get("current_text_date"),
                "text": r.get("text"),
                "amendment_count": len(hist),
            }
            s.execute_write(lambda tx: tx.run(
                "MERGE (rs:RuleSection {ecfr_id:$props.ecfr_id}) SET rs = $props",
                props=props))
            n += 1
    print(f"RuleSection nodes: {n}")
    return n

def load_chunks_cites() -> None:
    docs_root = Path("/mnt/data/docs")
    with driver().session() as s:
        for ws_dir, fcc_doc in WORKSPACE_DOC.items():
            meta = docs_root / ws_dir / "chunks_meta.jsonl"
            if not meta.exists():
                print(f"{ws_dir}: no chunks_meta, skipping signals")
            else:
                rules, statutes = set(), set()
                for line in meta.open():
                    m = json.loads(line)["meta"]
                    for r in m.get("rules", []):
                        rules.add(r.split()[0].rstrip(","))
                    for st in m.get("statutes", []):
                        statutes.add(st)
                rows = []
                for sec in sorted(rules):
                    rows.append({"doc": f"fcc:{fcc_doc}",
                                 "sec": f"47 CFR {sec}"})
                s.execute_write(lambda tx: tx.run(
                    """
                    UNWIND $rows AS row
                    MERGE (d:Document {document_key: row.doc})
                      ON CREATE SET d.doc_source = 'ecfs', d.title = $fccdoc
                    MERGE (rs:RuleSection {ecfr_id: row.sec})
                    MERGE (d)-[:CITES]->(rs)
                    """, rows=rows, fccdoc=fcc_doc))
                if statutes:
                    strows = [{"doc": f"fcc:{fcc_doc}", "cite": st,
                               "sec": stat_section(st)} for st in sorted(statutes)]
                    s.execute_write(lambda tx: tx.run(
                        """
                        UNWIND $rows AS row
                        MERGE (d:Document {document_key: row.doc})
                          ON CREATE SET d.doc_source = 'ecfs', d.title = $fccdoc
                        MERGE (t:Statute {usc_cite: '47 USC ' + row.sec})
                          ON CREATE SET t.usc_subcite = row.cite
                        MERGE (d)-[:CITES]->(t)
                        """, rows=strows, fccdoc=fcc_doc))
                print(f"{ws_dir}: {len(rules)} rule sections, {len(statutes)} statute cites")
            # primary-document IN_PROCEEDING edges from the doc headers
            dockets = WORKSPACE_DOCKETS.get(ws_dir) or []
            if dockets:
                s.execute_write(lambda tx: tx.run(
                    """
                    UNWIND $dk AS dk
                    MERGE (d:Document {document_key: $doc})
                      ON CREATE SET d.doc_source = 'ecfs', d.title = $fccdoc
                    MERGE (p:Proceeding {bureau_id: dk})
                    MERGE (d)-[:IN_PROCEEDING]->(p)
                    """, dk=dockets, doc=f"fcc:{fcc_doc}", fccdoc=fcc_doc))
                print(f"{ws_dir}: IN_PROCEEDING -> {dockets}")

def load_amended_by() -> int:
    """Join section amendment dates to FR docs: exact (part, publication_date).

    W5 resolution (D76): every AMENDED_BY edge carries explicit trust metadata
    (confidence, method, review_status), and ambiguous multi-doc date+part joins
    are recorded explicitly on RuleSection.ambiguous_amendments_json rather than
    dropped silently.
    """
    root = config.RAW_ROOT / "ecfr"
    runs = sorted(d for d in root.iterdir() if (d / "COMPLETE").exists())
    src = runs[-1] / "sections.jsonl"
    created = ambiguous = 0
    with driver().session() as s:
        for line in src.open():
            r = json.loads(line)
            hist = r.get("history") or []
            if not hist:
                continue
            part = hist[-1].get("part")
            dates = sorted({h["amendment_date"] for h in hist})
            sec_ambiguous: list[dict] = []
            for date in dates:
                if date == "2016-12-15":  # eCFR baseline retro-date, not an FR event
                    continue
                rows = run(
                    "MATCH (d:Document {doc_source:'fr'}) WHERE d.date = $date "
                    "AND toString($part) IN [x IN d.cfr_parts | toString(x)] "
                    "RETURN d.document_key AS k ORDER BY k",
                    date=date, part=part)
                if len(rows) == 1:
                    s.execute_write(lambda tx, sec=r["ecfr_id"], k=rows[0]["k"], dt=date: tx.run(
                        "MATCH (rs:RuleSection {section:$sec}), (d:Document {document_key:$k}) "
                        "MERGE (rs)-[e:AMENDED_BY]->(d) "
                        "SET e.amendment_date = $date, "
                        "    e.source = 'ecfr', "
                        "    e.confidence = 0.9, "
                        "    e.method = 'ecfr_part_date_exact', "
                        "    e.review_status = coalesce(e.review_status, 'heuristic')",
                        sec=sec, k=k, date=dt))
                    created += 1
                elif len(rows) > 1:
                    ambiguous += 1
                    sec_ambiguous.append({
                        "amendment_date": date,
                        "part": str(part),
                        "candidate_doc_keys": [row["k"] for row in rows],
                    })
            s.execute_write(
                lambda tx, sec=r["ecfr_id"], amb=sec_ambiguous: tx.run(
                    "MATCH (rs:RuleSection {section:$sec}) "
                    "SET rs.ambiguous_amendment_count = $cnt, "
                    "    rs.ambiguous_amendments_json = $amb_json",
                    sec=sec,
                    cnt=len(amb),
                    amb_json=json.dumps(amb) if amb else None,
                )
            )
    print(
        f"AMENDED_BY edges: {created} (tagged confidence=0.9, method='ecfr_part_date_exact', "
        f"review_status='heuristic'); {ambiguous} ambiguous date+part joins recorded on RuleSection"
    )
    return created

def collect_staff_doc_rows(docket_filter: str | None = None) -> list[dict]:
    """Collect deduplicated EDOCS Commission/staff Document rows from raw caches."""
    root = config.RAW_ROOT / "ecfs-filings"
    dirs = ([root / docket_filter] if docket_filter and (root / docket_filter).is_dir()
            else ([] if docket_filter else [d for d in sorted(root.iterdir()) if d.is_dir()]))
    seen = set()
    rows = []
    for d in dirs:
        for f in sorted(d.glob("*.jsonl")):
            for line in f.open():
                r = json.loads(line)
                id_edocs = r.get("id_edocs")
                if not id_edocs or id_edocs in seen:
                    continue
                if docket_filter and not is_commission_document(r):
                    continue
                seen.add(id_edocs)
                raw_dn = r.get("delegated_authority_number")
                norm_dn = normalize_doc_number(raw_dn) if raw_dn else None
                rows.append({
                    "key": f"edocs:{id_edocs}",
                    "edocs_id": str(id_edocs),
                    "title": ((r.get("documents") or [{}])[0].get("filename")
                              or None),
                    "date": r.get("date_disseminated"),
                    "doc_number": norm_dn or raw_dn,
                    "type": (r.get("submissiontype") or {}).get("short"),
                    "dockets": sorted({p.get("name")
                                       for p in (r.get("proceedings") or [])
                                       if p.get("name")}),
                })
    return rows


def load_staff_docs(docket_filter: str | None = None) -> int:
    """ECFS staff uploads (id_edocs) -> Document nodes + IN_PROCEEDING.

    Coexists safely with `load_edocs.py` (D91, Gate W23):
      - Matches existing `:Document` nodes by normalized `doc_number` first so a release
        ingested earlier by `--daily` (`fcc:DA-26-XXX`) is never duplicated as `edocs:<id>`.
      - Preserves EDOCS-enriched `title`/`doc_type`/`date`/`doc_number` when `d.edocs_enriched`
        or `d.doc_source = 'edocs'` is set, while still linking ECFS `IN_PROCEEDING` edges.
    """
    all_rows = collect_staff_doc_rows(docket_filter=docket_filter)
    existing = run(
        "MATCH (d:Document) WHERE d.doc_source IN ['ecfs', 'edocs'] "
        "RETURN d.document_key AS k, d.doc_number AS dn "
        "ORDER BY d.document_key ASC"
    )
    by_key: dict[str, str] = {}
    by_doc_num: dict[str, str] = {}
    for er in existing:
        k = er["k"]
        if not k:
            continue
        by_key[k] = k
        dn = normalize_doc_number(er["dn"])
        if dn:
            by_doc_num.setdefault(dn, k)

    resolved_rows = []
    for row in all_rows:
        r = dict(row)
        norm_dn = normalize_doc_number(r.get("doc_number"))
        target_key = by_key.get(r["key"]) or (by_doc_num.get(norm_dn) if norm_dn else None) or r["key"]
        r["target_key"] = target_key
        by_key[target_key] = target_key
        if norm_dn:
            by_doc_num.setdefault(norm_dn, target_key)
        resolved_rows.append(r)

    n = 0
    with driver().session() as s:
        def flush(rows):
            s.execute_write(lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (d:Document {document_key: row.target_key})
                ON CREATE SET
                    d.doc_source = 'ecfs',
                    d.title = row.title,
                    d.date = row.date,
                    d.doc_number = row.doc_number,
                    d.doc_type = row.type,
                    d.edocs_id = row.edocs_id
                SET d.edocs_id = coalesce(d.edocs_id, row.edocs_id),
                    d.title = CASE
                        WHEN d.doc_source = 'edocs' OR coalesce(d.edocs_enriched, false)
                        THEN d.title ELSE row.title END,
                    d.date = CASE
                        WHEN d.doc_source = 'edocs' OR coalesce(d.edocs_enriched, false)
                        THEN coalesce(d.date, row.date) ELSE row.date END,
                    d.doc_number = CASE
                        WHEN d.doc_source = 'edocs' OR coalesce(d.edocs_enriched, false)
                        THEN coalesce(d.doc_number, row.doc_number) ELSE row.doc_number END,
                    d.doc_type = CASE
                        WHEN d.doc_source = 'edocs' OR coalesce(d.edocs_enriched, false)
                        THEN d.doc_type ELSE row.type END
                WITH d, row
                UNWIND row.dockets AS dk
                MERGE (p:Proceeding {bureau_id: dk})
                MERGE (d)-[:IN_PROCEEDING]->(p)
                """, rows=rows))
        for offset in range(0, len(resolved_rows), 500):
            batch = resolved_rows[offset:offset + 500]
            flush(batch)
            n += len(batch)
    print(f"staff/EDOCS Document nodes: {n}")
    return n

if __name__ == "__main__":
    load_ecfr_sections()
    load_chunks_cites()
    load_amended_by()
    load_staff_docs()
    for q, label in [
        ("MATCH (rs:RuleSection) RETURN count(rs) AS c", "RuleSection"),
        ("MATCH (t:Statute) RETURN count(t) AS c", "Statute"),
        ("MATCH (:Document)-[:CITES]->(rs:RuleSection) RETURN count(*) AS c", "CITES(RuleSection)"),
        ("MATCH (rs)-[:AMENDED_BY]->(:Document) RETURN count(*) AS c", "AMENDED_BY"),
        ("MATCH (d:Document {doc_source:'ecfs'}) RETURN count(d) AS c", "ecfs Document"),
    ]:
        print(label, run(q)[0]["c"])
