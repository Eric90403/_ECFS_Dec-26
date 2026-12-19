"""Offline tests for Phase 2 spectrum band/block taxonomy (D87)."""
from __future__ import annotations

from pathlib import Path

import yaml

from lib.taxonomy import (
    TAXONOMY_DIR,
    band_overlaps_slice,
    load_all_facets,
    term_levels,
    validate_taxonomy,
)
from load.load_taxonomy import spectrum_band_rows


def _bands():
    terms = load_all_facets()["spectrum_bands"]["terms"]
    return {t["id"]: t for t in terms}, term_levels(terms)


def test_repo_taxonomy_passes_and_new_terms_present():
    assert validate_taxonomy() == []
    bands, levels = _bands()
    # TV sub-bands (Ch 14-20 / Ch 21-36) under 470-608 parent
    for tid in ("uhf-tv-tband-470-512", "uhf-tv-broadcast-512-608"):
        assert tid in bands
        assert bands[tid]["parent"] == "uhf-tv-470-608"
        assert levels[tid] == 3
        assert bands[tid]["status"] == "certified"
        assert bands[tid]["review_notes"]
    # 26-54 terms: SDARS band + WCS parent and four blocks
    for tid in (
        "band-sdars-2320-2345",
        "band-wcs-2305-2360",
        "wcs-a-block-2305-2310-2350-2355",
        "wcs-b-block-2310-2315-2355-2360",
        "wcs-c-block-2315-2320",
        "wcs-d-block-2345-2350",
    ):
        assert tid in bands
        assert bands[tid]["status"] == "certified"
        assert bands[tid]["review_notes"]


def test_tv_channel_ranges_verified_703603():
    bands, _ = _bands()
    tband = bands["uhf-tv-tband-470-512"]
    bc = bands["uhf-tv-broadcast-512-608"]
    assert (tband["min_mhz"], tband["max_mhz"]) == (470.0, 512.0)
    assert (bc["min_mhz"], bc["max_mhz"]) == (512.0, 608.0)
    # 47 CFR 73.603: Ch 14 470-476, Ch 20 506-512, Ch 21 512-518, Ch 36 602-608, Ch 37 608-614
    tband_text = " ".join(tband["synonyms"]).lower()
    bc_text = " ".join(bc["synonyms"]).lower()
    assert "channels 14-20" in tband_text
    assert "channels 21-36" in bc_text
    # Excluded adjacent terms stay outside parent children
    assert bands["ch37-608-614"]["parent"] == "sub-1ghz"
    assert bands["band-600mhz"]["parent"] == "sub-1ghz"
    # Sub-band slice overlap behavior (T-Band != 512-608 and vice versa)
    assert band_overlaps_slice(tband, 470.0, 512.0)
    assert not band_overlaps_slice(tband, 512.0, 608.0)
    assert band_overlaps_slice(bc, 512.0, 608.0)
    assert not band_overlaps_slice(bc, 470.0, 512.0)


def test_wcs_blocks_match_47cfr_275a():
    bands, levels = _bands()
    # 47 CFR 27.5(a)(1): Block A 2305-2310 / 2350-2355; Block B 2310-2315 / 2355-2360
    # 47 CFR 27.5(a)(2): Block C 2315-2320; Block D 2345-2350
    expected = {
        "wcs-a-block-2305-2310-2350-2355": [[2305.0, 2310.0], [2350.0, 2355.0]],
        "wcs-b-block-2310-2315-2355-2360": [[2310.0, 2315.0], [2355.0, 2360.0]],
        "wcs-c-block-2315-2320": [[2315.0, 2320.0]],
        "wcs-d-block-2345-2350": [[2345.0, 2350.0]],
    }
    for tid, ranges in expected.items():
        t = bands[tid]
        assert levels[tid] == 3
        assert t["parent"] == "band-wcs-2305-2360"
        assert t["term_kind"] == "block"
        assert t["block_label"].startswith("Block")
        if ranges == [[t["min_mhz"], t["max_mhz"]]]:
            assert t.get("sub_ranges") is None
        else:
            assert t["sub_ranges"] == ranges
    sdars = bands["band-sdars-2320-2345"]
    assert levels["band-sdars-2320-2345"] == 2
    assert (sdars["min_mhz"], sdars["max_mhz"]) == (2320.0, 2345.0)
    assert band_overlaps_slice(sdars, 2320.0, 2345.0)
    assert not band_overlaps_slice(sdars, 2315.0, 2320.0)
    wcs = bands["band-wcs-2305-2360"]
    assert band_overlaps_slice(wcs, 2305.0, 2310.0)
    assert band_overlaps_slice(wcs, 2345.0, 2360.0)
    assert not band_overlaps_slice(wcs, 2320.0, 2345.0)


def test_loader_rows_carry_level_kind_and_source_refs():
    terms = load_all_facets()["spectrum_bands"]["terms"]
    rows = spectrum_band_rows({"version": "1.1", "terms": terms})
    by_id = {r["band_id"]: r for r in rows}
    tband = by_id["uhf-tv-tband-470-512"]
    assert tband["level"] == 3
    assert tband["term_kind"] == "sub_band"
    assert tband["taxonomy_version"] == "1.1"
    assert tband["allocations_2_106_slices"] == ["470-512 MHz"]
    assert "NG66" in tband["us_table_footnotes"]
    c = by_id["wcs-c-block-2315-2320"]
    assert c["level"] == 3
    assert c["term_kind"] == "block"
    assert c["block_label"] == "Block C"
    assert by_id["lower-mid-band"]["level"] == 1
    assert by_id["lower-mid-band"]["term_kind"] == "macro_range"
    assert by_id["band-sdars-2320-2345"]["level"] == 2
    assert by_id["band-sdars-2320-2345"]["term_kind"] == "band"


def _write_single_band_facet(tmp_path: Path, terms: list[dict]) -> Path:
    (tmp_path / "spectrum_bands.yaml").write_text(
        yaml.safe_dump({
            "version": "0.1",
            "facet": "spectrum_bands",
            "certification_status": "draft",
            "terms": terms,
        }),
        encoding="utf-8",
    )
    return tmp_path


def _term(tid, parent, lo, hi, **extra):
    base = {
        "id": tid, "preferred_label": tid, "parent": parent,
        "min_mhz": lo, "max_mhz": hi,
        "synonyms": ["x"], "scope_note": "s", "does_not_include": "d",
        "status": "draft",
    }
    base.update(extra)
    return base


def test_validation_rejects_bad_block_metadata_child_outside_parent_and_sibling_overlap(tmp_path):
    terms = [
        _term("root", None, 0, 3000),
        _term("parent", "root", 2305, 2320, sub_ranges=[[2305, 2320]]),
        _term("badblock", "parent", 2315, 2320, term_kind="block"),  # missing block_label
        _term("badkind", "parent", 2310, 2315, term_kind="license"),  # invalid kind
        _term("outside", "parent", 2330, 2340),  # outside parent range
        _term("sib1", "parent", 2305, 2310),
        _term("sib2", "parent", 2308, 2312),  # overlaps sib1
    ]
    errors = validate_taxonomy(_write_single_band_facet(tmp_path, terms))
    joined = "\n".join(errors)
    assert "term_kind 'block' requires non-empty block_label" in joined
    assert "invalid term_kind 'license'" in joined
    assert "not contained in parent parent" in joined
    assert "sibling overlap under parent" in joined
