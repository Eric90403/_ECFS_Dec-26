"""Regression tests for V2 filing-text chunking (offline, temp corpus)."""
import json
import sys
from pathlib import Path

from tools import chunk_filing_texts as chunker


def test_two_attachment_filing_chunks_both_without_duplicates(tmp_path, monkeypatch):
    docket = "99-999"
    sid = "S1"
    source = tmp_path / "ecfs-filing-text"
    filing_dir = source / docket / sid
    filing_dir.mkdir(parents=True)
    first = "alphaattachment " + "first attachment unique prose words " * 8
    second = "betaattachment " + "second attachment different prose words " * 8
    (filing_dir / "1_first.txt").write_text(first)
    (filing_dir / "2_second.txt").write_text(second)
    manifest = source / docket / "manifest.jsonl"
    manifest.write_text("".join(json.dumps({
        "sid": sid, "n": n, "file_name": f"{n}.pdf", "filer_raw": "Test Filer",
        "type": "COMMENT", "date_received": "2026-01-01", "status": "ok",
    }) + "\n" for n in (1, 2)))
    out = tmp_path / "chunks"
    monkeypatch.setattr(chunker, "TEXT_ROOT", source)
    monkeypatch.setattr(sys, "argv", [
        "chunk_filing_texts.py", docket, "--out", str(out)])

    assert chunker.main() == 0

    chunks = [json.loads(line) for line in
              (out / "chunks.jsonl").read_text().splitlines()]
    texts = [chunk["text"] for chunk in chunks]
    assert any("alphaattachment" in text for text in texts)
    assert any("betaattachment" in text for text in texts)
    assert len(texts) == len(set(texts))


def test_attachment_selection_prefers_manifest_number(tmp_path):
    one = tmp_path / "1_first.txt"
    two = tmp_path / "2_second.txt"
    one.write_text("one")
    two.write_text("two")
    assert chunker.select_attachment([one, two], 2) == two
    assert chunker.select_attachment([one], 9) == one
    assert chunker.select_attachment([one, two], 3) is None


def test_chunk_numbered_preserves_1_indexed_pages():
    raw = (
        "1. First numbered paragraph on page one.\n"
        "2. Second numbered paragraph still on page one.\n"
        "   1\n\f"
        "3. Third numbered paragraph starts on page two.\n"
        "4. Fourth numbered paragraph on page two.\n"
        "\f\n  3\n"
        "5. Fifth numbered paragraph on page three.\n"
        "6. Sixth numbered paragraph on page three.\n"
    )
    body, _ = chunker.clean_body(raw)
    assert chunker.classify(body) == "numbered"
    pieces = chunker.chunk_numbered(body, max_w=300, min_w=150, overlap=0)
    assert [p["para_no"] for p in pieces] == [1, 2, 3, 4, 5, 6]
    assert [p["page"] for p in pieces] == [1, 1, 2, 2, 3, 3]
    assert all(isinstance(p["page"], int) and p["page"] >= 1 for p in pieces)


def test_self_cite_uses_bureau_code_and_falls_back_cleanly():
    assert chunker.self_cite("NAB", "26-263", "COMMENT", "2026-10-19", 3, bureau="MB") == (
        "Comment from NAB, MB Docket No. 26-263 (2026-10-19), p. 3"
    )
    assert chunker.self_cite("NAB", "26-263", "COMMENT", "2026-10-19", None, bureau="") == (
        "Comment from NAB, Docket No. 26-263 (2026-10-19)"
    )


def test_resolve_bureau_code_reads_raw_filings(tmp_path, monkeypatch):
    raw_dir = tmp_path / "ecfs-filings" / "26-263"
    raw_dir.mkdir(parents=True)
    (raw_dir / "2026-12-13.jsonl").write_text(json.dumps({
        "id_submission": "26110070329",
        "proceedings": [{"name": "26-263", "bureau_code": "mb"}],
    }) + "\n")
    monkeypatch.setattr(chunker.config, "RAW_ROOT", tmp_path)
    assert chunker.resolve_bureau_code("26-263") == "MB"
    assert chunker.resolve_bureau_code("00-000") == ""


def test_chunker_dedupes_manifest_rows_by_sid_and_attachment(tmp_path, monkeypatch):
    from lib.manifest import load_ok_manifest_rows

    docket = "26-263"
    sid = "S1"
    source = tmp_path / "ecfs-filing-text"
    filing_dir = source / docket / sid
    filing_dir.mkdir(parents=True)
    (filing_dir / "1_only.txt").write_text("uniqueclause " + "media bureau broadcast text " * 8)
    manifest = source / docket / "manifest.jsonl"
    row_bad = {"sid": sid, "n": "1", "file_name": "1.pdf", "filer_raw": "NAB",
               "type": "COMMENT", "date_received": "2026-10-19", "status": "quarantined"}
    row_ok1 = dict(row_bad, status="ok", ts="2026-10-19T01:00:00Z")
    row_ok2 = dict(row_bad, status="ok", ts="2026-10-19T02:00:00Z")
    row_reverted = {"sid": "S2", "n": "1", "status": "ok"}
    row_reverted_q = {"sid": "S2", "n": "1", "status": "quarantined"}
    manifest.write_text("\n".join(json.dumps(r) for r in (
        row_bad, row_ok1, row_ok2, row_reverted, row_reverted_q
    )) + "\n")
    assert [r["sid"] for r in load_ok_manifest_rows(manifest)] == [sid]

    out = tmp_path / "chunks"
    monkeypatch.setattr(chunker, "TEXT_ROOT", source)
    monkeypatch.setattr(sys, "argv", [
        "chunk_filing_texts.py", docket, "--bureau", "MB", "--out", str(out)])

    assert chunker.main() == 0
    chunks = [json.loads(line) for line in (out / "chunks.jsonl").read_text().splitlines()]
    assert len(chunks) == 1
    assert "MB Docket No. 26-263" in chunks[0]["self_cite"]
