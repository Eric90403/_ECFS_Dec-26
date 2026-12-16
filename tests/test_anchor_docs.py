"""Tests for anchor-document discovery and materialization (D80)."""
from __future__ import annotations

import json
from pathlib import Path

from lib import anchor_docs


def test_discover_petition_plus_public_notice_mode_and_multi_petition(tmp_path):
    raw_dir = tmp_path / "raw" / "ecfs-filings" / "26-263"
    raw_dir.mkdir(parents=True)
    text_dir1 = tmp_path / "raw" / "ecfs-filing-text" / "26-263" / "26110070329"
    text_dir2 = tmp_path / "raw" / "ecfs-filing-text" / "26-263" / "26110071000"
    text_dir1.mkdir(parents=True)
    text_dir2.mkdir(parents=True)
    (text_dir1 / "1_Petition.txt").write_text("Petition 1 body requesting voluntary 5G Broadcast.")
    (text_dir2 / "1_Supplement.txt").write_text("Second petition body requesting experimental rules.")
    records = [
        {
            "id_submission": "26110070329",
            "date_submission": "2026-08-11T12:00:00Z",
            "submissiontype": {"short": "PET RM"},
            "filers": [{"name": "XGN/X1 Mobile/Tyche Media"}],
            "documents": [{"filename": "Petition.pdf", "src": "https://www.fcc.gov/ecfs/document/26110070329/1"}],
        },
        {
            "id_submission": "26110071000",
            "date_submission": "2026-08-20T12:00:00Z",
            "submissiontype": {"short": "PET RM"},
            "filers": [{"name": "Second Petitioner"}],
            "documents": [{"filename": "Supplement.pdf", "src": "https://www.fcc.gov/ecfs/document/26110071000/1"}],
        },
        {
            "id_submission": "10917169218641",
            "date_submission": "2026-09-17T17:00:00Z",
            "delegated_authority_number": "DA-26-1000",
            "submissiontype": {"short": "PUB NOTICE", "flag_public": "N"},
            "filers": [{"name": "Media Bureau"}],
            "documents": [
                {
                    "filename": "DA-26-1000A1.pdf",
                    "src": "https://docs.fcc.gov/public/attachments/DA-26-1000A1.pdf",
                }
            ],
        },
        {
            "id_submission": "26110080014",
            "date_submission": "2026-10-08T12:00:00Z",
            "submissiontype": {"short": "COMMENT"},
            "filers": [{"name": "LPTVBA"}],
        },
    ]
    (raw_dir / "2026-12-13.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")

    plan = anchor_docs.discover_anchors("26-263", raw_root=tmp_path / "raw")
    assert plan["mode"] == "petition_public_notice"
    assert [d["role"] for d in plan["documents"]] == ["public_notice", "petition", "petition"]
    assert plan["documents"][0]["doc_number"] == "DA-26-1000"
    assert plan["documents"][0]["url"] == "https://docs.fcc.gov/public/attachments/DA-26-1000A1.pdf"
    assert [d["sid"] for d in plan["documents"][1:]] == ["26110070329", "26110071000"]


def test_discover_fcc_rulemaking_prefers_nprm_and_supports_ecfs_url_fallback(tmp_path):
    raw_dir = tmp_path / "raw" / "ecfs-filings" / "22-459"
    raw_dir.mkdir(parents=True)
    records = [
        {
            "id_submission": "1",
            "date_submission": "2022-12-22T17:00:00Z",
            "delegated_authority_number": "DA-22-1364",
            "submissiontype": {"short": "PUB NOTICE", "flag_public": "N"},
            "documents": [
                {"filename": "DA-22-1364A1.pdf", "src": "https://docs.fcc.gov/public/attachments/DA-22-1364A1.pdf"}
            ],
        },
        {
            "id_submission": "99999",
            "date_submission": "2025-09-30T17:00:00Z",
            "delegated_authority_number": "FCC-25-64",
            "submissiontype": {"short": "NPRM", "flag_public": "N"},
            "documents": [
                {"filename": "FCC-25-64A1.pdf", "src": "https://www.fcc.gov/ecfs/document/99999/1"}
            ],
        },
    ]
    (raw_dir / "2026-12-13.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")

    plan = anchor_docs.discover_anchors("22-459", raw_root=tmp_path / "raw")
    assert plan["mode"] == "fcc_rulemaking"
    assert len(plan["documents"]) == 1
    assert plan["documents"][0]["role"] == "nprm"
    assert plan["documents"][0]["doc_number"] == "FCC-25-64"
    # D50 plural binary route rewrite
    assert plan["documents"][0]["url"] == "https://www.fcc.gov/ecfs/documents/99999/1"


def test_materialize_anchors_falls_back_to_ocr_on_scanned_pdf(tmp_path, monkeypatch):
    pdf = tmp_path / "scanned_pn.pdf"
    pdf.write_bytes(b"%PDF-1.4 scanned")

    def fake_pdftotext(pdf_path: Path, txt_path: Path) -> None:
        txt_path.write_text("tiny")

    monkeypatch.setattr(anchor_docs, "_run_pdftotext", fake_pdftotext)
    monkeypatch.setattr(
        anchor_docs, "_ocr_fallback",
        lambda p: ("Media Bureau seeks comment on 5G Broadcast proposals. " * 10, 2),
    )

    out_dir = tmp_path / "anchors"
    manifest_path = anchor_docs.materialize_anchors(
        "26-263",
        out_dir=out_dir,
        overrides=[f"public_notice:{pdf}"],
    )
    manifest = json.loads(manifest_path.read_text())
    doc = manifest["documents"][0]
    assert doc["salvage"] == "ocr"
    assert "5G Broadcast proposals" in Path(doc["text_path"]).read_text()


def test_discover_flags_adversarial_petitions_but_not_pet_rm(tmp_path):
    raw_dir = tmp_path / "raw" / "ecfs-filings" / "25-331"
    raw_dir.mkdir(parents=True)
    records = [
        {
            "id_submission": "1001",
            "date_submission": "2025-12-01T17:00:00Z",
            "delegated_authority_number": "DA-25-1000",
            "submissiontype": {"short": "PUB NOTICE", "flag_public": "N"},
            "filers": [{"name": "Media Bureau"}],
            "documents": [{"filename": "DA-25-1000A1.pdf", "src": "https://docs.fcc.gov/public/attachments/DA-25-1000A1.pdf"}],
        },
        {
            "id_submission": "1002",
            "date_submission": "2025-12-31T12:00:00Z",
            "submissiontype": {"short": "PETITION", "description": "PETITION"},
            "filers": [{"name": "DIRECTV, LLC"}],
            "documents": [{"filename": "DIRECTV_Petition_to_Deny.pdf", "src": "https://www.fcc.gov/ecfs/document/1002/1"}],
        },
    ]
    (raw_dir / "2026-12-15.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")
    plan = anchor_docs.discover_anchors("25-331", raw_root=tmp_path / "raw")
    assert plan["mode"] == "petition_public_notice"
    assert plan["has_adversarial_petitions"] is True
    assert plan["documents"][1]["adversarial"] is True
    assert anchor_docs.is_adversarial_petition("PET RM", "PETITION FOR RULEMAKING", filename="Petition_to_Deny_fake.pdf") is False
