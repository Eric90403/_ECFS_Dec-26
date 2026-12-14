"""Tests for multi-attachment fetch continuation and OCR/DOCX salvage (D80)."""
from __future__ import annotations

import json
from pathlib import Path

from fetch import fetch_filing_texts as fft
from tools import docx_salvage, ocr_salvage


def test_fetch_filing_texts_processes_all_attachments_even_when_middle_quarantines(tmp_path, monkeypatch):
    docket, sid = "26-263", "26110086015"
    raw_dir = tmp_path / "raw" / "ecfs-filings" / docket
    raw_dir.mkdir(parents=True)
    (raw_dir / "2026-12-13.jsonl").write_text(json.dumps({
        "id_submission": sid,
        "express_comment": 0,
        "submissiontype": {"short": "NOTICE"},
        "filers": [{"name": "XGN"}],
        "date_received": "2026-11-10",
    }) + "\n")

    text_root = tmp_path / "raw" / "ecfs-filing-text"
    monkeypatch.setattr(fft.config, "RAW_ROOT", tmp_path / "raw")
    monkeypatch.setattr(fft, "TEXT_ROOT", text_root)

    meta_docs = [
        {"file_name": "cover.pdf", "location": f"https://www.fcc.gov/ecfs/document/{sid}/1"},
        {"file_name": "letter.pdf", "location": f"https://www.fcc.gov/ecfs/document/{sid}/2"},
        {"file_name": "slides.pdf", "location": f"https://www.fcc.gov/ecfs/document/{sid}/3"},
    ]
    monkeypatch.setattr(fft, "fetch_json", lambda url: meta_docs)

    saved_calls = []

    def fake_save(url: str, dest: Path):
        saved_calls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if url.endswith("/2"):
            dest.write_bytes(b"PK\x03\x04fake-docx")
        else:
            dest.write_bytes(b"%PDF-1.4 valid pdf")
        return dest

    def fake_pdftotext(pdf: Path, txt: Path):
        txt.write_text(("valid attachment prose " * 20) + pdf.name)
        return 2, None

    monkeypatch.setattr(fft, "save", fake_save)
    monkeypatch.setattr(fft, "pdftotext", fake_pdftotext)
    monkeypatch.setattr("sys.argv", ["fetch_filing_texts.py", docket])

    rc = fft.main()
    assert rc == 2  # quarantined because att 2 failed magic check
    assert len(saved_calls) == 3  # att 3 was NOT skipped after att 2 failed

    manifest_rows = [
        json.loads(line)
        for line in (text_root / docket / "manifest.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert [(r["n"], r["status"]) for r in manifest_rows] == [
        ("1", "ok"),
        ("2", "quarantined"),
        ("3", "ok"),
    ]

    # Re-running fetch skips already-ok att 1 and att 3 without duplicating rows
    pdftotext_calls = []
    monkeypatch.setattr(
        fft, "pdftotext",
        lambda pdf, txt: (pdftotext_calls.append(pdf.name) or fake_pdftotext(pdf, txt)),
    )
    fft.main()
    assert pdftotext_calls == []


def test_ocr_and_docx_salvage_handle_multi_attachment_mixed_quarantines(tmp_path, monkeypatch):
    docket, sid = "26-263", "S_MIXED"
    d = tmp_path / "ecfs-filing-text" / docket
    (d / sid).mkdir(parents=True)
    (d / sid / "1_good.pdf").write_bytes(b"%PDF-1.4 good")
    (d / sid / "1_good.txt").write_text("good text " * 30)
    (d / sid / "2_scanA.pdf").write_bytes(b"%PDF-1.4 scanA")
    (d / sid / "3_scanB.pdf").write_bytes(b"%PDF-1.4 scanB")
    (d / sid / "4_word.pdf").write_bytes(b"PK\x03\x04fake-zip-docx")

    (d / ".state.json").write_text(json.dumps({
        sid: {
            "status": "quarantined",
            "reason": "att 2: FetchError: low-signal text (12 chars); att 4: FetchError: not a PDF (magic check)",
        }
    }))
    (d / "manifest.jsonl").write_text(
        "\n".join(json.dumps(r) for r in [
            {"sid": sid, "n": "1", "status": "ok", "file_name": "good.pdf"},
            {"sid": sid, "n": "2", "status": "quarantined", "file_name": "scanA.pdf",
             "quarantine_reason": "att 2: FetchError: low-signal text (12 chars)"},
            {"sid": sid, "n": "3", "status": "quarantined", "file_name": "scanB.pdf",
             "quarantine_reason": "att 3: FetchError: low-signal text (5 chars)"},
            {"sid": sid, "n": "4", "status": "quarantined", "file_name": "word.pdf",
             "quarantine_reason": "att 4: FetchError: not a PDF (magic check)"},
        ]) + "\n"
    )

    ocr_seen = []
    monkeypatch.setattr(ocr_salvage, "TEXT_ROOT", tmp_path / "ecfs-filing-text")
    monkeypatch.setattr(
        ocr_salvage, "ocr_pdf",
        lambda pdf, dpi, psm: (ocr_seen.append(pdf.name) or ("recovered ocr text " * 25, 2)),
    )
    monkeypatch.setattr("sys.argv", ["ocr_salvage.py", docket])

    assert ocr_salvage.main() == 0
    assert ocr_seen == ["2_scanA.pdf", "3_scanB.pdf"]
    assert (d / sid / "2_scanA.txt").exists()
    assert (d / sid / "3_scanB.txt").exists()

    # Att 4 (magic check) is still quarantined -> sid must stay quarantined until docx_salvage runs
    state_mid = json.loads((d / ".state.json").read_text())
    assert state_mid[sid]["status"] == "quarantined"
    rows_mid = {
        r["n"]: r for r in (json.loads(l) for l in (d / "manifest.jsonl").read_text().splitlines())
    }
    assert rows_mid["2"]["status"] == "ok" and rows_mid["2"]["salvage"] == "ocr"
    assert rows_mid["3"]["status"] == "ok" and rows_mid["3"]["salvage"] == "ocr"
    assert rows_mid["4"]["status"] == "quarantined"

    # Now run docx_salvage -> recovers att 4 and flips sid to done
    monkeypatch.setattr(docx_salvage, "TEXT_ROOT", tmp_path / "ecfs-filing-text")
    monkeypatch.setattr(docx_salvage, "extract_docx_text", lambda p: "recovered word text " * 25)
    monkeypatch.setattr("sys.argv", ["docx_salvage.py", docket])

    assert docx_salvage.main() == 0
    assert "recovered word text" in (d / sid / "4_word.txt").read_text()
    state_final = json.loads((d / ".state.json").read_text())
    assert state_final[sid]["status"] == "done"
    rows_final = {
        r["n"]: r for r in (json.loads(l) for l in (d / "manifest.jsonl").read_text().splitlines())
    }
    assert rows_final["4"]["status"] == "ok" and rows_final["4"]["salvage"] == "docx-pandoc"
