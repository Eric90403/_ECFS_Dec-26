"""Idempotent Neo4j loader for certified ECFS Taxonomy & 47 CFR § 2.106 Allocations (D75).

Loads:
  1. Certified YAML taxonomy facets (`taxonomy/*.yaml`):
     - :SpectrumBand (Level 1 macro ranges + Level 2 bands + Level 3 sub-bands/blocks)
     - :Technology (Services & Technologies + MAPS_TO_SERVICE -> :RadioService)
     - :LicensingPhilosophy (policy-shift tags)
     - W6 FR crosswalk dual properties on :Document {doc_source:'fr'} (raw doc_type untouched)
  2. eCFR Title 47 structure (`rule_parts.jsonl`) + § 2.106 footnotes (`footnotes_2_106.jsonl`):
     - :RulePart (77 Title 47 Parts) + (:RuleSection)-[:IN_PART]->(:RulePart)
     - :AllocationFootnote (946 structured 5.### / US### / NG### / G### footnotes)
  3. FCC OET § 2.106 Table (`us_allocations_2_106.jsonl`):
     - :AllocationSlice (1,039 Federal & Non-Federal band slices)
     - :RadioService (29 canonical ITU/FCC § 2.106 services)
     - (:SpectrumBand {level:>=2})-[:HAS_SLICE]->(:AllocationSlice) via sub_ranges-aware overlap
     - (:AllocationSlice)-[:ALLOCATED_TO {status, qualifier, footnotes}]->(:RadioService)
     - (:AllocationSlice)-[:HAS_FOOTNOTE]->(:AllocationFootnote)
     - (:AllocationSlice)-[:GOVERNED_BY_PART]->(:RulePart)

Refuses to load uncertified YAML files unless `--allow-draft` is passed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver, run
from lib.taxonomy import (
    FRDocTypeCrosswalk,
    TAXONOMY_DIR,
    band_overlaps_slice,
    load_all_facets,
    term_levels,
    validate_taxonomy,
)

CONSTRAINTS = [
    "CREATE CONSTRAINT spectrum_band_id IF NOT EXISTS FOR (n:SpectrumBand) REQUIRE n.band_id IS UNIQUE",
    "CREATE CONSTRAINT allocation_slice_id IF NOT EXISTS FOR (n:AllocationSlice) REQUIRE n.slice_id IS UNIQUE",
    "CREATE CONSTRAINT radio_service_name IF NOT EXISTS FOR (n:RadioService) REQUIRE n.service_name IS UNIQUE",
    "CREATE CONSTRAINT allocation_footnote_code IF NOT EXISTS FOR (n:AllocationFootnote) REQUIRE n.code IS UNIQUE",
    "CREATE CONSTRAINT rule_part_num IF NOT EXISTS FOR (n:RulePart) REQUIRE n.part IS UNIQUE",
    "CREATE CONSTRAINT technology_id IF NOT EXISTS FOR (n:Technology) REQUIRE n.tech_id IS UNIQUE",
    "CREATE CONSTRAINT licensing_philosophy_id IF NOT EXISTS FOR (n:LicensingPhilosophy) REQUIRE n.philosophy_id IS UNIQUE",
    "CREATE INDEX document_fcc_doc_type IF NOT EXISTS FOR (d:Document) ON (d.fcc_doc_type)",
    "CREATE INDEX allocation_slice_mhz IF NOT EXISTS FOR (s:AllocationSlice) ON (s.min_mhz, s.max_mhz)",
]


def _latest_ecfr_alloc_dir() -> Path:
    root = config.RAW_ROOT / "ecfr_allocations"
    runs = sorted(d for d in root.iterdir() if d.is_dir() and (d / "COMPLETE").exists())
    if not runs:
        raise RuntimeError(f"No COMPLETE eCFR allocations run found in {root}")
    return runs[-1]


def ensure_schema() -> None:
    with driver().session() as s:
        for stmt in CONSTRAINTS:
            s.execute_write(lambda tx, q=stmt: tx.run(q))


def load_rule_parts(ecfr_dir: Path) -> int:
    rows = [json.loads(l) for l in (ecfr_dir / "rule_parts.jsonl").open(encoding="utf-8")]
    with driver().session() as s:
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (rp:RulePart {part: row.part})
                SET rp.label = row.label,
                    rp.description = row.description,
                    rp.reserved = row.reserved,
                    rp.section_count = row.section_count,
                    rp.ecfr_date = $ecfr_date
                """,
                rows=rows,
                ecfr_date=ecfr_dir.name,
            )
        )
        # Link existing RuleSection nodes to their RulePart
        s.execute_write(
            lambda tx: tx.run(
                """
                MATCH (rs:RuleSection)
                WHERE rs.part IS NOT NULL
                MATCH (rp:RulePart {part: toString(rs.part)})
                MERGE (rs)-[:IN_PART]->(rp)
                """
            )
        )
    return len(rows)


def load_footnotes(ecfr_dir: Path) -> int:
    rows = [json.loads(l) for l in (ecfr_dir / "footnotes_2_106.jsonl").open(encoding="utf-8")]
    with driver().session() as s:
        for i in range(0, len(rows), 250):
            batch = rows[i : i + 250]
            s.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $rows AS row
                    MERGE (fn:AllocationFootnote {code: row.code})
                    SET fn.category = row.category,
                        fn.text = row.text,
                        fn.band_mentions = row.band_mentions,
                        fn.ecfr_date = $ecfr_date
                    """,
                    rows=b,
                    ecfr_date=ecfr_dir.name,
                )
            )
    return len(rows)


def spectrum_band_rows(facet_data: dict) -> list[dict]:
    """Build normalized SpectrumBand rows (including inline level-3 children)."""
    ver = str(facet_data.get("version", "1.0"))
    terms = facet_data["terms"]
    levels = term_levels(terms)
    rows = []
    for t in terms:
        level = levels.get(t["id"], 1)
        default_kind = "macro_range" if level == 1 else ("band" if level == 2 else "sub_band")
        rows.append({
            "band_id": t["id"],
            "preferred_label": t["preferred_label"],
            "level": level,
            "term_kind": t.get("term_kind") or default_kind,
            "block_label": t.get("block_label"),
            "min_mhz": float(t["min_mhz"]),
            "max_mhz": float(t["max_mhz"]) if t.get("max_mhz") is not None else None,
            "sub_ranges_json": json.dumps(t["sub_ranges"]) if t.get("sub_ranges") else None,
            "synonyms": t["synonyms"],
            "scope_note": t["scope_note"],
            "does_not_include": t["does_not_include"],
            "status": t["status"],
            "priority": t.get("priority"),
            "ntia_review": bool(t.get("ntia_review", False)),
            "cfr_parts": [str(p) for p in (t.get("cfr_parts") or [])],
            "allocations_2_106_slices": [
                str(x) for x in (t.get("allocations_2_106_slices") or [])
            ],
            "us_table_footnotes": [
                str(x) for x in (t.get("us_table_footnotes") or [])
            ],
            "review_notes": t.get("review_notes"),
            "taxonomy_version": ver,
        })
    return rows


def load_spectrum_bands(facet_data: dict) -> int:
    terms = facet_data["terms"]
    rows = spectrum_band_rows(facet_data)
    parent_edges = []
    part_edges = []
    for t in terms:
        if t.get("parent"):
            parent_edges.append({"parent": t["parent"], "child": t["id"]})
        for p in t.get("cfr_parts") or []:
            part_edges.append({"band_id": t["id"], "part": str(p)})

    with driver().session() as s:
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (b:SpectrumBand {band_id: row.band_id})
                SET b.preferred_label = row.preferred_label,
                    b.level = row.level,
                    b.term_kind = row.term_kind,
                    b.block_label = row.block_label,
                    b.min_mhz = row.min_mhz,
                    b.max_mhz = row.max_mhz,
                    b.sub_ranges_json = row.sub_ranges_json,
                    b.synonyms = row.synonyms,
                    b.scope_note = row.scope_note,
                    b.does_not_include = row.does_not_include,
                    b.status = row.status,
                    b.priority = row.priority,
                    b.ntia_review = row.ntia_review,
                    b.cfr_parts = row.cfr_parts,
                    b.allocations_2_106_slices = row.allocations_2_106_slices,
                    b.us_table_footnotes = row.us_table_footnotes,
                    b.review_notes = row.review_notes,
                    b.taxonomy_version = row.taxonomy_version
                """,
                rows=rows,
            )
        )
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $edges AS e
                MATCH (p:SpectrumBand {band_id: e.parent}), (c:SpectrumBand {band_id: e.child})
                MERGE (p)-[:BROADER_THAN]->(c)
                """,
                edges=parent_edges,
            )
        )
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $edges AS e
                MATCH (b:SpectrumBand {band_id: e.band_id}), (rp:RulePart {part: e.part})
                MERGE (b)-[:GOVERNED_BY_PART]->(rp)
                """,
                edges=part_edges,
            )
        )
    return len(rows)


def load_allocation_slices(slices_path: Path, band_terms: list[dict]) -> tuple[int, int]:
    slices = [json.loads(l) for l in slices_path.open(encoding="utf-8")]
    linked_bands = [t for t in band_terms if t.get("parent") is not None]

    # Deduplicate slice_id deterministically (append page if duplicate boundary appears)
    seen_ids: dict[str, int] = {}
    slice_rows = []
    alloc_edges = []
    fn_edges = []
    part_edges = []
    band_slice_edges = []

    for s in slices:
        base_id = f"{s['table']}:{s['min_mhz']}-{s['max_mhz']}"
        cnt = seen_ids.get(base_id, 0)
        seen_ids[base_id] = cnt + 1
        sid = base_id if cnt == 0 else f"{base_id}#{cnt + 1}"

        slice_rows.append({
            "slice_id": sid,
            "table": s["table"],
            "shared_us_cell": bool(s.get("shared_us_cell")),
            "band_label": s["band_label"],
            "min_mhz": s["min_mhz"],
            "max_mhz": s["max_mhz"],
            "unit": s["unit"],
            "page": s.get("page"),
            "source": "47 CFR 2.106 / fcctable.docx",
        })

        for a in s.get("allocations") or []:
            alloc_edges.append({
                "slice_id": sid,
                "service_name": a["service"],
                "status": a["status"],
                "qualifier": a.get("qualifier"),
                "footnotes": a.get("footnotes") or [],
            })
        for fn in s.get("footnotes") or []:
            fn_edges.append({"slice_id": sid, "code": fn})
        for rp in s.get("fcc_rule_parts") or []:
            part_edges.append({
                "slice_id": sid,
                "part": str(rp["part"]),
                "subpart": rp.get("subpart"),
                "label": rp.get("label"),
            })
        if s["min_mhz"] is not None:
            for b in linked_bands:
                if band_overlaps_slice(b, s["min_mhz"], s["max_mhz"]):
                    band_slice_edges.append({"band_id": b["id"], "slice_id": sid})

    with driver().session() as sess:
        for i in range(0, len(slice_rows), 250):
            batch = slice_rows[i : i + 250]
            sess.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $rows AS row
                    MERGE (s:AllocationSlice {slice_id: row.slice_id})
                    SET s.table = row.table,
                        s.shared_us_cell = row.shared_us_cell,
                        s.band_label = row.band_label,
                        s.min_mhz = row.min_mhz,
                        s.max_mhz = row.max_mhz,
                        s.unit = row.unit,
                        s.page = row.page,
                        s.source = row.source
                    """,
                    rows=b,
                )
            )

        for i in range(0, len(alloc_edges), 500):
            batch = alloc_edges[i : i + 500]
            sess.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (s:AllocationSlice {slice_id: e.slice_id})
                    MERGE (svc:RadioService {service_name: e.service_name})
                    MERGE (s)-[r:ALLOCATED_TO {status: e.status}]->(svc)
                    SET r.qualifier = e.qualifier,
                        r.footnotes = e.footnotes
                    """,
                    edges=b,
                )
            )

        for i in range(0, len(fn_edges), 500):
            batch = fn_edges[i : i + 500]
            sess.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (s:AllocationSlice {slice_id: e.slice_id})
                    MERGE (fn:AllocationFootnote {code: e.code})
                    MERGE (s)-[:HAS_FOOTNOTE]->(fn)
                    """,
                    edges=b,
                )
            )

        for i in range(0, len(part_edges), 500):
            batch = part_edges[i : i + 500]
            sess.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (s:AllocationSlice {slice_id: e.slice_id})
                    MERGE (rp:RulePart {part: e.part})
                    MERGE (s)-[r:GOVERNED_BY_PART]->(rp)
                    SET r.subpart = e.subpart,
                        r.label = e.label
                    """,
                    edges=b,
                )
            )

        for i in range(0, len(band_slice_edges), 500):
            batch = band_slice_edges[i : i + 500]
            sess.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (b:SpectrumBand {band_id: e.band_id}), (s:AllocationSlice {slice_id: e.slice_id})
                    MERGE (b)-[:HAS_SLICE]->(s)
                    """,
                    edges=b,
                )
            )

    return len(slice_rows), len(band_slice_edges)


def load_technologies(facet_data: dict) -> int:
    ver = str(facet_data.get("version", "1.0"))
    rows = []
    parent_edges = []
    svc_edges = []
    part_edges = []
    for t in facet_data["terms"]:
        rows.append({
            "tech_id": t["id"],
            "preferred_label": t["preferred_label"],
            "synonyms": t["synonyms"],
            "scope_note": t["scope_note"],
            "does_not_include": t["does_not_include"],
            "status": t["status"],
            "cfr_parts": [str(p) for p in (t.get("cfr_parts") or [])],
            "taxonomy_version": ver,
        })
        if t.get("parent"):
            parent_edges.append({"parent": t["parent"], "child": t["id"]})
        for svc in t.get("cfr_2_106_services") or []:
            svc_edges.append({"tech_id": t["id"], "service_name": svc.upper()})
        for p in t.get("cfr_parts") or []:
            part_edges.append({"tech_id": t["id"], "part": str(p)})

    with driver().session() as s:
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (t:Technology {tech_id: row.tech_id})
                SET t.preferred_label = row.preferred_label,
                    t.synonyms = row.synonyms,
                    t.scope_note = row.scope_note,
                    t.does_not_include = row.does_not_include,
                    t.status = row.status,
                    t.cfr_parts = row.cfr_parts,
                    t.taxonomy_version = row.taxonomy_version
                """,
                rows=rows,
            )
        )
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $edges AS e
                MATCH (p:Technology {tech_id: e.parent}), (c:Technology {tech_id: e.child})
                MERGE (p)-[:BROADER_THAN]->(c)
                """,
                edges=parent_edges,
            )
        )
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $edges AS e
                MATCH (t:Technology {tech_id: e.tech_id})
                MERGE (svc:RadioService {service_name: e.service_name})
                MERGE (t)-[:MAPS_TO_SERVICE]->(svc)
                """,
                edges=svc_edges,
            )
        )
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $edges AS e
                MATCH (t:Technology {tech_id: e.tech_id}), (rp:RulePart {part: e.part})
                MERGE (t)-[:GOVERNED_BY_PART]->(rp)
                """,
                edges=part_edges,
            )
        )
    return len(rows)


def load_licensing_philosophy(facet_data: dict) -> int:
    ver = str(facet_data.get("version", "1.0"))
    rows = []
    parent_edges = []
    for t in facet_data["terms"]:
        rows.append({
            "philosophy_id": t["id"],
            "preferred_label": t["preferred_label"],
            "synonyms": t["synonyms"],
            "scope_note": t["scope_note"],
            "does_not_include": t["does_not_include"],
            "status": t["status"],
            "taxonomy_version": ver,
        })
        if t.get("parent"):
            parent_edges.append({"parent": t["parent"], "child": t["id"]})

    with driver().session() as s:
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $rows AS row
                MERGE (lp:LicensingPhilosophy {philosophy_id: row.philosophy_id})
                SET lp.preferred_label = row.preferred_label,
                    lp.synonyms = row.synonyms,
                    lp.scope_note = row.scope_note,
                    lp.does_not_include = row.does_not_include,
                    lp.status = row.status,
                    lp.taxonomy_version = row.taxonomy_version
                """,
                rows=rows,
            )
        )
        s.execute_write(
            lambda tx: tx.run(
                """
                UNWIND $edges AS e
                MATCH (p:LicensingPhilosophy {philosophy_id: e.parent}),
                      (c:LicensingPhilosophy {philosophy_id: e.child})
                MERGE (p)-[:BROADER_THAN]->(c)
                """,
                edges=parent_edges,
            )
        )
    return len(rows)


def apply_w6_crosswalk(taxonomy_dir: Path = TAXONOMY_DIR) -> int:
    """Populate dual fcc_doc_type properties on all FR Document nodes without altering raw doc_type."""
    cw = FRDocTypeCrosswalk(taxonomy_dir)
    docs = run(
        "MATCH (d:Document {doc_source:'fr'}) "
        "RETURN d.document_key AS k, d.doc_type AS dt, d.action AS act, d.title AS ttl"
    )
    updates = []
    for d in docs:
        res = cw.classify(d["dt"], d["act"], d["ttl"])
        updates.append({
            "k": d["k"],
            "fcc_doc_type": res["fcc_doc_type"],
            "fcc_doc_type_id": res["term_id"],
            "fcc_doc_type_rule": res["rule_id"],
        })

    with driver().session() as s:
        for i in range(0, len(updates), 1000):
            batch = updates[i : i + 1000]
            s.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $rows AS row
                    MATCH (d:Document {document_key: row.k})
                    SET d.fcc_doc_type = row.fcc_doc_type,
                        d.fcc_doc_type_id = row.fcc_doc_type_id,
                        d.fcc_doc_type_rule = row.fcc_doc_type_rule
                    """,
                    rows=b,
                )
            )
    return len(updates)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--allow-draft", action="store_true", help="Allow loading uncertified taxonomy files")
    ap.add_argument("--taxonomy-dir", type=Path, default=TAXONOMY_DIR)
    args = ap.parse_args()

    errors = validate_taxonomy(args.taxonomy_dir)
    if errors:
        print("ABORT: taxonomy validation failed:")
        for e in errors:
            print(f"  - {e}")
        return 1

    facets = load_all_facets(args.taxonomy_dir)
    if not args.allow_draft:
        uncert = [f for f, d in facets.items() if d.get("certification_status") != "certified"]
        if uncert:
            print(f"ABORT: uncertified taxonomy facets: {uncert} (pass --allow-draft to override)")
            return 1

    ensure_schema()
    ecfr_dir = _latest_ecfr_alloc_dir()
    slices_path = config.RAW_ROOT / "allocations" / "parsed" / "us_allocations_2_106.jsonl"
    if not slices_path.exists():
        raise RuntimeError(f"Missing parsed allocation slices: {slices_path}")

    n_rp = load_rule_parts(ecfr_dir)
    n_fn = load_footnotes(ecfr_dir)
    n_sb = load_spectrum_bands(facets["spectrum_bands"])
    n_sl, n_bs = load_allocation_slices(slices_path, facets["spectrum_bands"]["terms"])
    n_te = load_technologies(facets["services_technologies"])
    n_lp = load_licensing_philosophy(facets["licensing_philosophy"])
    n_w6 = apply_w6_crosswalk(args.taxonomy_dir)

    print(
        f"Taxonomy load complete:\n"
        f"  RulePart            : {n_rp}\n"
        f"  AllocationFootnote  : {n_fn}\n"
        f"  SpectrumBand        : {n_sb}\n"
        f"  AllocationSlice     : {n_sl} ({n_bs} HAS_SLICE links to Level-2+ bands/blocks)\n"
        f"  Technology          : {n_te}\n"
        f"  LicensingPhilosophy : {n_lp}\n"
        f"  W6 FR Documents     : {n_w6} tagged with fcc_doc_type"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
