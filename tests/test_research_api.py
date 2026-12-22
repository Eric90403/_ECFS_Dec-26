"""Offline unit tests for load/research_api.py query patterns and GDS cleanup."""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Stub secrets + Neo4j driver so importing research_api never needs pass/Neo4j.
with patch("lib.secrets.load", return_value=None), \
     patch("neo4j.GraphDatabase.driver", return_value=MagicMock()):
    from load import research_api


def test_rulemaking_dossier_counsel_uses_filed_in_and_represented_by():
    queries = []

    def fake_q(cypher, **params):
        queries.append(cypher)
        if "Rulemaking {key:$k}) RETURN" in cypher:
            return [{"key": "rin:3060-AK00", "rin": "3060-AK00", "name": "Test"}]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        research_api.rulemaking_dossier("3060-AK00")

    counsel_q = [c for c in queries if "law_firm" in c][0]
    assert "<-[:FILED_IN]-(:Filing {kind:'standard'})-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'})" in counsel_q
    assert "<-[:REPRESENTED_BY]-(:Filing)<-[:REPRESENTED_BY]-" not in counsel_q


def test_filer_profile_lawfirms_and_no_dead_placeholder():
    queries = []

    def fake_q(cypher, **params):
        queries.append(cypher)
        if "STARTS WITH $nk" in cypher:
            return [{"norm_key": "ACME", "name": "Acme Corp", "kind": None}]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        research_api.filer_profile("Acme Corp")

    assert all("RETURN 0 AS unused" not in c for c in queries)
    lf_q = [c for c in queries if "kind:'law_firm'" in c][0]
    assert "<-[:FILED_BY]-(f:Filing {kind:'standard'})-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'})" in lf_q
    repr_q = [c for c in queries if "lf:Filer)<-[:REPRESENTED_BY]" in c][0]
    assert "-[:FILED_IN]->(p:Proceeding)" in repr_q


def test_coalition_unique_gds_name_drops_on_error_and_fixes_shared_counsel():
    dropped = []
    projected = []

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def run(self, cypher, **params):
            res = MagicMock()
            if "gds.graph.project" in cypher:
                projected.append(params["g"])
            elif "gds.graph.drop" in cypher:
                dropped.append(params["g"])
            elif "gds.louvain.stream" in cypher:
                raise RuntimeError("boom")
            return res

    fake_driver = MagicMock()
    fake_driver.session.return_value = FakeSession()

    with patch.object(research_api, "_d", fake_driver), \
         patch.object(research_api, "q", return_value=[{"ok": 1}]):
        with pytest.raises(RuntimeError, match="boom"):
            research_api.coalition("Microsoft")
        with pytest.raises(RuntimeError, match="boom"):
            research_api.coalition("Microsoft")

    assert len(projected) == 2
    assert projected[0] != projected[1], "concurrent calls must not share a GDS graph name"
    assert dropped == projected, "GDS projection must always be dropped in finally"


def test_coalition_shared_counsel_uses_filed_by_for_clients():
    queries = []

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def __iter__(self):
            for r in self._rows:
                m = MagicMock()
                m.data.return_value = r
                yield m

        def consume(self):
            return None

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def run(self, cypher, **params):
            if "RETURN x.norm_key AS norm_key" in cypher:
                return FakeResult([{"norm_key": "MICROSOFT", "c": 7}])
            return FakeResult([])

    def fake_q(cypher, **params):
        queries.append(cypher)
        if "RETURN 1 AS ok" in cypher:
            return [{"ok": 1}]
        return []

    fake_driver = MagicMock()
    fake_driver.session.return_value = FakeSession()

    with patch.object(research_api, "_d", fake_driver), \
         patch.object(research_api, "q", side_effect=fake_q):
        research_api.coalition("Microsoft")

    sc_q = [c for c in queries if "law_firm" in c][0]
    assert "<-[:FILED_BY]-(:Filing {kind:'standard'})-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'})<-[:REPRESENTED_BY]-(:Filing {kind:'standard'})-[:FILED_BY]->(b:Filer)" in sc_q


def test_spectrum_term_filings_groups_by_docket_and_resolves_descendants():
    calls = []

    def fake_q(cypher, **params):
        calls.append((cypher, params))
        if "MATCH (b:SpectrumBand {band_id:$id})" in cypher:
            return [{
                "term_id": params["id"],
                "preferred_label": "UHF Television Band (470–608 MHz)",
                "level": 2, "term_kind": "band", "block_label": None,
                "parent": "sub-1ghz", "min_mhz": 470.0, "max_mhz": 608.0,
                "status": "certified", "taxonomy_version": "1.1",
            }]
        if "MENTIONS_SPECTRUM_TERM" in cypher:
            base = {
                "filing_type": "COMMENT", "is_staff_upload": 0,
                "description": None, "dockets": ["25-322"], "filers": ["Acme"],
                "source_docket": "25-322", "preferred_label": "T-Band",
                "matched_text": "470-512 MHz", "evidence_span": "quote",
                "confidence": 0.95, "review_status": "heuristic",
                "extractor_version": "spectrum-mention-v1",
            }
            return [
                {**base, "submission_id": "S1", "date_received": "2026-12-01T00:00:00.000Z",
                 "mention_id": "spec:1", "term_id": "uhf-tv-tband-470-512",
                 "method": "numeric_range", "chunk_id": 1, "page": 2},
                {**base, "submission_id": "S1", "date_received": "2026-12-01T00:00:00.000Z",
                 "mention_id": "spec:2", "term_id": "uhf-tv-broadcast-512-608",
                 "method": "numeric_range", "chunk_id": 3, "page": 4},
                {**base, "submission_id": "S2", "date_received": "2026-11-01T00:00:00.000Z",
                 "dockets": ["25-168", "25-322"], "mention_id": "spec:3",
                 "term_id": "uhf-tv-470-608", "method": "synonym_alias",
                 "chunk_id": 5, "page": 6},
            ]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        out = research_api.spectrum_term_filings(
            "uhf-tv-470-608", since="2025-12-19", until="2026-12-19")

    assert out["term"]["term_id"] == "uhf-tv-470-608"
    assert set(out["resolved_term_ids"]) == {
        "uhf-tv-470-608", "uhf-tv-tband-470-512", "uhf-tv-broadcast-512-608",
    }
    mention_call = [c for c in calls if "MENTIONS_SPECTRUM_TERM" in c[0]][0]
    assert set(mention_call[1]["term_ids"]) == set(out["resolved_term_ids"])
    assert mention_call[1]["since"] == "2025-12-19"
    assert mention_call[1]["until"] == "2026-12-19"
    assert mention_call[1]["include_metadata"] is False
    assert out["summary"] == {
        "dockets": 2, "filings": 2, "evidence": 3,
        "methods": {"numeric_range": 2, "synonym_alias": 1},
    }
    by_docket = {d["docket"]: d for d in out["dockets"]}
    assert set(by_docket) == {"25-168", "25-322"}
    assert by_docket["25-322"]["filing_count"] == 2
    assert by_docket["25-168"]["filing_count"] == 1
    s1 = next(f for f in by_docket["25-322"]["filings"] if f["submission_id"] == "S1")
    assert len(s1["evidence"]) == 2
    assert s1["evidence"][0]["evidence_span"] == "quote"
    assert out["coverage"]["express_excluded"] is True
    assert out["coverage"]["metadata_included"] is False


def test_spectrum_term_filings_validation_errors_and_metadata_flag():
    calls = []

    def fake_q(cypher, **params):
        calls.append(params)
        if "MATCH (b:SpectrumBand {band_id:$id})" in cypher:
            return [{"term_id": params["id"], "preferred_label": "SDARS"}]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        with pytest.raises(HTTPException) as exc:
            research_api.spectrum_term_filings("no-such-term")
        assert exc.value.status_code == 404
        with pytest.raises(HTTPException) as exc:
            research_api.spectrum_term_filings("band-sdars-2320-2345", since="2026-99-99")
        assert exc.value.status_code == 400
        with pytest.raises(HTTPException) as exc:
            research_api.spectrum_term_filings(
                "band-sdars-2320-2345", since="2026-12-19", until="2026-01-01")
        assert exc.value.status_code == 400
        out = research_api.spectrum_term_filings(
            "band-sdars-2320-2345", include_metadata=True)
    assert out["filters"]["include_metadata"] is True
    assert out["summary"] == {"dockets": 0, "filings": 0, "evidence": 0, "methods": {}}
    assert calls[-1]["include_metadata"] is True


def test_band_trajectory_expands_level3_descendants():
    queries = []

    def fake_q(cypher, **params):
        queries.append(cypher)
        if "MATCH (b:SpectrumBand {band_id:$id})" in cypher:
            return [{"band_id": "sub-1ghz", "preferred_label": "Sub-1 GHz", "level": 1}]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        research_api.band_trajectory("sub-1ghz")

    assert sum("BROADER_THAN*1..2" in c for c in queries) == 2
    assert all("-[:BROADER_THAN]->(child:SpectrumBand)" not in c for c in queries)


def test_filer_positions_is_member_everywhere():
    queries = []

    def fake_q(cypher, **params):
        queries.append(cypher)
        if "MATCH (x:Filer {norm_key:$nk}) RETURN x.norm_key AS norm_key" in cypher:
            return [{"norm_key": "ACME"}]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        out = research_api.filer_positions("Acme")

    assert out["filer"] == "ACME"
    positions_q = next(c for c in queries if "TAKES_POSITION" in c)
    assert "SUCCEEDED_BY*1..3" in positions_q
    assert "JOINT_MEMBER" in positions_q
    assert "RETURN DISTINCT" in positions_q


def test_graphrag_request_and_search_validate_collection():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        research_api.GraphRAGRequest(query="test", collection="../bad")
    with pytest.raises(ValueError):
        research_api._qdrant_search("../bad", [0.1], 1)


def test_coalition_rejects_out_of_range_community_size():
    with pytest.raises(HTTPException) as exc:
        research_api.coalition("Microsoft", community_size=0)
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        research_api.coalition("Microsoft", community_size=501)
    assert exc.value.status_code == 422


def test_issue_landscape_exposes_composite_anchor_provenance():
    queries = []

    def fake_q(cypher, **params):
        queries.append(cypher)
        if "MATCH (i:Issue {issue_id:$id})" in cypher:
            return [{
                "issue_id": "26-263:I01",
                "name": "5G Broadcast LPTV",
                "category": "broadcast",
                "description": "Allow LPTV 5G Broadcast",
                "docket": "26-263",
                "noi_para": None,
                "source": "petition_proposal",
                "source_doc": "sid:26110070329",
                "anchor_ref": "Petition p. 4",
                "quote": "Verbatim quote.",
            }]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        out = research_api.issue_landscape("26-263:I01")

    assert "i.source_doc AS source_doc" in queries[0]
    assert "i.anchor_ref AS anchor_ref" in queries[0]
    assert out["issue"]["source_doc"] == "sid:26110070329"


def test_topic_census_and_anchor_offline(tmp_path):
    enr = tmp_path / "enrichment" / "25-110"
    enr.mkdir(parents=True)
    (enr / "noi.txt").write_text(
        "Notice of Inquiry FCC 25-20\n25. BPS uses ATSC 3.0 broadcast signals.\n",
        encoding="utf-8",
    )
    fake_pts = [
        {
            "id": 101,
            "payload": {
                "doc_id": "10428212620125",
                "date_received": "2025-04-28T12:00:00Z",
                "filer": "National Association of Broadcasters",
                "type": "COMMENT",
                "page": 5,
                "text": "BPS operates on ATSC 3.0 broadcast channels across 54 to 608 MHz.",
            },
        },
        {
            "id": 102,
            "payload": {
                "doc_id": "999",
                "date_received": "2025-04-29T12:00:00Z",
                "filer": "RFID Assoc",
                "type": "COMMENT",
                "page": 2,
                "text": "UHF RFID tags operate in 902-928 MHz.",
            },
        },
    ]

    def fake_q(cypher, **params):
        if "MATCH (p:Proceeding {bureau_id:$b})" in cypher and "RETURN p.bureau_id" in cypher:
            return [{"bureau_id": "25-110", "title": "PNT NOI"}]
        if "RETURN issues, count(DISTINCT p)" in cypher:
            return [{"issues": 38, "positions": 3825}]
        if "MATCH (p:Position {docket:$d})-[:ON_ISSUE]->" in cypher:
            return [{
                "pid": "pos1", "stance": "support", "rec": "Support BPS",
                "issue_id": "25-110:I01", "issue_name": "PNT technologies",
                "anchor_ref": "¶25", "sid": "10428212620125",
                "filer": "NAB", "claim": "BPS uses ATSC 3.0", "quote": "BPS operates",
            }]
        return []

    req = research_api.TopicCensusRequest(
        terms=["BPS", "ATSC 3.0"],
        literal_checks=["570-608", "54 to 608"],
    )
    with patch.object(research_api, "q", side_effect=fake_q), \
         patch.object(research_api, "_qdrant_scroll_all", return_value=fake_pts), \
         patch.object(research_api.config, "DATA_ROOT", tmp_path):
        out = research_api.docket_topic_census("25-110", req)
        anc = research_api.docket_anchor("25-110", query="BPS")

    assert out["corpus_stats"]["total_chunks"] == 2
    lit_map = {x["literal"]: x for x in out["literal_checks"]}
    assert lit_map["570-608"]["qdrant_chunks"] == 0
    assert lit_map["570-608"]["anchor_hits"] == 0
    assert lit_map["54 to 608"]["qdrant_chunks"] == 1
    assert out["matched_filings_total"] == 1
    assert out["v2_positions"]["matched_positions"] == 1
    assert anc["anchor_file"] == "noi.txt"
    assert len(anc["query_hits"]) == 1


def test_topic_census_matched_filings_total_reports_uncapped_count(tmp_path):
    """Regression: matched_filings_total must report total matched filings before max_filings cap."""
    fake_pts = [
        {
            "id": i,
            "payload": {
                "doc_id": f"sid_{i}",
                "date_received": f"2025-05-{i + 1:02d}T12:00:00Z",
                "filer": f"Filer {i}",
                "type": "COMMENT",
                "page": 1,
                "text": "5G Broadcast deployment test.",
            },
        }
        for i in range(5)
    ]

    def fake_q(cypher, **params):
        if "MATCH (p:Proceeding {bureau_id:$b})" in cypher and "RETURN p.bureau_id" in cypher:
            return [{"bureau_id": "26-263", "title": "5G Broadcast"}]
        if "RETURN issues, count(DISTINCT p)" in cypher:
            return [{"issues": 23, "positions": 325}]
        return []

    req = research_api.TopicCensusRequest(terms=["5G Broadcast"], max_filings=2)
    with patch.object(research_api, "q", side_effect=fake_q), \
         patch.object(research_api, "_qdrant_scroll_all", return_value=fake_pts), \
         patch.object(research_api.config, "DATA_ROOT", tmp_path):
        out = research_api.docket_topic_census("26-263", req)

    assert len(out["matched_filings"]) == 2
    assert out["matched_filings_total"] == 5


def test_docket_filter_on_filer_and_spectrum_routes():
    seen: list[tuple[str, dict]] = []

    def fake_q(cypher, **params):
        seen.append((cypher, params))
        if "RETURN x.norm_key AS norm_key" in cypher:
            return [{"norm_key": "NAB"}]
        if "RETURN f.norm_key AS norm_key" in cypher:
            return [{"norm_key": "NAB", "canonical_name": "NAB", "modern_name": None}]
        if "AS predecessors" in cypher:
            return [{"predecessors": []}]
        if "MATCH (b:SpectrumBand {band_id:$id})" in cypher:
            return [{"term_id": "uhf-tv-470-608", "preferred_label": "UHF TV"}]
        if "MENTIONS_SPECTRUM_TERM" in cypher:
            return [{
                "submission_id": "sid1",
                "filing_type": "COMMENT",
                "date_received": "2025-05-01T00:00:00Z",
                "is_staff_upload": 0,
                "description": "",
                "dockets": ["02-6", "26-263"],
                "filers": ["NAB"],
                "mention_id": "m1",
                "source_docket": "26-263",
                "term_id": "uhf-tv-470-608",
                "preferred_label": "UHF TV",
                "method": "synonym_alias",
                "matched_text": "UHF TV",
                "evidence_span": "UHF TV",
                "chunk_id": 1,
                "page": 1,
                "confidence": 0.9,
                "review_status": "heuristic",
                "extractor_version": "1",
            }]
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        pos_out = research_api.filer_positions("NAB", docket="25-110")
        traj_out = research_api.filer_trajectory("NAB", docket="25-110")
        spec_out = research_api.spectrum_term_filings("uhf-tv-470-608", docket="26-263")

    assert pos_out["docket"] == "25-110"
    assert traj_out["docket"] == "25-110"
    assert spec_out["filters"]["docket"] == "26-263"
    assert [g["docket"] for g in spec_out["dockets"]] == ["26-263"]
    assert any(p.get("docket") == "25-110" for _, p in seen)
    assert any(p.get("docket") == "26-263" for _, p in seen)

    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        research_api.filer_positions("NAB", docket="bad docket!")
    assert exc.value.status_code == 400


