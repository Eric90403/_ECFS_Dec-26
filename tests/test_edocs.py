"""Offline unit & regression tests for FCC EDOCS / Bureau RSS ingestion (D91, Issue #16).

Covers:
  - doc_number normalization & canonical document_key rules
  - RSS 2.0 XML parsing (split title/description, bureau hint)
  - Daily Digest HTML parsing (main + Addenda, multi-docket `(Dkt No ...)`, holiday shell rejection)
  - EDOCS search-result cards (`file-search`, `doc-search`) & `/edoc/<guid>` full pages
  - Deterministic `.txt` ULS file-number extraction (header/para-1 vs discussion footnotes + WTB tabular PN)
  - Verbatim ordering-clause / query / file-number excerpt extraction
  - Offline cache replay & SHA-256 tamper detection + bare-PCS band guard
  - Non-destructive Neo4j MERGE deduplication (`DA-24-776`, `FCC-25-20`) & docket-less `DA-25-535`
  - Read-only Research API `/documents/edocs` & `/documents/edocs/{doc_number}` + path-traversal guard
  - OBQC `ISSUED_BY` + new `Document` properties
  - Radar Digest Section 6 rendering
  - Fetcher D31 exit code `2` on transient Akamai denial & holiday-shell skip
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fetch import fetch_edocs
from lib import fetch as fetch_mod
from lib.edocs import (
    bureau_neo4j_spec,
    document_key_for,
    extract_edocs_excerpt,
    extract_file_numbers_from_txt,
    is_substantive_edocs_record,
    is_valid_daily_digest_html,
    map_edocs_doc_type,
    normalize_bureau_code,
    normalize_doc_number,
    parse_daily_digest_html,
    parse_edoc_full_page_html,
    parse_edocs_search_html,
    parse_rss_xml,
    sha256_bytes,
)
from lib.fetch import AkamaiDenied, FetchError
from lib.obqc import validate_cypher
from load import load_agency_signals, load_edocs, load_truth_spine
from tools.radar_digest import render_markdown

with patch("lib.secrets.load", return_value=None), \
     patch("neo4j.GraphDatabase.driver", return_value=MagicMock()):
    from load import research_api


SAMPLE_RSS_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>FCC Recent Releases for Wireless Telecommunications Bureau</title>
  <pubDate>Sat, 26 Dec 2026 20:40:32 GMT</pubDate>
  <item>
    <title>Wireless Telecommunications Bureau Assignment of License Authorization Applications, Transfer of Control of Licensee Applications, De Facto Transfer Lease Applications and Spectrum Manager Lease Notifications, Designated Entity Reportable Eligibility</title>
    <description>Event Applications, And Designated Entity Annual Reports Action</description>
    <link>https://www.fcc.gov/edoc/428575</link>
    <guid isPermaLink="false">428575</guid>
  </item>
  <item>
    <title>Wireless Telecommunications Bureau Site-By-Site Action</title>
    <description>.</description>
    <link>https://www.fcc.gov/edoc/428564</link>
    <guid isPermaLink="false">428564</guid>
  </item>
</channel></rss>
"""

SAMPLE_DAILY_DIGEST_HTML = """
<hr><head><table><tbody>
  <tr><td><font size="10"><strong>Daily Digest</strong></font></td></tr>
  <tr><td><strong>Vol. 44 No. 117</strong></td><td><strong>June 23, 2025</strong></td></tr>
</tbody></table></head>
<center><b>THE FOLLOWING ITEMS ARE DATED AND RELEASED TODAY:</b></center>
<center><b> PUBLIC NOTICES </b></center>
<p>Report No: 19674. Released: 2025-07-02. WIRELESS TELECOMMUNICATIONS BUREAU ASSIGNMENT OF LICENSE AUTHORIZATION APPLICATIONS, TRANSFER OF CONTROL OF LICENSEE APPLICATIONS, DESIGNATED ENTITY REPORTABLE ELIGIBILITY. Event Applications, And Designated Entity Annual Reports Action. WTB. <a href="https://docs.fcc.gov/public/attachments/DOC-412634A1.pdf">DOC-412634A1.pdf</a> <a href="https://docs.fcc.gov/public/attachments/DOC-412634A1.txt">DOC-412634A1.txt</a></p>
<p>Released: 2025-06-23. EXTENSION OF DEADLINES FALLING ON DEC. 24 FEDERAL HOLIDAY. (DA No. 26-1380). OGC. <a href="https://docs.fcc.gov/public/attachments/DA-26-1380A1.txt">DA-26-1380A1.txt</a></p>
<center><b> STATEMENT </b></center>
<p>GOMEZ ON PARAMOUNT PAYOUT. by Statement. OMR OCAG. <a href="https://docs.fcc.gov/public/attachments/DOC-412662A1.txt">DOC-412662A1.txt</a></p>
<center><b>ADDENDA:  THE FOLLOWING ITEMS, RELEASED JUNE 20, 2025, DID NOT APPEAR IN DIGEST NO. 116:</b></center>
<center><b> PUBLIC NOTICES </b></center>
<p>Released: 2025-06-20. SPACE BUREAU ACCEPTS FOR FILING AST &amp; SCIENCE, LLC MODIFICATION APPLICATION. (DA No. 25-532). (Dkt No 25-201 23-65). SB. Action by: Space Bureau. <a href="https://docs.fcc.gov/public/attachments/DA-25-532A1.txt">DA-25-532A1.txt</a></p>
<center><b> TEXTS </b></center>
<p>APPLICATION OF TELESAURUS HOLDINGS GB LLC AND PROGENY LMS, LLC . Granted Amended Application for Consent to Assign from Telesaurus to Progeny. Action by: Chief, Mobility Division, Wireless Telecommunications Bureau. Adopted: 2025-06-20 by MO&amp;O. (DA No. 25-535). WTB. <a href="https://docs.fcc.gov/public/attachments/DA-25-535A1.pdf">DA-25-535A1.pdf</a> <a href="https://docs.fcc.gov/public/attachments/DA-25-535A1.txt">DA-25-535A1.txt</a></p>
"""

SAMPLE_HOLIDAY_SHELL_HTML = """<!DOCTYPE html>
<html lang="en"><head><title>Page Not Found | Federal Communications Commission</title></head>
<body><h1 class="display-4"><span>Page Not Found</span></h1></body></html>
"""

SAMPLE_FILE_SEARCH_HTML = """
<article class="node edoc edoc--search-result">
  <div class="edoc-title"><div><a href="/document/granted-amended-assignment-active-m-lms-telesaurus-progeny">Granted Amended Assignment</a></div></div>
  <div class="edoc-date">Friday, June 20, 2025</div>
  <div class="collapse edoc-content"><div class="container">
    <div class="row mb-2"><div class="col-12"><span>Full Title:</span> Application of Telesaurus Holdings GB LLC and Progeny LMS, LLC </div></div>
    <div class="row mb-2">
      <div class="col-6"><span>Doc Type:</span><div class="field-tags"><span>Memorandum Opinion and Order</span></div></div>
      <div class="col-6"><span>Bureau(s):</span><div class="field-tags"><span>Wireless Telecommunications</span></div></div>
    </div>
    <div class="row mb-2"><div class="col-6"><span>Released:</span><time datetime="2025-06-20T12:00:00Z">06/20/2025</time></div></div>
    <div class="row mb-2"><div class="col-6"><span>Adopted Date:</span><time datetime="2025-06-20T12:00:00Z">06/20/2025</time></div></div>
    <div class="row mb-2"><div class="col-6"><span>DA/FCC #:</span> DA-25-535 </div><div class="col-6"><span>Report #:</span></div></div>
    <div class="row mb-2"><div class="col-6"><span>File #:</span> 0011022019 </div><div class="col-6"><span>Docket/RM:</span></div></div>
    <div class="row mb-2"><div class="col-12"><span>Description:</span> Granted Amended Application for Consent to Assign from Telesaurus to Progeny </div></div>
    <div class="row mb-2"><div class="col-12"><span>FCC Record Citation:</span> 40 FCC Rcd 4170 (5) </div></div>
  </div></div>
  <div class="edoc-attachments">
    <a href="https://docs.fcc.gov/public/attachments/DA-25-535A1.pdf">DA-25-535A1.pdf</a>
    <a href="https://docs.fcc.gov/public/attachments/DA-25-535A1.txt">DA-25-535A1.txt</a>
  </div>
</article>
"""

SAMPLE_EDOC_FULL_PAGE_HTML = """
<article class="node edoc edoc--full">
  <ul>
    <li><div class="edoc__full-title"><div class="field__item">In the Matter of Lumen Technologies, Inc.</div></div></li>
    <li><div class="edoc__doctype"><div class="field__item">Forfeiture Order</div></div></li>
    <li><div class="edoc__field-bureau-office-category"><div class="field__item">Enforcement</div></div></li>
    <li><div class="edoc__short-desc"><div class="field__item">FCC imposes a penalty of $867,000.</div></div></li>
    <li><div class="edoc__id"><div class="field__item">FCC-26-96</div></div></li>
    <li><div class="edoc__release-dt"><div class="field__item"><time datetime="2026-12-23T12:00:00Z">Dec 23, 2026</time></div></div></li>
    <li><div class="edoc__adopted-dt"><div class="field__item"><time datetime="2026-12-22T12:00:00Z">Dec 22, 2026</time></div></div></li>
  </ul>
  <a href="https://docs.fcc.gov/public/attachments/FCC-26-96A1.pdf">pdf</a>
  <a href="https://docs.fcc.gov/public/attachments/FCC-26-96A1.txt">txt</a>
</article>
"""

SAMPLE_DA_25_535_TXT = """\tFederal Communications Commission\tDA 25-535

Before the
FEDERAL COMMUNICATIONS COMMISSION
WASHINGTON, D.C. 20554

In the Matter of
Application of Telesaurus Holdings GB LLC and Progeny LMS, LLC
ULS File No. 0011022019
MEMORANDUM OPINION AND ORDER

Adopted: June 20, 2025\tReleased: June 20, 2025

I. INTRODUCTION
1. We grant the amended assignment application, ULS File No. 0011022019, and dismiss in part PCS Partners, L.P.'s Petition to Deny.
II. BACKGROUND
2. Prior proceeding background.
III. DISCUSSION
9. Historical note: Skybridge Petition for Reconsideration, ULS File No. 0007441599 (2017) is not addressed here.
V. ORDERING CLAUSES
16. Accordingly, IT IS ORDERED that the amended application for consent to assignment from Telesaurus to Progeny IS GRANTED.
17. IT IS FURTHER ORDERED that section 90.353(d) IS WAIVED.

FEDERAL COMMUNICATIONS COMMISSION
Roger S. Noel
Chief, Mobility Division
"""

SAMPLE_WTB_PN_TXT = """                       PUBLIC NOTICE
       Report Number: 19674                               Date of Report: 07/02/2025
                              Wireless Telecommunications Bureau
         Assignment of License Authorization Applications Action

PurposeFile Number        Parties                                    Action Date  Action

   AM    0011022019      Assignor:    Telesaurus Holdings GB LLC     06/23/2025    C
                         Assignee:    Progeny LMS, LLC

 Full Assignment
         Call Sign or Lead Call Sign: WPOJ876

   TC    0011033549      Licensee:    United States Steel Corp       06/25/2025    M
"""


def test_normalize_doc_number_and_document_key():
    assert normalize_doc_number("DA 25-535") == "DA-25-535"
    assert normalize_doc_number("da-25-535A1.pdf") == "DA-25-535"
    assert normalize_doc_number("https://docs.fcc.gov/public/attachments/FCC-25-20A2.txt") == "FCC-25-20"
    assert normalize_doc_number("DOC-412634A1.txt") == "DOC-412634"
    assert normalize_doc_number("bad-doc-123") is None
    assert normalize_doc_number("") is None

    assert document_key_for("DA-25-535") == "fcc:DA-25-535"
    assert document_key_for("FCC-25-20") == "fcc:FCC-25-20"
    assert document_key_for("DOC-412634") == "edocs:412634"
    assert normalize_bureau_code("Wireless Telecommunications") == "WTB"
    assert normalize_bureau_code("Engineering & Technology") == "OET"
    assert normalize_bureau_code("WCB") == "WCB"
    assert normalize_bureau_code("OCAG") is None


def test_parse_rss_xml_joins_split_title_and_bureau_hint():
    items = parse_rss_xml(SAMPLE_RSS_XML, bureau_hint="WTB")
    assert len(items) == 2
    assert items[0]["edocs_id"] == "428575"
    assert items[0]["bureaus"] == ["WTB"]
    assert "Annual Reports Action" in items[0]["title"]
    assert items[1]["edocs_id"] == "428564"
    assert items[1]["title"] == "Wireless Telecommunications Bureau Site-By-Site Action"


def test_parse_daily_digest_html_main_addenda_and_holiday_shell():
    assert is_valid_daily_digest_html(SAMPLE_DAILY_DIGEST_HTML) is True
    assert is_valid_daily_digest_html(SAMPLE_HOLIDAY_SHELL_HTML) is False
    assert parse_daily_digest_html(SAMPLE_HOLIDAY_SHELL_HTML) == []

    recs = {r["doc_number"]: r for r in parse_daily_digest_html(SAMPLE_DAILY_DIGEST_HTML)}
    assert set(recs) == {"DOC-412634", "DA-26-1380", "DOC-412662", "DA-25-532", "DA-25-535"}

    # DA-25-535 in Addenda: released 2025-06-20, digest 2025-06-23, WTB, zero fabricated dockets
    da = recs["DA-25-535"]
    assert da["is_addenda"] is True
    assert da["adopted_date"] == "2025-06-20"
    assert da["released_date"] == "2025-06-20"
    assert da["digest_date"] == "2025-06-23"
    assert da["bureaus"] == ["WTB"]
    assert da["doc_type_raw"] == "MO&O"
    assert da["fcc_doc_type"] == "MO&O / Recon"
    assert da["dockets"] == []
    assert is_substantive_edocs_record(da) is True

    # Explicit multi-docket (Dkt No 25-201 23-65)
    sb = recs["DA-25-532"]
    assert sb["dockets"] == ["25-201", "23-65"]
    assert sb["bureaus"] == ["SB"]

    # WTB Transaction Actions PN Report No. 19674
    pn = recs["DOC-412634"]
    assert pn["report_number"] == "19674"
    assert pn["bureaus"] == ["WTB"]
    assert pn["dockets"] == []
    assert is_substantive_edocs_record(pn) is True

    # Abbreviation in ALL-CAPS title preserved ("DEC. 24")
    assert recs["DA-26-1380"]["title"] == "EXTENSION OF DEADLINES FALLING ON DEC. 24 FEDERAL HOLIDAY"
    assert recs["DA-26-1380"]["bureaus"] == ["OGC"]

    # Statement with commissioner office code maps cleanly to OMR and is non-substantive
    assert recs["DOC-412662"]["bureaus"] == ["OMR"]
    assert recs["DOC-412662"]["title"] == "GOMEZ ON PARAMOUNT PAYOUT"
    assert is_substantive_edocs_record(recs["DOC-412662"]) is False


def test_parse_edocs_search_and_full_page_html():
    fs = parse_edocs_search_html(SAMPLE_FILE_SEARCH_HTML, query_file_number="0011022019")
    assert len(fs) == 1
    r = fs[0]
    assert r["doc_number"] == "DA-25-535"
    assert r["bureaus"] == ["WTB"]
    assert r["adopted_date"] == "2025-06-20"
    assert r["released_date"] == "2025-06-20"
    assert r["file_numbers"] == ["0011022019"]
    assert r["dockets"] == []
    assert r["citation"] == "40 FCC Rcd 4170 (5)"
    assert r["fcc_doc_type"] == "MO&O / Recon"

    full = parse_edoc_full_page_html(SAMPLE_EDOC_FULL_PAGE_HTML, guid="428593")
    assert full is not None
    assert full["doc_number"] == "FCC-26-96"
    assert full["edocs_id"] == "428593"
    assert full["bureaus"] == ["EB"]
    assert full["adopted_date"] == "2026-12-22"
    assert full["released_date"] == "2026-12-23"
    assert full["doc_type_raw"] == "Forfeiture Order"
    assert full["fcc_doc_type"] == "R&O"


def test_extract_file_numbers_and_excerpts_from_txt():
    # Header/para-1 extracts 0011022019 while ignoring 0007441599 in III. DISCUSSION
    assert extract_file_numbers_from_txt(SAMPLE_DA_25_535_TXT) == ["0011022019"]
    # Tabular WTB PN extracts both AM and TC rows
    assert extract_file_numbers_from_txt(SAMPLE_WTB_PN_TXT) == ["0011022019", "0011033549"]

    # Ordering clause excerpt for MO&O
    ex = extract_edocs_excerpt(SAMPLE_DA_25_535_TXT, file_number="0011022019")
    assert "V. ORDERING CLAUSES" in ex
    assert "IT IS ORDERED" in ex
    assert "IS GRANTED" in ex

    # File-number block excerpt for tabular WTB PN
    pn_ex = extract_edocs_excerpt(SAMPLE_WTB_PN_TXT, file_number="0011022019")
    assert "0011022019" in pn_ex
    assert "Progeny LMS, LLC" in pn_ex

    # Query-centered excerpt
    q_ex = extract_edocs_excerpt(SAMPLE_DA_25_535_TXT, query="section 90.353(d)")
    assert "90.353(d)" in q_ex


def test_collect_edocs_records_offline_merges_and_guards_sha256_and_pcs(tmp_path: Path):
    raw = tmp_path / "edocs"
    (raw / "daily-digest").mkdir(parents=True)
    (raw / "file-search").mkdir(parents=True)
    (raw / "attachments").mkdir(parents=True)

    (raw / "daily-digest" / "2025-06-23.html").write_text(SAMPLE_DAILY_DIGEST_HTML, encoding="utf-8")
    (raw / "file-search" / "0011022019.html").write_text(SAMPLE_FILE_SEARCH_HTML, encoding="utf-8")
    txt_bytes = SAMPLE_DA_25_535_TXT.encode("utf-8")
    pdf_bytes = b"%PDF-1.7\nfake pdf body\n"
    (raw / "attachments" / "DA-25-535A1.txt").write_bytes(txt_bytes)
    (raw / "attachments" / "DA-25-535A1.pdf").write_bytes(pdf_bytes)
    manifest = {
        "DA-25-535A1.txt": {"sha256": sha256_bytes(txt_bytes), "bytes": len(txt_bytes)},
        "DA-25-535A1.pdf": {"sha256": sha256_bytes(pdf_bytes), "bytes": len(pdf_bytes)},
    }
    (raw / "attachments" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    recs = {r["doc_number"]: r for r in load_edocs.collect_edocs_records(raw_root=raw)}
    da = recs["DA-25-535"]
    assert da["digest_date"] == "2025-06-23"
    assert da["released_date"] == "2025-06-20"
    assert da["adopted_date"] == "2025-06-20"
    assert da["citation"] == "40 FCC Rcd 4170 (5)"
    assert da["file_numbers"] == ["0011022019"]
    assert da["dockets"] == []
    assert da["attachment_sha256"] == sha256_bytes(txt_bytes)
    assert da["local_txt_path"] and da["local_pdf_path"]
    # "PCS Partners, L.P." must NOT false-tag band-pcs!
    assert all(b["band_id"] != "band-pcs" for b in da["band_matches"])

    # Corrupt manifest triggers loud ValueError (Principle 5)
    manifest["DA-25-535A1.txt"]["sha256"] = "0" * 64
    (raw / "attachments" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_edocs.collect_edocs_records(raw_root=raw)


def test_load_edocs_dedupes_existing_ecfs_docs_and_creates_docketless():
    captured_runs: list[tuple[str, dict]] = []

    class FakeTx:
        def run(self, cypher, **params):
            captured_runs.append((cypher, params))
            return MagicMock()

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute_write(self, fn):
            return fn(FakeTx())

    fake_driver = MagicMock()
    fake_driver.session.return_value = FakeSession()

    records = [
        {
            "document_key": "fcc:DA-24-776",
            "doc_number": "DA-24-776",
            "edocs_id": None,
            "title": "WTB and OET Seek Comment",
            "synopsis": None,
            "doc_type_raw": "Public Notice",
            "fcc_doc_type": "PN",
            "fcc_doc_type_id": "fcc-pn",
            "fcc_doc_type_rule": "edocs-pn",
            "adopted_date": None,
            "released_date": "2024-08-06",
            "digest_date": None,
            "bureaus": ["OET", "WTB"],
            "dockets": ["24-240"],
            "file_numbers": [],
            "report_number": None,
            "citation": "39 FCC Rcd 8695 (10)",
            "url": "https://www.fcc.gov/document/da-24-776",
            "pdf_url": "https://docs.fcc.gov/public/attachments/DA-24-776A1.pdf",
            "txt_url": "https://docs.fcc.gov/public/attachments/DA-24-776A1.txt",
            "local_txt_path": None,
            "local_pdf_path": None,
            "attachment_sha256": None,
            "band_matches": [],
        },
        {
            "document_key": "fcc:DA-25-535",
            "doc_number": "DA-25-535",
            "edocs_id": None,
            "title": "Application of Telesaurus Holdings GB LLC and Progeny LMS, LLC",
            "synopsis": "Granted Amended Application",
            "doc_type_raw": "MO&O",
            "fcc_doc_type": "MO&O / Recon",
            "fcc_doc_type_id": "fcc-moo-recon",
            "fcc_doc_type_rule": "edocs-moo-recon",
            "adopted_date": "2025-06-20",
            "released_date": "2025-06-20",
            "digest_date": "2025-06-23",
            "bureaus": ["WTB"],
            "dockets": [],
            "file_numbers": ["0011022019"],
            "report_number": None,
            "citation": "40 FCC Rcd 4170 (5)",
            "url": "https://www.fcc.gov/document/da-25-535",
            "pdf_url": "https://docs.fcc.gov/public/attachments/DA-25-535A1.pdf",
            "txt_url": "https://docs.fcc.gov/public/attachments/DA-25-535A1.txt",
            "local_txt_path": None,
            "local_pdf_path": None,
            "attachment_sha256": None,
            "band_matches": [],
        },
    ]

    existing_by_dn = {"DA-24-776": "edocs:404505"}
    existing_by_key = {"edocs:404505": "edocs:404505"}

    with patch.object(load_edocs, "driver", return_value=fake_driver), \
         patch.object(load_edocs, "_fetch_existing_doc_map", return_value=(existing_by_dn, existing_by_key)):
        stats = load_edocs.load_edocs_records(records)

    assert stats["enriched"] == 1
    assert stats["created"] == 1
    assert stats["issued_by"] == 3  # DA-24-776 -> OET, WTB; DA-25-535 -> WTB
    assert stats["in_proceeding"] == 1  # ONLY 24-240; zero fabricated proceeding for DA-25-535!

    doc_merge_params = next(p for c, p in captured_runs if "MERGE (d:Document {document_key: row.target_key})" in c)
    keys_by_dn = {r["doc_number"]: r["target_key"] for r in doc_merge_params["rows"]}
    assert keys_by_dn["DA-24-776"] == "edocs:404505"  # enriched existing ECFS node in place!
    assert keys_by_dn["DA-25-535"] == "fcc:DA-25-535"


def test_research_api_edocs_routes_and_path_traversal_guard(tmp_path: Path):
    att_dir = tmp_path / "edocs" / "attachments"
    att_dir.mkdir(parents=True)
    safe_txt = att_dir / "DA-25-535A1.txt"
    safe_txt.write_text(SAMPLE_DA_25_535_TXT, encoding="utf-8")

    # Outside file for path traversal test
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET", encoding="utf-8")
    escape_link = att_dir / "escape.txt"
    escape_link.symlink_to(secret)

    fake_row = {
        "document_key": "fcc:DA-25-535",
        "doc_number": "DA-25-535",
        "doc_source": "edocs",
        "doc_type": "MO&O",
        "fcc_doc_type": "MO&O / Recon",
        "adopted_date": "2025-06-20",
        "released_date": "2025-06-20",
        "digest_date": "2025-06-23",
        "date": "2025-06-20",
        "file_numbers": ["0011022019"],
        "report_number": None,
        "citation": "40 FCC Rcd 4170 (5)",
        "title": "Application of Telesaurus Holdings GB LLC and Progeny LMS, LLC",
        "synopsis": "Granted Amended Application",
        "url": "https://www.fcc.gov/document/da-25-535",
        "pdf_url": "https://docs.fcc.gov/public/attachments/DA-25-535A1.pdf",
        "txt_url": "https://docs.fcc.gov/public/attachments/DA-25-535A1.txt",
        "local_txt_path": str(safe_txt),
        "attachment_sha256": sha256_bytes(SAMPLE_DA_25_535_TXT.encode("utf-8")),
        "bureaus": ["WTB"],
        "dockets": [],
        "spectrum_bands": [],
    }

    with patch.object(research_api.config, "RAW_ROOT", tmp_path):
        # Path guard blocks direct traversal and symlink escape
        assert research_api._read_edocs_excerpt(str(secret)) is None
        assert research_api._read_edocs_excerpt(str(escape_link)) is None
        assert "IT IS ORDERED" in (research_api._read_edocs_excerpt(str(safe_txt)) or "")

        with patch.object(research_api, "q", return_value=[fake_row]):
            res = research_api.search_edocs_documents(file_number="0011022019", include_excerpt=True)
            assert res["count"] == 1
            doc = res["documents"][0]
            assert doc["doc_number"] == "DA-25-535"
            assert doc["bureaus"] == ["WTB"]
            assert doc["dockets"] == []
            assert "IT IS ORDERED" in doc["excerpt"]

            single = research_api.get_edocs_document("DA 25-535", include_excerpt=True)
            assert single["doc_number"] == "DA-25-535"
            assert "IT IS ORDERED" in single["excerpt"]

        # Validation errors & 404
        with pytest.raises(HTTPException) as e400:
            research_api.search_edocs_documents(file_number="not-digits")
        assert e400.value.status_code == 400
        with pytest.raises(HTTPException) as e400_dt:
            research_api.search_edocs_documents(since="2025-12-01", until="2025-01-01")
        assert e400_dt.value.status_code == 400
        with pytest.raises(HTTPException) as e422:
            research_api.search_edocs_documents(limit=500)
        assert e422.value.status_code == 422
        with patch.object(research_api, "q", return_value=[]):
            with pytest.raises(HTTPException) as e404:
                research_api.get_edocs_document("DA-99-99999")
            assert e404.value.status_code == 404


def test_obqc_accepts_issued_by_and_edocs_properties_and_catches_reverse():
    good = validate_cypher(
        "MATCH (d:Document {doc_source: 'edocs'})-[:ISSUED_BY]->(b:Bureau) "
        "RETURN d.doc_number, d.adopted_date, d.released_date, d.digest_date, "
        "d.file_numbers, d.report_number, d.pdf_url, d.txt_url, d.attachment_sha256, "
        "d.edocs_enriched, b.edocs_bureau_code LIMIT 10"
    )
    assert good["valid"] is True
    assert good["errors"] == []
    assert good["warnings"] == []

    bad = validate_cypher("MATCH (b:Bureau)-[:ISSUED_BY]->(d:Document) RETURN d")
    assert bad["valid"] is False
    assert any(e["code"] == "INVALID_EDGE_DIRECTION" for e in bad["errors"])


def test_radar_digest_renders_edocs_bureau_actions_section():
    md = render_markdown({
        "generated_at_utc": "2026-12-26T12:00:00Z",
        "since": "2026-12-19",
        "health": {
            "api": {"ok": True, "nodes": 239567, "error": None},
            "validation": {"ok": True, "passed": 24, "failed": 0, "summary": "VALIDATION PASSED"},
        },
        "policy_drift": [],
        "priority_filings": [],
        "new_filings": [],
        "stance_shifts": [],
        "coalition_activity": [],
        "edocs_bureau_actions": [{
            "released_date": "2025-06-20",
            "doc_number": "DA-25-535",
            "doc_type": "MO&O",
            "fcc_doc_type": "MO&O / Recon",
            "report_number": None,
            "title": "Application of Telesaurus Holdings GB LLC and Progeny LMS, LLC",
            "synopsis": "Granted Amended Application",
            "file_numbers": ["0011022019"],
            "bureaus": ["WTB"],
        }],
    })
    assert "Docket-Less Bureau Actions (EDOCS Daily Digest — WTB / SB / OET / AU)" in md
    assert "DA-25-535" in md
    assert "0011022019" in md


def test_fetch_edocs_transient_exit_2_and_holiday_shell_skip(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(fetch_edocs.config, "RAW_ROOT", tmp_path)

    # 1. Holiday shell does not write a corrupt .html file
    with patch.object(
        fetch_edocs,
        "fetch_with_headers",
        return_value=(SAMPLE_HOLIDAY_SHELL_HTML.encode("utf-8"), {}),
    ):
        rc = fetch_edocs.main(["--digest-date", "2026-12-25"])
    assert rc == 0
    assert not (tmp_path / "edocs" / "daily-digest" / "2026-12-25.html").exists()

    # 2. Transient AkamaiDenied returns exit code 2 (D31 doctrine)
    with patch.object(
        fetch_edocs,
        "fetch_with_headers",
        side_effect=AkamaiDenied("Akamai denied", status=403, url="https://www.fcc.gov/edocs"),
    ):
        rc2 = fetch_edocs.main(["--digest-date", "2025-06-23"])
    assert rc2 == 2


# ---------------------------------------------------------------------------
# PR #17 Review Regression Tests (all 18 findings pinned)
# ---------------------------------------------------------------------------


SAMPLE_GROUPED_NEWS_RELEASE_428542_HTML = """
<article class="node edoc edoc--full">
  <div class="edoc-detail container"><div class="row">
    <div class="col-md-8">
      <ul>
        <li><div class="edoc__full-title d-flex"><div class="field__item">FCC Announces Fast-Track Spectrum Licensing for Recurring Public Events</div></div></li>
        <li><div class="edoc__doctype d-flex"><div class="field__items"><div class="field__item">News Release</div></div></div></li>
        <li><div class="edoc__field-bureau-office-category d-flex"><div class="field__items">
          <div class="field__item">Office of Chairman Carr</div>
          <div class="field__item">Engineering &amp; Technology</div>
          <div class="field__item">Media Relations</div>
        </div></div></li>
      </ul>
      <div class="documents"><div class="edoc">
        <div class="edoc__attachment"><div class="field__item">
          <a href="https://docs.fcc.gov/public/attachments/DOC-428542A1.pdf">pdf</a>
          <a href="https://docs.fcc.gov/public/attachments/DOC-428542A1.txt">txt</a>
        </div></div>
        <div class="edoc__grouped-documents"><div class="field__item">
          <article class="node edoc edoc--primary-document">
            <div class="edoc__attachment"><div class="field__item">
              <a href="https://docs.fcc.gov/public/attachments/DA-26-1365A1.pdf">pdf</a>
              <a href="https://docs.fcc.gov/public/attachments/DA-26-1365A1.txt">txt</a>
            </div></div>
          </article>
        </div></div>
      </div></div>
    </div>
    <div class="col-md-4"><div class="box-shadow"><ul>
      <li><div class="edoc__release-dt d-flex"><div class="field__item"><time datetime="2026-12-22T12:00:00Z">Dec 22, 2026</time></div></div></li>
    </ul></div></div>
  </div></div>
</article>
"""


def test_parse_edoc_full_page_nested_grouped_article_and_rcd_links():
    # Regression for Critical #1: nested <article> inside edoc__grouped-documents must NOT
    # truncate the Document Dates sidebar or let related DA-26-1365 hijack DOC-428542.
    rec = parse_edoc_full_page_html(SAMPLE_GROUPED_NEWS_RELEASE_428542_HTML, guid="428542")
    assert rec is not None
    assert rec["doc_number"] == "DOC-428542"
    assert rec["document_key"] == "edocs:428542"
    assert rec["doc_type_raw"] == "News Release"
    assert rec["fcc_doc_type"] == "Admin Notice"
    assert rec["released_date"] == "2026-12-22"
    assert rec["bureaus"] == ["OET", "OMR"]
    assert rec["pdf_url"] == "https://docs.fcc.gov/public/attachments/DOC-428542A1.pdf"
    assert rec["txt_url"] == "https://docs.fcc.gov/public/attachments/DOC-428542A1.txt"

    # Regression for edoc__fcc-record-citation vs edoc__fcc-record-link & _Rcd.pdf
    rcd_html = """
    <article class="node edoc edoc--full">
      <ul>
        <li><div class="edoc__full-title"><div class="field__item">Auction 903 Tutorial</div></div></li>
        <li><div class="edoc__doctype"><div class="field__item">Public Notice</div></div></li>
        <li><div class="edoc__field-bureau-office-category"><div class="field__item">Auctions</div></div></li>
        <li><div class="edoc__id"><div class="field__item">DA-18-253</div></div></li>
        <li><div class="edoc__fcc-record-citation"><div class="field__item">33 FCC Rcd 2270 (3)</div></div></li>
        <li><div class="edoc__fcc-record-link"><div class="field__item"><a href="https://docs.fcc.gov/public/attachments/DA-18-253A1_Rcd.pdf">DA-18-253A1_Rcd.pdf</a></div></div></li>
        <li><div class="edoc__release-dt"><div class="field__item"><time datetime="2018-03-15T12:00:00Z">Mar 15, 2018</time></div></div></li>
      </ul>
      <div class="edoc__attachment">
        <a href="https://docs.fcc.gov/public/attachments/DA-18-253A1.pdf">pdf</a>
        <a href="https://docs.fcc.gov/public/attachments/DA-18-253A1.txt">txt</a>
      </div>
    </article>
    """
    rcd_rec = parse_edoc_full_page_html(rcd_html, guid="349722")
    assert rcd_rec is not None
    assert rcd_rec["citation"] == "33 FCC Rcd 2270 (3)"
    assert rcd_rec["pdf_url"] == "https://docs.fcc.gov/public/attachments/DA-18-253A1.pdf"


def test_bureau_mapping_canonical_cg_osec_and_strict_doc_number_and_sunshine_guard():
    # High #5: canonical ECFS Bureau codes CG and OSEC
    assert bureau_neo4j_spec("CGB") == ("CG", "Consumer and Governmental Affairs Bureau", "CGB")
    assert bureau_neo4j_spec("CG") == ("CG", "Consumer and Governmental Affairs Bureau", "CGB")
    assert bureau_neo4j_spec("OS") == ("OSEC", "Office of the Secretary", "OS")

    # Medium #7: *_Rcd.pdf normalization + strict DA/FCC/DOC regex
    assert normalize_doc_number("DA-18-253A1_Rcd.pdf") == "DA-18-253"
    assert normalize_doc_number("https://docs.fcc.gov/public/attachments/DA-18-253A1_Rcd.pdf?v=1") == "DA-18-253"
    assert normalize_doc_number("DA-12345") is None
    assert normalize_doc_number("DOC-25-535") is None

    # Medium #7: title Sunshine guard must NOT override substantive Orders/NPRMs
    assert map_edocs_doc_type(
        "Report and Order",
        title="Report and Order Implementing Technological Advisory Committee Recommendations",
    )[0] == "R&O"
    assert map_edocs_doc_type(
        "NPRM",
        title="NPRM on Open Meeting Procedural Rules",
    )[0] == "NPRM"
    assert map_edocs_doc_type(
        "Public Notice",
        title="Technological Advisory Committee Meeting Notice",
    )[0] == "Sunshine"


def test_daily_digest_last_bureau_section_reset_and_bare_adopted():
    html = """
    <head><table><tr><td><strong>Daily Digest</strong></td><td><strong>June 24, 2025</strong></td></tr></table></head>
    <center><b>THE FOLLOWING ITEMS ARE DATED AND RELEASED TODAY:</b></center>
    <center><b> STATEMENT </b></center>
    <p>TEST STATEMENT. by Statement. OMR. <a href="https://docs.fcc.gov/public/attachments/DOC-999001A1.txt">t</a></p>
    <center><b>ADDENDA: THE FOLLOWING ITEMS, RELEASED JUNE 23, 2025, DID NOT APPEAR IN DIGEST NO. 117:</b></center>
    <p>MATTER OF ACME. FCC. Adopted: 2025-06-23. (DA No. 25-900). WTB. <a href="https://docs.fcc.gov/public/attachments/DA-25-900A1.txt">t</a></p>
    """
    recs = {r["doc_number"]: r for r in parse_daily_digest_html(html)}
    da = recs["DA-25-900"]
    # Section reset on ADDENDA -> NOT inherited as STATEMENT
    assert da["section"] == ""
    assert da["doc_type_raw"] == "Order"
    assert da["fcc_doc_type"] == "R&O"
    # Last bureau token (. WTB.) wins over earlier . FCC.
    assert da["bureaus"] == ["WTB"]
    # Bare Adopted: YYYY-MM-DD. extracted cleanly
    assert da["adopted_date"] == "2025-06-23"
    assert "Adopted:" not in da["title"]


def test_fetch_with_headers_guards_curl_rc_degrade_and_epoch_reset(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(fetch_mod, "_pace", lambda: None)
    monkeypatch.setattr(fetch_mod.time, "sleep", lambda s: sleeps.append(s))

    # 1. Truncated curl transfer (rc=18 even with 200 status) must NOT return partial bytes
    class TruncProc:
        returncode = 18
        stdout = b"partial body\n200"
        stderr = b"HTTP/2 200\r\n"

    monkeypatch.setattr(fetch_mod.subprocess, "run", lambda *a, **kw: TruncProc())
    with pytest.raises(FetchError, match="exit code 18"):
        fetch_mod.fetch_with_headers("https://docs.fcc.gov/public/attachments/DA-25-535A1.txt", retries=2, backoff=0.01)

    # 2. Normal document mentioning "Failed to get filing" does NOT trigger ECFS degrade retry
    class DocProc:
        returncode = 0
        stdout = b"Notice discussing ECFS 'Failed to get filing' behavior.\n200"
        stderr = b"HTTP/2 200\r\n"

    monkeypatch.setattr(fetch_mod.subprocess, "run", lambda *a, **kw: DocProc())
    body, _ = fetch_mod.fetch_with_headers("https://docs.fcc.gov/public/attachments/DOC-1A1.txt", retries=2)
    assert "Failed to get filing" in body

    # 3. Epoch x-ratelimit-reset computes delta from time.time()
    sleeps.clear()
    monkeypatch.setattr(fetch_mod.time, "time", lambda: 1_800_000_000.0)
    fetch_mod._honor_ratelimit({"x-ratelimit-remaining": "1", "x-ratelimit-reset": "1800000007"})
    assert sleeps and abs(sleeps[0] - 7.0) < 0.01


def test_fetch_edocs_cache_guards_rss_priority_and_hard_error_exit_code(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(fetch_edocs.config, "RAW_ROOT", tmp_path)

    # 1. HTML error shell >512 bytes rejected unconditionally for .txt
    big_html = b"<!DOCTYPE html>\n<html><head>" + (b"<!-- pad -->" * 80) + b"<title>Page Not Found</title></head></html>"
    assert fetch_edocs._validate_attachment_bytes("DOC-1A1.txt", big_html) is False

    # 2. Soft-200 invalid doc-page and 0-result search page are NOT cached
    fetcher = fetch_edocs.EdocsFetcher(raw_root=tmp_path / "edocs", retries=1)
    with patch.object(fetch_edocs, "fetch_with_headers", return_value=(b"<html><body>Maintenance</body></html>", {})):
        assert fetcher.fetch_doc_page("428599") is None
        assert not (tmp_path / "edocs" / "doc-pages" / "428599.html").exists()
        assert fetcher.fetch_file_number("0011022019") == []
        assert not (tmp_path / "edocs" / "file-search" / "0011022019.html").exists()

    # 3. RSS title/synopsis split: synopsis stays out of raw_title so Lumen Technologies dedups cleanly
    lumen_rss = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><item>
      <title>In the Matter of Lumen Technologies, Inc.</title>
      <description>FCC imposes a penalty of $867,000 against Lumen Technologies, Inc.</description>
      <link>https://www.fcc.gov/edoc/428593</link>
      <guid isPermaLink="false">428593</guid>
    </item></channel></rss>"""
    parsed_lumen = parse_rss_xml(lumen_rss, bureau_hint="EB")
    assert parsed_lumen[0]["title"] == "In the Matter of Lumen Technologies, Inc."
    assert parsed_lumen[0]["synopsis"] == "FCC imposes a penalty of $867,000 against Lumen Technologies, Inc."

    # 4. Core hard error returns exit code 1 even when cached digests exist on disk
    dd_dir = tmp_path / "edocs" / "daily-digest"
    dd_dir.mkdir(parents=True, exist_ok=True)
    (dd_dir / "2025-06-23.html").write_text(SAMPLE_DAILY_DIGEST_HTML, encoding="utf-8")
    with patch.object(
        fetch_edocs,
        "fetch_with_headers",
        side_effect=FetchError("HTTP 404", status=404, url="https://www.fcc.gov/edocs/daily-digest/2025/06/24"),
    ):
        rc = fetch_edocs.main(["--digest-date", "2025-06-23", "--digest-date", "2025-06-24"])
    assert rc == 1


def test_load_edocs_two_pass_workspace_dedup_date_precedence_and_no_bands_guard():
    # Critical #2: explicit doc_number node MUST win over fcc:<doc> WORKSPACE_DOC node regardless of order
    fake_existing = [
        {"k": "fcc:FCC-14-50", "dn": None},
        {"k": "edocs:327379", "dn": "FCC-14-50"},
    ]
    with patch.object(load_edocs, "run", return_value=fake_existing):
        by_dn, by_k = load_edocs._fetch_existing_doc_map()
    assert by_dn["FCC-14-50"] == "edocs:327379"
    assert "fcc:FCC-14-50" in by_k

    # High #3: authoritative edocs_search released_date overrides daily_digest fallback
    base = {
        "source_kind": "daily_digest", "title": "TEST", "doc_type_raw": "Order",
        "released_date": "2025-06-23", "digest_date": "2025-06-23", "bureaus": ["WTB"],
        "dockets": [], "file_numbers": [],
    }
    incoming = {
        "source_kind": "edocs_search", "title": "Test Title", "doc_type_raw": "MO&O",
        "released_date": "2025-06-20", "adopted_date": "2025-06-20", "bureaus": ["WTB"],
        "dockets": [], "file_numbers": ["0011022019"],
    }
    merged = load_edocs._merge_record(base, incoming)
    assert merged["released_date"] == "2025-06-20"
    assert merged["digest_date"] == "2025-06-23"

    # High #4: --no-bands (match_bands=False) must NOT delete existing TOUCHES_BAND edges
    cyphers: list[str] = []

    class FakeTx:
        def run(self, cypher, **params):
            cyphers.append(cypher)
            return MagicMock()

    class FakeSession:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute_write(self, fn): return fn(FakeTx())

    fake_driver = MagicMock()
    fake_driver.session.return_value = FakeSession()
    sample_rec = {
        "document_key": "fcc:DA-25-535", "doc_number": "DA-25-535", "edocs_id": None,
        "title": "Test", "synopsis": None, "doc_type_raw": "MO&O",
        "fcc_doc_type": "MO&O / Recon", "fcc_doc_type_id": "fcc-moo-recon",
        "fcc_doc_type_rule": "edocs-moo-recon", "adopted_date": "2025-06-20",
        "released_date": "2025-06-20", "digest_date": "2025-06-23", "bureaus": ["WTB"],
        "dockets": [], "file_numbers": ["0011022019"], "report_number": None,
        "citation": None, "url": None, "pdf_url": None, "txt_url": None,
        "local_txt_path": None, "local_pdf_path": None, "attachment_sha256": None,
        "band_matches": [],
    }
    with patch.object(load_edocs, "driver", return_value=fake_driver), \
         patch.object(load_edocs, "_fetch_existing_doc_map", return_value=({}, {})):
        load_edocs.load_edocs_records([sample_rec], match_bands=False)
    assert all("TOUCHES_BAND" not in c for c in cyphers)

    # High #4: load_agency_signals.clear_heuristic_signals() scopes to doc_source='fr' and non-edocs_*
    sig_cyphers: list[str] = []

    class SigTx:
        def run(self, cypher, **params):
            sig_cyphers.append(cypher)
            m = MagicMock()
            m.single.return_value = {"c": 0}
            return m

    class SigSession:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute_write(self, fn): return fn(SigTx())

    sig_driver = MagicMock()
    sig_driver.session.return_value = SigSession()
    with patch.object(load_agency_signals, "driver", return_value=sig_driver):
        load_agency_signals.clear_heuristic_signals()
    assert any("doc_source:'fr'" in c and "STARTS WITH 'edocs_'" in c for c in sig_cyphers)


def test_load_truth_spine_coexists_with_edocs_without_duplicates_or_clobber():
    # Critical #2: weekly load_staff_docs() must target existing fcc:DA-26-1365 instead of
    # spawning a duplicate edocs:428510, and preserve edocs_enriched fields.
    captured: list[tuple[str, dict]] = []

    class FakeTx:
        def run(self, cypher, **params):
            captured.append((cypher, params))
            return MagicMock()

    class FakeSession:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute_write(self, fn): return fn(FakeTx())

    fake_driver = MagicMock()
    fake_driver.session.return_value = FakeSession()
    staff_rows = [{
        "key": "edocs:428510",
        "edocs_id": "428510",
        "title": "DA-26-1365A1.pdf",
        "date": "2026-12-22T17:00:00.000Z",
        "doc_number": "DA-26-1365",
        "type": "PUB NOTICE",
        "dockets": ["26-999"],
    }]
    existing_docs = [{"k": "fcc:DA-26-1365", "dn": "DA-26-1365"}]

    with patch.object(load_truth_spine, "collect_staff_doc_rows", return_value=staff_rows), \
         patch.object(load_truth_spine, "run", return_value=existing_docs), \
         patch.object(load_truth_spine, "driver", return_value=fake_driver):
        load_truth_spine.load_staff_docs()

    assert len(captured) == 1
    cypher, params = captured[0]
    assert params["rows"][0]["target_key"] == "fcc:DA-26-1365"
    assert "coalesce(d.edocs_enriched, false)" in cypher


def test_research_api_unpadded_file_number_and_single_doc_query_guards():
    calls: list[tuple[str, dict]] = []

    def fake_q(cypher, **params):
        calls.append((cypher, params))
        return []

    with patch.object(research_api, "q", side_effect=fake_q):
        out = research_api.search_edocs_documents(file_number="11022019")
        assert out["filters"]["file_number"] == "0011022019"
        assert calls[-1][1]["file_number"] == "0011022019"

        with pytest.raises(HTTPException) as exc:
            research_api.get_edocs_document("DA-16-686")
        assert exc.value.status_code == 404
        single_cypher = calls[-1][0]
        assert "d.doc_source = 'edocs' OR d.edocs_enriched = true" in single_cypher
        assert "toUpper(trim(coalesce(d.doc_number, ''))) = $doc_number" in single_cypher
        assert "ORDER BY" in single_cypher

