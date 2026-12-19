"""Offline tests for the shared deterministic spectrum matcher (D88)."""
from __future__ import annotations

from lib.spectrum_match import (
    METHOD_CHANNEL,
    METHOD_NUMERIC,
    METHOD_SYNONYM,
    SpectrumMatcher,
    context_span,
    make_mention_id,
)


def _ids(matches):
    return {m["term_id"] for m in matches}


def _by_id(matches):
    return {m["term_id"]: m for m in matches}


def test_shared_matcher_resolves_tv_bands_and_channels():
    m = SpectrumMatcher()
    broad = m.match_text("The 470-608 MHz UHF Television band.")
    broad_ids = _ids(broad)
    assert "uhf-tv-470-608" in broad_ids
    assert "uhf-tv-tband-470-512" not in broad_ids
    assert "uhf-tv-broadcast-512-608" not in broad_ids
    assert any(
        x["term_id"] == "uhf-tv-470-608" and x["method"] == METHOD_NUMERIC
        for x in broad
    )

    tband = m.match_text("T-Band 470–512 MHz operations.")
    assert _ids(tband) == {"uhf-tv-tband-470-512"}
    assert "T-Band" in " ".join(x["matched_text"] for x in tband)

    bc = m.match_text("512-608 MHz broadcast segment.")
    assert _ids(bc) == {"uhf-tv-broadcast-512-608"}

    chan_matches = m.match_text("Channel 14 and Ch. 36; TV Channels 21-36 and Ch. 37.")
    chan = _by_id(chan_matches)
    assert chan["uhf-tv-tband-470-512"]["method"] == METHOD_CHANNEL
    bc_chan = [
        x for x in chan_matches
        if x["term_id"] == "uhf-tv-broadcast-512-608"
    ]
    assert bc_chan and any(x["method"] == METHOD_CHANNEL for x in bc_chan)
    assert "ch37-608-614" in chan
    assert "uhf-tv-470-608" not in chan


def test_exclusions_do_not_leak_into_470_608():
    m = SpectrumMatcher()
    ch37 = m.match_text("608-614 MHz Channel 37 radio astronomy")
    assert _ids(ch37) == {"ch37-608-614"}
    six = m.match_text("The 600 MHz band (614-698 MHz)")
    assert "band-600mhz" in _ids(six)
    assert "uhf-tv-470-608" not in _ids(six)
    assert "uhf-tv-tband-470-512" not in _ids(six)
    assert "ch37-608-614" not in _ids(six)


def test_wcs_blocks_sdars_and_ghz_conversion():
    m = SpectrumMatcher()
    assert _ids(m.match_text("SDARS Band at 2320-2345 MHz")) == {"band-sdars-2320-2345"}
    assert _ids(m.match_text("WCS Block C 2315-2320 MHz")) == {"wcs-c-block-2315-2320"}
    assert _ids(m.match_text("WCS Block D 2345–2350 MHz")) == {"wcs-d-block-2345-2350"}
    assert _ids(m.match_text("Block A 2.305-2.310 GHz")) == {"wcs-a-block-2305-2310-2350-2355"}
    assert _ids(m.match_text("Block B 2310 MHz to 2315 MHz")) == {
        "wcs-b-block-2310-2315-2355-2360"
    }
    assert _ids(m.match_text("2305-2315 MHz adjacent band")) == {"band-wcs-2305-2360"}
    assert _ids(m.match_text("2350-2360 MHz adjacent band")) == {"band-wcs-2305-2360"}


def test_alias_specificity_drops_parent_inside_block_alias():
    m = SpectrumMatcher()
    matches = m.match_text("WCS Block C is adjacent to the SDARS band.")
    ids = _ids(matches)
    assert "wcs-c-block-2315-2320" in ids
    assert "band-sdars-2320-2345" in ids
    assert "band-wcs-2305-2360" not in ids  # bare "WCS" inside "WCS Block C"


def test_ambiguous_terms_are_guarded():
    m = SpectrumMatcher()
    assert m.match_text("UHF allocation issues") == []
    assert m.match_text("S-band interference") == []
    assert m.match_text("the 2.3 GHz proceeding") == []
    assert _ids(m.match_text("UHF TV rules")) == {"uhf-tv-470-608"}
    assert _ids(m.match_text("2.3 GHz WCS deployment")) == {"band-wcs-2305-2360"}


def test_broad_sweep_ranges_do_not_spray_all_bands():
    m = SpectrumMatcher()
    assert m.match_text("spectrum from 0-100 GHz") == []
    # Composite 2.3 GHz range overlaps both SDARS and WCS parent
    assert _ids(m.match_text("2305-2360 MHz")) == {
        "band-sdars-2320-2345", "band-wcs-2305-2360",
    }


def test_evidence_span_is_verbatim_and_mention_id_stable():
    text = "Before the Commission. WCS Block C operates at 2315-2320 MHz under Part 27. End."
    matches = SpectrumMatcher().match_text(text)
    assert matches
    for m in matches:
        assert m["evidence_span"] in text
        assert m["matched_text"] in text
    a = make_mention_id("S1", "wcs-c-block-2315-2320", 7, 10, 20, "numeric_range")
    b = make_mention_id("S1", "wcs-c-block-2315-2320", 7, 10, 20, "numeric_range")
    c = make_mention_id("S2", "wcs-c-block-2315-2320", 7, 10, 20, "numeric_range")
    assert a == b and a != c
    assert context_span(text, 0, 5) in text


def test_resolve_term_ids_expands_descendants():
    m = SpectrumMatcher()
    assert set(m.resolve_term_ids("uhf-tv-470-608")) == {
        "uhf-tv-470-608",
        "uhf-tv-tband-470-512",
        "uhf-tv-broadcast-512-608",
    }
    assert m.resolve_term_ids("does-not-exist") == []
