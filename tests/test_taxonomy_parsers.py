"""Offline unit tests for Phase A taxonomy validator, W6 crosswalk, eCFR & DOCX parsers."""
from __future__ import annotations

from pathlib import Path
import pytest
import yaml

from lib.taxonomy import (
    FRDocTypeCrosswalk,
    band_overlaps_slice,
    load_all_facets,
    term_levels,
    validate_taxonomy,
)
from fetch.fetch_ecfr_allocations import (
    parse_2_106_footnotes,
    parse_title47_structure,
    extract_band_mentions,
)
from tools.parse_allocation_docs import (
    _parse_freq_header,
    _parse_rule_parts,
    _parse_service_lines,
    parse_fahf_docx,
    parse_fcctable_docx,
    to_mhz,
)


def test_repo_taxonomy_passes_validation():
    errors = validate_taxonomy()
    assert errors == [], f"Unexpected taxonomy errors: {errors}"
    facets = load_all_facets()
    assert {"fr_doc_types", "spectrum_bands", "services_technologies", "licensing_philosophy"} <= set(facets)


def test_taxonomy_rejects_depth_gt_3_and_bad_mhz(tmp_path: Path):
    bad = {
        "version": "0.1",
        "facet": "spectrum_bands",
        "certification_status": "draft",
        "terms": [
            {"id": "l1", "preferred_label": "L1", "parent": None, "min_mhz": 0, "max_mhz": 1000,
             "synonyms": ["a"], "scope_note": "s", "does_not_include": "x", "status": "draft"},
            {"id": "l2", "preferred_label": "L2", "parent": "l1", "min_mhz": 470, "max_mhz": 608,
             "synonyms": ["b"], "scope_note": "s", "does_not_include": "x", "status": "draft"},
            {"id": "l3", "preferred_label": "L3", "parent": "l2", "min_mhz": 470, "max_mhz": 512,
             "synonyms": ["c"], "scope_note": "s", "does_not_include": "x", "status": "draft"},
            {"id": "l4", "preferred_label": "L4", "parent": "l3", "min_mhz": 500, "max_mhz": 490,
             "synonyms": ["d"], "scope_note": "s", "does_not_include": "x", "status": "draft"},
        ],
    }
    (tmp_path / "spectrum_bands.yaml").write_text(yaml.safe_dump(bad), encoding="utf-8")
    errs = validate_taxonomy(tmp_path)
    assert any("depth 4 exceeds max 3" in e for e in errs)
    assert any("invalid max_mhz" in e for e in errs)


def test_w6_fr_doc_type_crosswalk():
    cw = FRDocTypeCrosswalk()
    assert cw.classify("Rule", "Final rule.")["fcc_doc_type"] == "R&O"
    assert cw.classify("Rule", "Final rule; announcement of effective date.")["fcc_doc_type"] == "Effective Date"
    assert cw.classify("Rule", "Final rule; announcement of compliance date.")["fcc_doc_type"] == "Effective Date"
    assert cw.classify("Rule", "Final rule; correction.")["fcc_doc_type"] == "Correction"
    assert cw.classify("Rule", "Final rule; petition for reconsideration.")["fcc_doc_type"] == "MO&O / Recon"
    assert cw.classify("Proposed Rule", "Proposed rule.")["fcc_doc_type"] == "NPRM"
    assert cw.classify("Proposed Rule", "Proposed rule; extension of comment period.")["fcc_doc_type"] == "Procedural"
    assert cw.classify("Proposed Rule", "Proposed rule; dismissal.")["fcc_doc_type"] == "Procedural"
    assert cw.classify("Proposed Rule", "Proposed rule.", "Further Notice of Proposed Rulemaking")["fcc_doc_type"] == "FNPRM"
    assert cw.classify("Notice", "Notice of inquiry.")["fcc_doc_type"] == "NOI"
    assert cw.classify("Notice", "Notice and request for comments.", "Auction 110 Procedures")["fcc_doc_type"] == "PN"
    assert cw.classify("Notice", "Notice; request for comments.", "Information Collection Being Reviewed by the FCC")["fcc_doc_type"] == "Admin Notice"
    assert cw.classify("Notice", "Notice.", "Technological Advisory Council Meeting")["fcc_doc_type"] == "Sunshine"
    assert cw.classify("Notice", "Notice of public meeting.")["fcc_doc_type"] == "Sunshine"
    assert cw.classify("Notice", "Notice of a modified system of records.")["fcc_doc_type"] == "Admin Notice"
    assert cw.classify("Uncategorized Document", "Final rule.")["fcc_doc_type"] == "R&O"
    assert cw.classify("Uncategorized Document", "Proposed rule.")["fcc_doc_type"] == "NPRM"
    assert cw.classify("Sunshine Act Document", None)["fcc_doc_type"] == "Sunshine"


def test_sub_ranges_prevent_false_overlaps():
    bands = {t["id"]: t for t in load_all_facets()["spectrum_bands"]["terms"]}
    # AWS must not swallow PCS (1850-1995)
    assert not band_overlaps_slice(bands["band-aws"], 1850.0, 1995.0)
    assert band_overlaps_slice(bands["band-aws"], 1695.0, 1780.0)
    # L-Band MSS must not swallow GPS (1559-1610) or Big LEO (1610-1626.5)
    assert not band_overlaps_slice(bands["band-lband-mss"], 1559.0, 1610.0)
    assert not band_overlaps_slice(bands["band-lband-mss"], 1610.0, 1626.5)
    assert band_overlaps_slice(bands["band-lband-mss"], 1525.0, 1559.0)
    # 5/6 GHz UNII must not swallow 5.9 GHz ITS (5850-5925)
    assert not band_overlaps_slice(bands["band-5-6ghz-unlicensed"], 5850.0, 5925.0)
    assert band_overlaps_slice(bands["band-5-6ghz-unlicensed"], 5925.0, 7125.0)


def test_parse_title47_structure():
    sample = {
        "type": "title",
        "children": [
            {
                "type": "chapter",
                "children": [
                    {
                        "type": "part",
                        "identifier": "73",
                        "label": "Part 73",
                        "label_description": "Radio Broadcast Services",
                        "reserved": False,
                        "children": [
                            {
                                "type": "subpart",
                                "identifier": "E",
                                "label": "Subpart E",
                                "label_description": "Television Broadcast Stations",
                                "children": [{"type": "section"}, {"type": "section"}],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    parts = parse_title47_structure(sample)
    assert len(parts) == 1
    assert parts[0]["part"] == "73"
    assert parts[0]["section_count"] == 2
    assert parts[0]["subparts"][0]["identifier"] == "E"


def test_parse_2_106_footnotes_and_band_mentions():
    xml = """<DIV8>
      <P>(d) Non-Federal Government (NG) Footnotes.</P>
      <P>(66) NG66 The frequency band 470-512 MHz is allocated for use in the broadcasting and land mobile services.</P>
      <P>(1) Additional urbanized area conditions apply in 470-512 MHz.</P>
      <P>(33) NG33A In the band 614-698 MHz, secondary mobile-satellite service is permitted for SCS.</P>
    </DIV8>"""
    fns = parse_2_106_footnotes(xml)
    by_code = {f["code"]: f for f in fns}
    assert set(by_code) == {"NG66", "NG33A"}
    assert by_code["NG66"]["category"] == "non_federal"
    assert "Additional urbanized area" in by_code["NG66"]["text"]
    assert "470-512 MHz" in by_code["NG66"]["band_mentions"]
    assert extract_band_mentions("Bands 470-512 MHz and 3.7-4.2 GHz") == ["470-512 MHz", "3.7-4.2 GHz"]


def test_service_line_primary_vs_secondary_and_rule_parts():
    lines = [
        "FIXED",
        "MOBILE",
        "EARTH EXPLORATION-",
        "SATELLITE (active) 5.461AB",
        "STANDARD FREQUENCY AND TIME",
        "SIGNAL-SATELLITE (space-to-Earth)",
        "Mobile-satellite (space-to-Earth) NG33A",
        "NG5  NG14  NG115",
    ]
    allocs, fns = _parse_service_lines(lines)
    assert [(a["service"], a["status"]) for a in allocs] == [
        ("FIXED", "primary"),
        ("MOBILE", "primary"),
        ("EARTH EXPLORATION-SATELLITE", "primary"),
        ("STANDARD FREQUENCY AND TIME SIGNAL-SATELLITE", "primary"),
        ("MOBILE-SATELLITE", "secondary"),
    ]
    assert allocs[2]["footnotes"] == ["5.461AB"]
    assert allocs[4]["qualifier"] == "(space-to-Earth)"
    assert allocs[4]["footnotes"] == ["NG33A"]
    assert fns == ["NG5", "NG14", "NG115"]

    rps = _parse_rule_parts([
        "Broadcast Radio (TV)(73)",
        "LPTV, TV Translator/Booster (74G)",
        "Private Land Mobile (90)",
    ])
    assert [(r["part"], r["subpart"]) for r in rps] == [("73", None), ("74", "G"), ("90", None)]
    assert to_mhz(470, "MHz") == 470.0
    assert to_mhz(3.7, "GHz") == 3700.0
    assert _parse_freq_header("470-512", "MHz") == (470.0, 512.0, "MHz", "470-512 MHz")


@pytest.mark.skipif(
    not Path("/mnt/data/_ECFS_/raw/allocations/fcctable.docx").exists(),
    reason="fcctable.docx not present in raw cache",
)
def test_live_fcctable_and_fahf_docx_spotchecks():
    slices = parse_fcctable_docx(Path("/mnt/data/_ECFS_/raw/allocations/fcctable.docx"))
    assert len(slices) >= 1000
    nf = {s["band_label"]: s for s in slices if s["table"] == "non_federal"}
    assert "470-512 MHz" in nf
    assert "512-608 MHz" in nf
    assert "614-698 MHz" in nf
    svcs_600 = {(a["service"], a["status"]) for a in nf["614-698 MHz"]["allocations"]}
    assert ("MOBILE", "primary") in svcs_600
    assert ("MOBILE-SATELLITE", "secondary") in svcs_600

    # Every certified Level-2 SpectrumBand must match >=1 parsed § 2.106 slice
    terms = load_all_facets()["spectrum_bands"]["terms"]
    levels = term_levels(terms)
    l2_bands = [b for b in terms if levels.get(b.get("id")) == 2]
    for b in l2_bands:
        hits = [s for s in slices if s["min_mhz"] is not None and band_overlaps_slice(b, s["min_mhz"], s["max_mhz"])]
        assert hits, f"Level-2 band {b['id']} matched 0 § 2.106 slices"

    fahf = Path("/mnt/data/_ECFS_/raw/allocations/fahf.docx")
    if fahf.exists():
        hist = parse_fahf_docx(fahf)
        assert len(hist) >= 200
