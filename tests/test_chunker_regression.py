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