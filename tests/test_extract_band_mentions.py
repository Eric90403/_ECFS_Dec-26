"""Offline tests for Phase 3 mention extraction/loading (D88)."""
from __future__ import annotations

from pathlib import Path

from lib.spectrum_match import SpectrumMatcher
from load import load_band_mentions
from tools import extract_band_mentions as ebm


def test_extract_chunk_rows_provenance_and_determinism():
    matcher = SpectrumMatcher()
    chunks = [
        {
            "id": 12, "doc_id": "S1", "docket": "26-54", "page": 4,
            "text": "WCS Block C at 2315-2320 MHz borders the SDARS band (2320-2345 MHz).",
        },
        {
            "id": 13, "doc_id": "S2", "docket": "26-54", "page": 7,
            "text": "Channel 37 (608-614 MHz) is excluded from the 470-608 MHz band.",
        },
    ]
    rows, sids = ebm.extract_chunk_rows(chunks, matcher)
    assert sids == {"S1", "S2"}
    assert {r["term_id"] for r in rows} >= {
        "wcs-c-block-2315-2320", "band-sdars-2320-2345",
        "uhf-tv-470-608", "ch37-608-614",
    }
    assert all(r["submission_id"] in sids for r in rows)
    for row in rows:
        assert row["chunk_id"] in (12, 13)
        assert row["page"] in (4, 7)
        assert row["matched_text"] in row["evidence_span"]
        assert row["method"] in ("numeric_range", "channel_alias", "synonym_alias")
        assert row["confidence"] is not None
        assert row["review_status"] == "heuristic"
        assert row["extractor_version"]
    # Same input -> identical mention IDs
    rows2, _ = ebm.extract_chunk_rows(chunks, matcher)
    assert [r["mention_id"] for r in rows] == [r["mention_id"] for r in rows2]


def test_extract_metadata_rows_uses_metadata_mention_channel():
    matcher = SpectrumMatcher()
    rows = ebm.extract_metadata_rows(
        {"S9": ["Comments on the SDARS Band 2320-2345 MHz"]}, matcher, docket="26-54"
    )
    assert rows
    assert all(r["method"] == "metadata_mention" for r in rows)
    assert all(r["chunk_id"] is None and r["page"] is None for r in rows)
    assert all(r["confidence"] == 0.75 for r in rows)
    assert {r["term_id"] for r in rows} == {"band-sdars-2320-2345"}


def test_processed_dockets_excludes_test_variants(tmp_path):
    for name in ("26-54", "25-110", "25-110-p150-test", "not-a-docket"):
        d = tmp_path / name
        d.mkdir()
        (d / "chunks.jsonl").write_text("", encoding="utf-8")
    assert ebm.processed_dockets(tmp_path) == ["25-110", "26-54"]


def test_raw_metadata_reader_skips_express_and_reads_document_descriptions(tmp_path, monkeypatch):
    raw = tmp_path / "raw" / "ecfs-filings" / "26-54"
    raw.mkdir(parents=True)
    (raw / "2026-12-19.jsonl").write_text(
        '{"id_submission":"S1","express_comment":0,"description":null,'
        '"documents":[{"description":"Comments on SDARS 2320-2345 MHz"}]}\n'
        '{"id_submission":"S2","express_comment":1,"description":"2320-2345 MHz",'
        '"documents":[]}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(ebm.config, "RAW_ROOT", tmp_path / "raw")
    meta = ebm._raw_metadata_for_docket("26-54")
    assert meta == {"S1": ["Comments on SDARS 2320-2345 MHz"]}


def test_loader_upsert_and_scoped_reconcile(monkeypatch):
    writes = []
    monkeypatch.setattr(
        load_band_mentions, "run_write",
        lambda query, **params: writes.append((query, params)) or [],
    )
    rows = [{
        "mention_id": "spec:1", "submission_id": "S1", "docket": "26-54",
        "term_id": "band-sdars-2320-2345", "method": "numeric_range",
        "matched_text": "2320-2345 MHz", "evidence_span": "SDARS 2320-2345 MHz",
        "chunk_id": 1, "page": 2, "confidence": 0.95,
        "review_status": "heuristic", "extractor_version": "spectrum-mention-v1",
    }]
    n = load_band_mentions.load_mention_rows(
        rows, replace_docket="26-54", preserve_method="metadata_mention")
    assert n == 1
    assert len(writes) == 2
    delete_q, delete_p = writes[0]
    assert "DELETE r" in delete_q
    assert "r.docket = $docket" in delete_q
    assert delete_p["docket"] == "26-54"
    assert delete_p["preserve_method"] == "metadata_mention"
    merge_q, merge_p = writes[1]
    assert "MERGE (f)-[r:MENTIONS_SPECTRUM_TERM {mention_id: row.mention_id}]->(b)" in merge_q
    assert "r.docket = row.docket" in merge_q
    assert "r.chunk_id = row.chunk_id" in merge_q
    assert "r.extractor_version = row.extractor_version" in merge_q
    assert merge_p["rows"][0]["mention_id"] == "spec:1"


def test_extract_docket_writes_and_reports(tmp_path, monkeypatch):
    chunk_root = tmp_path / "chunks"
    d = chunk_root / "26-54"
    d.mkdir(parents=True)
    (d / "chunks.jsonl").write_text(
        '{"id":1,"doc_id":"S1","docket":"26-54","page":1,'
        '"text":"SDARS Band 2320-2345 MHz and WCS Block C 2315-2320 MHz."}\n',
        encoding="utf-8",
    )
    rows, sids, stats = ebm.extract_docket(
        "26-54", SpectrumMatcher(), include_metadata=False, chunk_root=chunk_root)
    assert sids == {"S1"}
    assert stats["chunks"] == 1 and stats["mentions"] == len(rows)
    assert {r["term_id"] for r in rows} == {
        "band-sdars-2320-2345", "wcs-c-block-2315-2320",
    }
    out = tmp_path / "out.jsonl"
    ebm.write_rows(rows, out)
    assert len(out.read_text().splitlines()) == len(rows)
