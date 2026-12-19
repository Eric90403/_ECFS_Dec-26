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
            if "WITH communityId AS c RETURN c" in cypher:
                return FakeResult([{"c": 7}])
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

