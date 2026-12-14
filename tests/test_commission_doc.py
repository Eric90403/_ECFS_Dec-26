"""Tests for FCC Commission/Bureau document detection vs. party filings (D80)."""
from __future__ import annotations

import json

from fetch import fetch_filing_texts as fft
from lib.normalize import is_commission_document
from load import load_bureaus, load_truth_spine


def test_da_public_notice_with_staff_zero_is_commission_doc():
    rec = {
        "id_submission": "10917169218641",
        "is_staff_upload": 0,
        "id_edocs": 425150,
        "delegated_authority_number": "DA-26-1000",
        "submissiontype": {"short": "PUB NOTICE", "flag_public": "N"},
        "filers": [{"name": "Media Bureau"}],
        "documents": [
            {
                "filename": "DA-26-1000A1.pdf",
                "src": "https://docs.fcc.gov/public/attachments/DA-26-1000A1.pdf",
            }
        ],
    }
    assert is_commission_document(rec) is True


def test_party_petition_for_rulemaking_is_not_commission_doc():
    rec = {
        "id_submission": "26110070329",
        "is_staff_upload": None,
        "id_edocs": None,
        "delegated_authority_number": None,
        "submissiontype": {"short": "PET RM", "abbreviation": "PU"},
        "filers": [{"name": "XGN/X1 Mobile/Tyche Media"}],
        "documents": [
            {
                "filename": "Petition.pdf",
                "src": "https://www.fcc.gov/ecfs/document/26110070329/1",
            }
        ],
    }
    assert is_commission_document(rec) is False


def test_historical_party_filing_with_id_edocs_is_not_commission_doc():
    rec = {
        "id_submission": "6018248452",
        "is_staff_upload": 0,
        "id_edocs": 999999,
        "delegated_authority_number": None,
        "submissiontype": {"short": "COMMENT", "flag_public": "Y"},
        "filers": [{"name": "Roger Doering"}],
        "documents": [
            {
                "filename": "comment.pdf",
                "src": "https://www.fcc.gov/ecfs/document/6018248452/1",
            }
        ],
    }
    assert is_commission_document(rec) is False


def test_rips_bare_da_guards_party_filings_while_catching_rips_orders():
    party_comment = {
        "id_submission": "108618",
        "is_staff_upload": 0,
        "delegated_authority_number": "88-288",
        "submissiontype": {"short": "COMMENT", "description": "COMMENT"},
        "filers": [{"name": "A-VISION"}],
        "documents": [{"src": "https://www.fcc.gov/ecfs/document/108618/1"}],
    }
    party_pet_review = {
        "id_submission": "127025",
        "is_staff_upload": 0,
        "delegated_authority_number": "93-456",
        "submissiontype": {"short": "PET REVIEW", "description": "PETITION FOR REVIEW"},
        "filers": [{"name": "TIME WARNER ENTERTAIN"}],
        "documents": [{"src": "https://www.fcc.gov/ecfs/document/127025/1"}],
    }
    rips_nprm = {
        "id_submission": "122600",
        "is_staff_upload": 0,
        "delegated_authority_number": "91-337",
        "submissiontype": {"short": "NPRM", "description": "NOTICE OF PROPOSED RULEMAKING"},
        "filers": [{"name": "POLICY AND RULES DIVISION"}],
        "documents": [],
    }
    assert is_commission_document(party_comment) is False
    assert is_commission_document(party_pet_review) is False
    assert is_commission_document(rips_nprm) is True


def test_standard_sids_skips_commission_documents(tmp_path, monkeypatch):
    raw_dir = tmp_path / "ecfs-filings" / "26-263"
    raw_dir.mkdir(parents=True)
    rows = [
        {
            "id_submission": "26110070329",
            "express_comment": 0,
            "submissiontype": {"short": "PET RM"},
            "filers": [{"name": "XGN/X1 Mobile/Tyche Media"}],
            "documents": [{"src": "https://www.fcc.gov/ecfs/document/26110070329/1"}],
        },
        {
            "id_submission": "10917169218641",
            "express_comment": 0,
            "is_staff_upload": 0,
            "delegated_authority_number": "DA-26-1000",
            "submissiontype": {"short": "PUB NOTICE", "flag_public": "N"},
            "filers": [{"name": "Media Bureau"}],
            "documents": [
                {"src": "https://docs.fcc.gov/public/attachments/DA-26-1000A1.pdf"}
            ],
        },
    ]
    (raw_dir / "2026-12-13.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n"
    )
    monkeypatch.setattr(fft.config, "RAW_ROOT", tmp_path)
    got = fft.standard_sids("26-263")
    assert [g["sid"] for g in got] == ["26110070329"]


def test_load_bureaus_and_staff_docs_support_docket_filter(tmp_path, monkeypatch):
    d263 = tmp_path / "ecfs-filings" / "26-263"
    dother = tmp_path / "ecfs-filings" / "25-110"
    d263.mkdir(parents=True)
    dother.mkdir(parents=True)
    pn_rec = {
        "id_submission": "10917169218641",
        "is_staff_upload": 0,
        "id_edocs": 425150,
        "delegated_authority_number": "DA-26-1000",
        "date_disseminated": "2026-09-17T17:00:00Z",
        "submissiontype": {"short": "PUB NOTICE", "flag_public": "N"},
        "proceedings": [{"name": "26-263", "bureau_code": "MB", "bureau_name": "Media Bureau"}],
        "bureaus": [{"code": "MB", "name": "Media Bureau", "edocs_bureau_code": "MB"}],
        "documents": [
            {
                "filename": "DA-26-1000A1.pdf",
                "src": "https://docs.fcc.gov/public/attachments/DA-26-1000A1.pdf",
            }
        ],
    }
    other_rec = {
        "id_submission": "9999",
        "is_staff_upload": 1,
        "id_edocs": 111111,
        "delegated_authority_number": "FCC-25-20",
        "submissiontype": {"short": "NOI", "flag_public": "N"},
        "proceedings": [{"name": "25-110", "bureau_code": "WT"}],
        "bureaus": [{"code": "WT"}],
        "documents": [{"filename": "FCC-25-20A1.pdf"}],
    }
    (d263 / "2026-12-13.jsonl").write_text(json.dumps(pn_rec) + "\n")
    (dother / "2026-12-13.jsonl").write_text(json.dumps(other_rec) + "\n")

    monkeypatch.setattr(load_bureaus.config, "RAW_ROOT", tmp_path)
    bureaus, docket_bureau, filing_bureaus = load_bureaus.scan_raw(docket_filter="26-263")
    assert set(bureaus) == {"MB"}
    assert docket_bureau == {"26-263": "MB"}
    assert filing_bureaus == {"10917169218641": ["MB"]}

    monkeypatch.setattr(load_truth_spine.config, "RAW_ROOT", tmp_path)
    staff_rows = load_truth_spine.collect_staff_doc_rows(docket_filter="26-263")
    assert len(staff_rows) == 1
    assert staff_rows[0]["key"] == "edocs:425150"
    assert staff_rows[0]["doc_number"] == "DA-26-1000"


def test_extract_docket_entries_backfills_proceeding_title_and_created():
    from load.load_filings import extract_docket_entries

    rec = {
        "proceedings": [
            {
                "name": "25-168",
                "description": "HC2 Broadcasting Holdings INC.",
                "description_display": "HC2 Broadcasting Holdings INC.",
                "created_date": "2025-05-01T18:29:32.000Z",
            },
            {"name": "26-263", "description": "5G Broadcast Television"},
            {"name": "25-168", "description": ""},
        ]
    }
    got = extract_docket_entries(rec)
    assert [d["bureau_id"] for d in got] == ["25-168", "26-263"]
    assert got[0]["title"] == "HC2 Broadcasting Holdings INC."
    assert got[0]["date_created"] == "2025-05-01T18:29:32.000Z"

