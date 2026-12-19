"""Offline tests for curated Topic crosswalk validation, loader, and API (D86)."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib.taxonomy import TAXONOMY_DIR, validate_taxonomy
from lib.topics import (
    load_issue_topic_map,
    topic_coverage,
    validate_issue_topic_map,
)
from load import load_topics

with patch("lib.secrets.load", return_value=None), \
     patch("neo4j.GraphDatabase.driver", return_value=MagicMock()):
    from load import research_api


def _copy_taxonomy(tmp_path: Path) -> Path:
    d = tmp_path / "taxonomy"
    d.mkdir()
    for name in ("policy_topics.yaml", "issue_topic_map.yaml"):
        shutil.copy(TAXONOMY_DIR / name, d / name)
    return d


def test_policy_topics_and_map_validate():
    assert validate_taxonomy() == []
    assert validate_issue_topic_map(issue_ids={
        "25-331:I07", "25-168:I14", "25-322:I04", "25-322:I02", "25-322:I11"
    }, require_certified=True) == []
    mappings = load_issue_topic_map()["mappings"]
    pairs = {(m["issue_id"], m["topic_id"]) for m in mappings}
    assert ("25-331:I07", "mvpd-bargaining-leverage") in pairs
    assert ("25-168:I14", "mvpd-carriage-requirements") in pairs
    assert ("25-322:I04", "affiliate-network-relationship") in pairs
    assert ("25-322:I02", "affiliate-network-relationship") in pairs
    dual = [m for m in mappings if m["issue_id"] == "25-322:I11"]
    assert {m["topic_id"] for m in dual} == {
        "affiliate-network-relationship", "mvpd-bargaining-leverage"
    }
    assert sum(1 for m in dual if m["primary"]) == 1


def test_map_validation_catches_duplicates_unknowns_bad_enum_and_multi_primary(tmp_path):
    d = _copy_taxonomy(tmp_path)
    p = d / "issue_topic_map.yaml"
    data = yaml.safe_load(p.read_text())
    good = dict(data["mappings"][0])
    bad = dict(good, topic_id="no-such-topic", match="fuzzy")
    dup = dict(good)
    bad_primary = dict(good, topic_id="mvpd-carriage-requirements", primary=True)
    data["mappings"] = [good, bad, dup, bad_primary]
    p.write_text(yaml.safe_dump(data, sort_keys=False))
    errors = validate_issue_topic_map(d, issue_ids={"25-331:I07"})
    joined = "\n".join(errors)
    assert "unknown topic_id" in joined
    assert "invalid match" in joined
    assert "duplicate (issue_id, topic_id)" in joined
    assert "primary mappings (max 1)" in joined


def test_map_validation_unknown_issue_and_uncertified(tmp_path):
    d = _copy_taxonomy(tmp_path)
    p = d / "issue_topic_map.yaml"
    data = yaml.safe_load(p.read_text())
    data["mappings"] = [dict(data["mappings"][0], issue_id="99-999:I01")]
    data["certification_status"] = "draft"
    p.write_text(yaml.safe_dump(data, sort_keys=False))
    errors = validate_issue_topic_map(d, issue_ids={"25-331:I07"}, require_certified=True)
    joined = "\n".join(errors)
    assert "unknown issue_id: 99-999:I01" in joined
    assert "not 'certified'" in joined


def test_topic_coverage_reports_mapped_and_unmapped():
    cov = topic_coverage({"25-331:I07", "25-322:I04", "26-263:I01"})
    assert cov["issues_total"] == 3
    assert cov["issues_mapped"] == 2
    assert cov["issues_unmapped"] == 1
    assert cov["unmapped_issue_ids"] == ["26-263:I01"]
    assert cov["coverage_ratio"] == 2 / 3


def test_loader_rows_and_idempotent_merge_queries(monkeypatch):
    topics = load_topics.load_policy_topics()
    maps = load_topics.load_issue_topic_map()
    t_rows = load_topics.topic_rows(topics)
    m_rows = load_topics.mapping_rows(maps, topics)
    assert len(t_rows) == 4
    assert len(m_rows) == len(maps["mappings"])

    writes = []
    monkeypatch.setattr(load_topics, "run_write",
                        lambda q, **params: writes.append((q, params)) or [])
    load_topics.load_topics(t_rows)
    load_topics.load_topics(t_rows)
    topic_writes = [q for q, _ in writes]
    assert sum("MERGE (t:Topic {topic_id: row.topic_id})" in q for q in topic_writes) == 2
    assert sum("MERGE (p)-[:BROADER_THAN]->(c)" in q for q in topic_writes) == 2

    writes.clear()
    load_topics.load_mappings(m_rows)
    load_topics.load_mappings(m_rows)
    map_writes = [q for q, _ in writes]
    assert sum("MERGE (i)-[r:MAPS_TO_TOPIC]->(t)" in q for q in map_writes) == 2
    assert sum("DELETE r" in q for q in map_writes) == 2
    merge_params = [p for q, p in writes if "MERGE (i)-[r:MAPS_TO_TOPIC]->(t)" in q]
    assert len(merge_params[0]["rows"]) == len(m_rows)


def test_topic_positions_endpoint_groups_issues_and_provenance():
    queries = []

    def fake_q(cypher, **params):
        queries.append((cypher, params))
        if "root:Topic {topic_id:$id}" in cypher:
            return [{
                "topic_id": "affiliate-network-relationship",
                "preferred_label": "Affiliate-Network Relationship",
                "scope_note": "scope",
                "does_not_include": "not this",
                "taxonomy_version": "1.0",
                "descendant_topic_ids": [],
            }]
        if "MATCH (i:Issue)-[m:MAPS_TO_TOPIC]->(t:Topic)" in cypher:
            return [{
                "issue_id": "25-322:I04", "name": "Current state",
                "category": "market", "docket": "25-322",
                "description": "desc", "quote": "verbatim quote",
                "matched_topic_id": "affiliate-network-relationship",
                "matched_topic": "Affiliate-Network Relationship",
                "match": "exact", "primary": True, "confidence": 1.0,
                "rationale": "owner rationale", "review_status": "certified",
                "taxonomy_version": "1.0", "reviewed_by": "eric",
                "reviewed_at": "2026-12-16",
            }]
        if "MATCH (p:Position)-[:ON_ISSUE]->(i:Issue)" in cypher:
            return [{
                "issue_id": "25-322:I04", "position_id": "pos:1",
                "stance": "support", "recommendation": "do X",
                "confidence": 0.9, "submission_id": "S1",
                "date_received": "2026-12-01", "filing_type": "COMMENT",
                "filers": ["Acme"],
            }]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        out = research_api.topic_positions("affiliate-network-relationship")

    assert out["topic"]["topic_id"] == "affiliate-network-relationship"
    assert out["summary"] == {
        "issues": 1, "positions": 1, "dockets": ["25-322"]
    }
    issue = out["issues"][0]
    assert issue["issue_id"] == "25-322:I04"
    assert issue["mappings"][0]["rationale"] == "owner rationale"
    assert issue["positions"][0]["submission_id"] == "S1"
    assert "WHERE t.topic_id IN $topic_ids" in queries[1][0]


def test_obqc_allows_topic_crosswalk_queries():
    from lib.obqc import validate_cypher

    res = validate_cypher(
        "MATCH (t:Topic {topic_id: 'affiliate-network-relationship'}) "
        "MATCH (i:Issue)-[m:MAPS_TO_TOPIC]->(t) "
        "RETURN i.issue_id, m.match, m.rationale"
    )
    assert res["valid"] is True
    assert res["warnings"] == []
    res_dir = validate_cypher(
        "MATCH (parent:Topic)-[:BROADER_THAN]->(child:Topic) RETURN child.topic_id"
    )
    assert res_dir["valid"] is True
    res_bad = validate_cypher(
        "MATCH (t:Topic)-[:MAPS_TO_TOPIC]->(i:Issue) RETURN i"
    )
    assert res_bad["valid"] is False
    assert any(e["code"] == "INVALID_EDGE_DIRECTION" for e in res_bad["errors"])
