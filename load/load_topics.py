#!/usr/bin/env python3
"""Idempotent loader for curated Policy Topics and Issue -> Topic crosswalk (D86).

Loads:
  - `taxonomy/policy_topics.yaml` -> (:Topic {topic_id}) + (:Topic)-[:BROADER_THAN]->(:Topic)
  - `taxonomy/issue_topic_map.yaml` -> (:Issue)-[:MAPS_TO_TOPIC {trust metadata}]->(:Topic)

Local Issue nodes and all evidence links stay untouched. Refuses uncertified
artifacts unless `--allow-draft` is passed; fails loud on unknown issue IDs;
reconciles stale curated mapping edges absent from the current YAML.

Usage:
    venv/bin/python load/load_topics.py
    venv/bin/python load/load_topics.py --allow-draft
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.graph import run, run_write
from lib.taxonomy import TAXONOMY_DIR, validate_taxonomy
from lib.topics import (
    load_issue_topic_map,
    load_policy_topics,
    topic_coverage,
    validate_issue_topic_map,
)

CONSTRAINTS = [
    "CREATE CONSTRAINT topic_id IF NOT EXISTS FOR (t:Topic) REQUIRE t.topic_id IS UNIQUE",
]


def ensure_schema() -> None:
    for statement in CONSTRAINTS:
        run_write(statement)


def topic_rows(topics_data: dict) -> list[dict]:
    version = str(topics_data.get("version", "1.0"))
    rows = []
    for term in topics_data.get("terms") or []:
        rows.append({
            "topic_id": term["id"],
            "preferred_label": term["preferred_label"],
            "parent": term.get("parent"),
            "synonyms": term.get("synonyms") or [],
            "scope_note": term["scope_note"],
            "does_not_include": term["does_not_include"],
            "status": term["status"],
            "taxonomy_version": str(term.get("taxonomy_version") or version),
        })
    return rows


def mapping_rows(map_data: dict, topics_data: dict) -> list[dict]:
    default_version = str(
        map_data.get("taxonomy_version")
        or topics_data.get("version", "1.0")
    )
    rows = []
    for m in map_data.get("mappings") or []:
        rows.append({
            "issue_id": m["issue_id"],
            "topic_id": m["topic_id"],
            "match": m["match"],
            "primary": bool(m["primary"]),
            "confidence": float(m["confidence"]),
            "rationale": m["rationale"],
            "review_status": m["status"],
            "taxonomy_version": str(m.get("taxonomy_version") or default_version),
            "reviewed_by": m["reviewed_by"],
            "reviewed_at": m["reviewed_at"],
        })
    return rows


def load_topics(rows: list[dict]) -> int:
    run_write(
        "UNWIND $rows AS row "
        "MERGE (t:Topic {topic_id: row.topic_id}) "
        "SET t.preferred_label = row.preferred_label, "
        "    t.parent = row.parent, "
        "    t.synonyms = row.synonyms, "
        "    t.scope_note = row.scope_note, "
        "    t.does_not_include = row.does_not_include, "
        "    t.status = row.status, "
        "    t.taxonomy_version = row.taxonomy_version",
        rows=rows,
    )
    parent_edges = [
        {"parent": r["parent"], "child": r["topic_id"]}
        for r in rows if r.get("parent")
    ]
    if parent_edges:
        run_write(
            "UNWIND $edges AS e "
            "MATCH (p:Topic {topic_id: e.parent}), (c:Topic {topic_id: e.child}) "
            "MERGE (p)-[:BROADER_THAN]->(c)",
            edges=parent_edges,
        )
    return len(rows)


def load_mappings(rows: list[dict]) -> int:
    keys = [f"{r['issue_id']}|{r['topic_id']}" for r in rows]
    run_write(
        "MATCH (i:Issue)-[r:MAPS_TO_TOPIC {method:'curated'}]->(t:Topic) "
        "WHERE NOT (i.issue_id + '|' + t.topic_id) IN $keys "
        "DELETE r",
        keys=keys,
    )
    if rows:
        run_write(
            "UNWIND $rows AS row "
            "MATCH (i:Issue {issue_id: row.issue_id}), (t:Topic {topic_id: row.topic_id}) "
            "MERGE (i)-[r:MAPS_TO_TOPIC]->(t) "
            "SET r.match = row.match, "
            "    r.primary = row.primary, "
            "    r.confidence = row.confidence, "
            "    r.rationale = row.rationale, "
            "    r.method = 'curated', "
            "    r.review_status = row.review_status, "
            "    r.taxonomy_version = row.taxonomy_version, "
            "    r.reviewed_by = row.reviewed_by, "
            "    r.reviewed_at = row.reviewed_at",
            rows=rows,
        )
    return len(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--allow-draft", action="store_true",
                    help="Allow loading uncertified taxonomy/map files")
    ap.add_argument("--taxonomy-dir", type=Path, default=TAXONOMY_DIR)
    args = ap.parse_args()

    errors = validate_taxonomy(args.taxonomy_dir)
    if errors:
        print("ABORT: taxonomy validation failed:")
        for e in errors:
            print(f"  - {e}")
        return 1

    topics_data = load_policy_topics(args.taxonomy_dir)
    if not args.allow_draft:
        if topics_data.get("certification_status") != "certified":
            print("ABORT: policy_topics facet is not certified (pass --allow-draft to override)")
            return 1
    map_errors = validate_issue_topic_map(
        args.taxonomy_dir,
        require_certified=not args.allow_draft,
    )
    if map_errors:
        print("ABORT: issue_topic_map validation failed:")
        for e in map_errors:
            print(f"  - {e}")
        return 1

    map_data = load_issue_topic_map(args.taxonomy_dir)
    t_rows = topic_rows(topics_data)
    m_rows = mapping_rows(map_data, topics_data)

    known_issues = {
        str(r["issue_id"])
        for r in run("MATCH (i:Issue) WHERE i.issue_id IS NOT NULL "
                     "RETURN i.issue_id AS issue_id")
    }
    missing = sorted({r["issue_id"] for r in m_rows} - known_issues)
    if missing:
        print("ABORT: issue_topic_map references unknown Issue IDs:")
        for issue_id in missing:
            print(f"  - {issue_id}")
        return 1

    ensure_schema()
    n_topics = load_topics(t_rows)
    n_maps = load_mappings(m_rows)
    coverage = topic_coverage(known_issues, args.taxonomy_dir)

    print(
        "Topic crosswalk load complete:\n"
        f"  Topic nodes          : {n_topics}\n"
        f"  MAPS_TO_TOPIC edges  : {n_maps}\n"
        f"  Issue coverage       : {coverage['issues_mapped']}/{coverage['issues_total']} "
        f"(unmapped={coverage['issues_unmapped']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
