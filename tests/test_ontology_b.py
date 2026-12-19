"""Offline unit tests for Phase B (D76): corporate lineage YAML & agency policy signals."""
from __future__ import annotations

from pathlib import Path
import yaml

from lib.taxonomy import load_all_facets, term_levels
from load.load_agency_signals import extract_band_matches, extract_philosophy_signals


def test_corporate_lineage_yaml_is_valid():
    p = Path(__file__).resolve().parent.parent / "taxonomy" / "corporate_lineage.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    assert data["certification_status"] == "certified"
    edges = data["edges"]
    assert len(edges) >= 10
    for e in edges:
        assert e["relation"] in ("SUCCEEDED_BY", "FORMERLY_KNOWN_AS")
        assert e["from_norm_key"] != e["to_norm_key"]
        assert len(e["effective_date"]) == 10
        assert e["evidence_url"].startswith("https://")
        assert 0.0 < float(e["confidence"]) <= 1.0
        assert e["review_status"] in ("certified", "heuristic", "unreviewed")


def test_extract_band_matches_respects_sub_ranges():
    terms = load_all_facets()["spectrum_bands"]["terms"]
    levels = term_levels(terms)
    l2 = [t for t in terms if levels.get(t.get("id")) == 2]

    # UHF TV 470-608 MHz
    uhf = {m["band_id"] for m in extract_band_matches("Preservation of One Vacant Channel in the 470-608 MHz UHF Television Band", l2)}
    assert "uhf-tv-470-608" in uhf

    # PCS 1850-1995 MHz must NOT trigger AWS
    pcs = {m["band_id"] for m in extract_band_matches("Service Rules for 1850-1995 MHz Broadband PCS", l2)}
    assert "band-pcs" in pcs
    assert "band-aws" not in pcs

    # Upper C-Band must NOT falsely double-tag band-lower-cband
    uc = {m["band_id"] for m in extract_band_matches("Upper C-Band Clearinghouse Selection Criteria", l2)}
    assert "band-upper-cband" in uc
    assert "band-lower-cband" not in uc


def test_extract_philosophy_signals():
    scs = {s["philosophy_id"] for s in extract_philosophy_signals("Single Network Future: Supplemental Coverage from Space")}
    assert "secondary-overlay-leasing" in scs

    # Unlicensed D2D must NOT falsely trigger secondary-overlay-leasing
    unlic_d2d = {s["philosophy_id"] for s in extract_philosophy_signals("Unleashing Unlicensed Spectrum for Direct-to-Device")}
    assert "unlicensed-part15" in unlic_d2d
    assert "secondary-overlay-leasing" not in unlic_d2d

    excl = {s["philosophy_id"] for s in extract_philosophy_signals("Auction of Flexible-Use Geographic-Area Licenses")}
    assert "exclusive-private-license" in excl

    prim_fed = {s["philosophy_id"] for s in extract_philosophy_signals("Co-primary allocation and relocation of Federal incumbents under Spectrum Relocation Fund")}
    assert "primary-allocation" in prim_fed
    assert "federal-to-commercial-migration" in prim_fed

    cbrs = {s["philosophy_id"] for s in extract_philosophy_signals("Citizens Broadband Radio Service; Spectrum Access System")}
    assert "dynamic-spectrum-sharing" in cbrs

    atsc = {s["philosophy_id"] for s in extract_philosophy_signals("Authorizing Permissive Use of the Next Generation Broadcast Television Standard (ATSC 3.0)")}
    assert "broadcast-incumbent-transition" in atsc
