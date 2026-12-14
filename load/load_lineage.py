"""Load temporal corporate lineage (SUCCEEDED_BY / FORMERLY_KNOWN_AS) & edge trust metadata (D76).

Reads `taxonomy/corporate_lineage.yaml` and creates dated lineage edges ONLY
between existing :Filer nodes (preserving W2: zero orphan Filers). Also stamps
explicit trust metadata (confidence, method, review_status) on existing
JOINT_MEMBER edges.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.graph import driver, run

LINEAGE_YAML = Path(__file__).resolve().parent.parent / "taxonomy" / "corporate_lineage.yaml"


def load_lineage(yaml_path: Path = LINEAGE_YAML) -> tuple[int, int, int]:
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    edges = data.get("edges") or []
    rebrands = data.get("rebrand_notes") or []
    joint_coalitions = data.get("joint_members") or []

    created = skipped = 0
    with driver().session() as s:
        for e in edges:
            rel = e["relation"]
            if rel not in ("SUCCEEDED_BY", "FORMERLY_KNOWN_AS"):
                raise ValueError(f"Unsupported lineage relation: {rel!r}")
            res = s.execute_write(
                lambda tx, row=e, rel_type=rel: tx.run(
                    f"""
                    MATCH (a:Filer {{norm_key: $from_nk}})
                    MATCH (b:Filer {{norm_key: $to_nk}})
                    MERGE (a)-[r:{rel_type}]->(b)
                    SET r.effective_date = $effective_date,
                        r.event_type = $event_type,
                        r.evidence_url = $evidence_url,
                        r.method = $method,
                        r.confidence = $confidence,
                        r.review_status = $review_status,
                        r.notes = $notes
                    RETURN count(r) AS c
                    """,
                    from_nk=row["from_norm_key"],
                    to_nk=row["to_norm_key"],
                    effective_date=row["effective_date"],
                    event_type=row["event_type"],
                    evidence_url=row["evidence_url"],
                    method=row["method"],
                    confidence=float(row["confidence"]),
                    review_status=row["review_status"],
                    notes=row.get("notes"),
                ).single()
            )
            c = (res or {}).get("c", 0)
            if c:
                created += 1
            else:
                skipped += 1
                print(f"  WARN: skipped lineage {e['from_norm_key']} -> {e['to_norm_key']} (missing Filer)")

        notes_set = 0
        for rb in rebrands:
            res = s.execute_write(
                lambda tx, row=rb: tx.run(
                    """
                    MATCH (f:Filer {norm_key: $nk})
                    SET f.modern_name = $modern_name,
                        f.rebrand_effective_date = $effective_date,
                        f.rebrand_evidence_url = $evidence_url,
                        f.lineage_notes_json = $note_json
                    RETURN count(f) AS c
                    """,
                    nk=row["norm_key"],
                    modern_name=row["modern_name"],
                    effective_date=row["effective_date"],
                    evidence_url=row["evidence_url"],
                    note_json=json.dumps(row),
                ).single()
            )
            notes_set += (res or {}).get("c", 0)

        for jc in joint_coalitions:
            s.execute_write(
                lambda tx, row=jc: tx.run(
                    """
                    MATCH (c:Filer {norm_key: $coal_nk})
                    UNWIND $members AS m_nk
                    MATCH (m:Filer {norm_key: m_nk})
                    WHERE c <> m
                    MERGE (c)-[jm:JOINT_MEMBER]->(m)
                    SET jm.provenance = coalesce(jm.provenance, $prov),
                        jm.confidence = 1.0,
                        jm.method = 'asserted_human',
                        jm.review_status = 'certified'
                    """,
                    coal_nk=row["coalition_norm_key"],
                    members=row["member_norm_keys"],
                    prov=row.get("provenance", "owner review"),
                )
            )

        # Stamp explicit trust metadata on existing owner-approved JOINT_MEMBER edges
        jm_res = s.execute_write(
            lambda tx: tx.run(
                """
                MATCH ()-[r:JOINT_MEMBER]->()
                SET r.confidence = coalesce(r.confidence, 1.0),
                    r.method = coalesce(r.method, 'asserted_human'),
                    r.review_status = coalesce(r.review_status, 'certified')
                RETURN count(r) AS c
                """
            ).single()
        )
        jm_cnt = (jm_res or {}).get("c", 0)

    print(
        f"Corporate lineage loaded: {created} SUCCEEDED_BY/FORMERLY_KNOWN_AS edges "
        f"({skipped} skipped), {notes_set} rebrand annotations, {jm_cnt} JOINT_MEMBER edges stamped"
    )
    return created, notes_set, jm_cnt


if __name__ == "__main__":
    load_lineage()
