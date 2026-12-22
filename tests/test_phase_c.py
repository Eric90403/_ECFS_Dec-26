"""Offline unit tests for Phase C (D77): OBQC Cypher validator, GraphRAG endpoint, radar digest."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib.obqc import validate_cypher
from tools.radar_digest import render_markdown

with patch("lib.secrets.load", return_value=None), \
     patch("neo4j.GraphDatabase.driver", return_value=MagicMock()):
    from load import research_api


def test_obqc_valid_read_only_query():
    res = validate_cypher(
        "MATCH (d:Document)-[:TOUCHES_BAND]->(b:SpectrumBand {band_id: 'uhf-tv-470-608'}) "
        "WHERE d.fcc_doc_type = 'R&O' RETURN d.citation, b.preferred_label LIMIT 10"
    )
    assert res["valid"] is True
    assert res["errors"] == []
    assert res["warnings"] == []

    res_issue = validate_cypher(
        "MATCH (i:Issue {docket: '26-263'}) RETURN i.issue_id, i.source, i.source_doc, i.anchor_ref"
    )
    assert res_issue["valid"] is True
    assert res_issue["warnings"] == []


def test_obqc_blocks_writes_and_archived_namespaces():
    r_write = validate_cypher("MATCH (f:Filer) SET f.canonical_name = 'x' RETURN f")
    assert r_write["valid"] is False
    assert any(e["code"] == "READ_ONLY_VIOLATION" for e in r_write["errors"])

    r_v3 = validate_cypher("MATCH (n:FCCDocGraphV3) RETURN count(n)")
    assert r_v3["valid"] is False
    assert any(e["code"] == "ARCHIVED_NAMESPACE" for e in r_v3["errors"])

    r_fdg = validate_cypher("MATCH (n:FDG3Claim) RETURN count(n)")
    assert r_fdg["valid"] is False
    assert any(e["code"] == "ARCHIVED_NAMESPACE" for e in r_fdg["errors"])

    # Block comment containing CREATE must not trigger READ_ONLY_VIOLATION
    r_cmt = validate_cypher("/* CREATE note */ MATCH (f:Filer) RETURN count(f)")
    assert r_cmt["valid"] is True


def test_obqc_catches_invalid_hop2_in_chained_path():
    res = validate_cypher(
        "MATCH (f:Filing)-[:FILED_BY]->(x:Filer)-[:FILED_IN]->(p:Proceeding) RETURN p"
    )
    assert res["valid"] is False
    assert any(
        e["code"] == "INVALID_EDGE_DIRECTION" and "(:Filing)-[:FILED_IN]->(:Proceeding)" in e["hint"]
        for e in res["errors"]
    )


def test_obqc_catches_unknown_label_reversed_edge_and_bad_property():
    r_lbl = validate_cypher("MATCH (lf:LawFirm) RETURN lf.name")
    assert r_lbl["valid"] is False
    assert any(e["code"] == "UNKNOWN_LABEL" and "kind:'law_firm'" in e["hint"] for e in r_lbl["errors"])

    r_dir = validate_cypher("MATCH (x:Filer)-[:FILED_BY]->(f:Filing) RETURN f.date_filed")
    assert r_dir["valid"] is False
    assert any(e["code"] == "INVALID_EDGE_DIRECTION" and "(:Filing)-[:FILED_BY]->(:Filer)" in e["hint"] for e in r_dir["errors"])
    assert any(w["code"] == "UNKNOWN_PROPERTY" and "date_received" in w["hint"] for w in r_dir["warnings"])


def test_obqc_validates_saved_spectrum_term_filings_query():
    qpath = Path(__file__).resolve().parents[1] / "queries" / "18-spectrum-term-filings.cypher"
    res = validate_cypher(qpath.read_text(encoding="utf-8"))
    assert res["valid"] is True
    assert res["warnings"] == []


def test_obqc_allows_spectrum_mention_edge_and_catches_reverse():
    res = validate_cypher(
        "MATCH (f:Filing)-[r:MENTIONS_SPECTRUM_TERM]->(b:SpectrumBand) "
        "RETURN f.submission_id, r.method, r.matched_text, b.band_id LIMIT 10"
    )
    assert res["valid"] is True
    assert res["warnings"] == []
    bad = validate_cypher(
        "MATCH (b:SpectrumBand)-[:MENTIONS_SPECTRUM_TERM]->(f:Filing) RETURN f"
    )
    assert bad["valid"] is False
    assert any(e["code"] == "INVALID_EDGE_DIRECTION" for e in bad["errors"])


def test_filer_trajectory_requires_distinct_filings_for_stance_shift():
    def fake_q(cypher, **params):
        if "RETURN f.norm_key AS norm_key" in cypher:
            return [{"norm_key": "ACME", "canonical_name": "Acme Inc.", "modern_name": None}]
        if "AS predecessors" in cypher:
            return [{"predecessors": []}]
        return [
            # Same submission_id -> NOT a longitudinal shift
            {"filer": "Acme Inc.", "filer_norm_key": "ACME", "date_submission": "2025-04-28",
             "filing_stage": "COMMENT", "submission_id": "111", "dockets": ["25-110"],
             "issue_id": "25-110:I01", "issue_name": "Issue 1", "stance": "support", "recommendation": None},
            {"filer": "Acme Inc.", "filer_norm_key": "ACME", "date_submission": "2025-04-28",
             "filing_stage": "COMMENT", "submission_id": "111", "dockets": ["25-110"],
             "issue_id": "25-110:I01", "issue_name": "Issue 1", "stance": "conditional", "recommendation": None},
            # Repeated identical mixed stance {support, oppose} across 2 filings -> NOT a shift
            {"filer": "Acme Inc.", "filer_norm_key": "ACME", "date_submission": "2025-04-28",
             "filing_stage": "COMMENT", "submission_id": "333", "dockets": ["25-110"],
             "issue_id": "25-110:I18", "issue_name": "Issue 18", "stance": "support", "recommendation": None},
            {"filer": "Acme Inc.", "filer_norm_key": "ACME", "date_submission": "2025-04-28",
             "filing_stage": "COMMENT", "submission_id": "333", "dockets": ["25-110"],
             "issue_id": "25-110:I18", "issue_name": "Issue 18", "stance": "oppose", "recommendation": None},
            {"filer": "Acme Inc.", "filer_norm_key": "ACME", "date_submission": "2025-05-14",
             "filing_stage": "REPLY", "submission_id": "444", "dockets": ["25-110"],
             "issue_id": "25-110:I18", "issue_name": "Issue 18", "stance": "support", "recommendation": None},
            {"filer": "Acme Inc.", "filer_norm_key": "ACME", "date_submission": "2025-05-14",
             "filing_stage": "REPLY", "submission_id": "444", "dockets": ["25-110"],
             "issue_id": "25-110:I18", "issue_name": "Issue 18", "stance": "oppose", "recommendation": None},
            # Distinct submission_ids with changing stance set -> genuine longitudinal shift
            {"filer": "Acme Inc.", "filer_norm_key": "ACME", "date_submission": "2025-04-28",
             "filing_stage": "COMMENT", "submission_id": "111", "dockets": ["25-110"],
             "issue_id": "25-110:I02", "issue_name": "Issue 2", "stance": "support", "recommendation": None},
            {"filer": "Acme Inc.", "filer_norm_key": "ACME", "date_submission": "2025-09-12",
             "filing_stage": "REPLY", "submission_id": "222", "dockets": ["25-110"],
             "issue_id": "25-110:I02", "issue_name": "Issue 2", "stance": "oppose", "recommendation": None},
        ]

    with patch.object(research_api, "q", side_effect=fake_q):
        out = research_api.filer_trajectory("Acme Inc.")
    assert [s["issue_id"] for s in out["stance_shifts"]] == ["25-110:I02"]


def test_obqc_accepts_loader_written_properties():
    for cypher in (
        "MATCH (p:Position) RETURN p.extracted_at, p.docket, p.recommendation_text",
        "MATCH (a:Argument) RETURN a.docket, a.extracted_at",
        "MATCH (r:Recommendation) RETURN r.docket",
        "MATCH (b:Bureau) RETURN b.name, b.edocs_bureau_code",
    ):
        res = validate_cypher(cypher)
        assert res["valid"] is True, (cypher, res)
        assert not any(w["code"] == "UNKNOWN_PROPERTY" for w in res["warnings"]), (cypher, res)


def test_search_graphrag_hydrates_qdrant_hits_with_neo4j():
    fake_hits = [
        {"id": 42, "score": 0.91, "payload": {"doc_id": "10428207122908", "page": 3, "docket": "25-110", "text": "902-928 MHz PNT"}},
    ]
    fake_ctx = {
        "10428207122908": {
            "kind": "filing",
            "date_submission": "2025-04-28T12:00:00.000Z",
            "filing_type": "COMMENT",
            "filers": [{"norm_key": "NEXTNAV", "name": "NextNav Inc.", "successor": None}],
            "dockets": ["25-110"],
            "rulemakings": [],
            "positions": [{"issue_id": "25-110:I08", "stance": "support"}],
        }
    }
    with patch.object(research_api, "embed_texts", return_value=[[0.1, 0.2]]), \
         patch.object(research_api, "_qdrant_search", return_value=fake_hits), \
         patch.object(research_api, "_rerank_docs", return_value=[{"index": 0, "relevance_score": 0.98}]), \
         patch.object(research_api, "_hydrate_graph_context", return_value=fake_ctx):
        res = research_api.search_graphrag(research_api.GraphRAGRequest(query="902-928 MHz PNT", top_k=5))
    assert res["reranked"] is True
    assert len(res["results"]) == 1
    assert res["results"][0]["graph_context"]["filers"][0]["name"] == "NextNav Inc."


def test_radar_digest_markdown_rendering():
    md = render_markdown({
        "generated_at_utc": "2026-12-13T19:00:00Z",
        "since": "2026-12-06",
        "health": {
            "api": {"ok": True, "nodes": 171947, "error": None},
            "validation": {"ok": True, "passed": 20, "failed": 0, "summary": "VALIDATION PASSED"},
        },
        "policy_drift": [{
            "date": "2026-11-25", "fcc_doc_type": "R&O", "citation": "91 FR 76590",
            "title": "Upper C-Band Auction 115", "amends_2_106": True, "is_priority": True,
            "bands": ["band-upper-cband"], "philosophy_signals": ["Exclusive / Private Licensing"],
            "dockets": ["26-191"],
        }],
        "new_filings": [],
        "stance_shifts": [],
        "coalition_activity": [],
    })
    assert "ECFS Active Regulatory Radar Digest" in md
    assert "**[PRIORITY/NTIA]**" in md
    assert "91 FR 76590" in md


def test_obqc_warns_on_unknown_inline_node_properties():
    bad = validate_cypher(
        "MATCH (p:Proceeding {docket_number: '25-110'})<-[:FILED_IN]-(f:Filing) RETURN count(f)"
    )
    assert bad["valid"] is True
    assert any(w["code"] == "UNKNOWN_PROPERTY" and "docket_number" in w["message"] for w in bad["warnings"])

    good = validate_cypher(
        "MATCH (p:Proceeding {bureau_id: '25-110'})<-[:FILED_IN]-(f:Filing {kind: 'standard'}) RETURN count(f)"
    )
    assert good["valid"] is True
    assert good["warnings"] == []
