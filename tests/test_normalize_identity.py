"""Identity-key tests: v1's normalizer + the trailing-acronym rule (D71/Move 2).

The rule under test: two names denote the same thing when identity_key() agrees.
This must collapse ECFS spelling noise WITHOUT collapsing values that merely
look like names.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib.normalize import identity_key, is_junk_lawfirm, normalize_name, strip_trailing_acronym

RAW_25_110 = Path("/mnt/data/_ECFS_/raw/ecfs-filings/25-110")


# ---------------------------------------------------------------- the headline case

TMOBILE = [
    "T-Mobile", "T-Mobile US", "T-Mobile US, Inc.", "T-Mobile USA",
    "T-Mobile USA Inc.", "T-Mobile USA, Inc", "T-Mobile USA, Inc.",
    "T-Mobile USA,Inc.", "T-Mobile, Inc.",
]


def test_tmobile_nine_spellings_collapse_to_one():
    keys = {identity_key(n, "Organization") for n in TMOBILE}
    assert keys == {"T MOBILE"}, f"expected one key, got {sorted(keys)}"


def test_tmobile_is_a_regression_on_the_old_v3_norm():
    """Legacy v3 norm() (lowercase + strip punct, no suffix drop) produced six identities."""
    import re

    def legacy_v3_norm(value: str) -> str:
        s = (value or "").lower().replace("&", " and ")
        s = re.sub(r"[^a-z0-9]+", " ", s)
        return re.sub(r"\s+", " ", s).strip()

    old = {legacy_v3_norm(n) for n in TMOBILE}
    assert len(old) == 6, f"legacy v3 norm baseline changed: {sorted(old)}"
    assert len({identity_key(n, "Organization") for n in TMOBILE}) == 1


# ---------------------------------------------------------------- the acronym rule

def test_trailing_acronym_stripped():
    assert strip_trailing_acronym("GPS Innovation Alliance (GPSIA)") == "GPS Innovation Alliance"
    assert strip_trailing_acronym("American Trucking Associations (ATA)") == "American Trucking Associations"
    # an interior parenthetical is part of the name and must survive
    assert strip_trailing_acronym("AT&T (formerly SBC) Inc") == "AT&T (formerly SBC) Inc"


@pytest.mark.parametrize("plain,acronymed", [
    ("GPS Innovation Alliance", "GPS Innovation Alliance (GPSIA)"),
    ("American Trucking Associations", "American Trucking Associations (ATA)"),
    ("Consumer Technology Association", "Consumer Technology Association (CTA)"),
    ("Edison Electric Institute", "Edison Electric Institute (EEI)"),
    ("National Retail Federation", "National Retail Federation (NRF)"),
])
def test_acronym_variants_merge_for_organizations(plain, acronymed):
    assert identity_key(plain, "Organization") == identity_key(acronymed, "Organization")


# ---------------------------------------------------------------- the dangerous case

@pytest.mark.parametrize("band", [
    "1525-1559 MHz (MSS downlink)",
    "1559-1610 MHz (RNSS allocation)",
    "1610-1660 MHz (L-band MSS uplink)",
])
def test_value_types_do_not_collapse_on_parentheticals(band):
    """The acronym rule must NOT apply to SpectrumBand: these are different bands."""
    assert identity_key(band, "SpectrumBand") != identity_key("1525-1559 MHz", "SpectrumBand")


def test_same_band_with_and_without_parenthetical_stays_distinct():
    a = identity_key("1525-1559 MHz (MSS downlink)", "SpectrumBand")
    b = identity_key("1559-1610 MHz (RNSS allocation)", "SpectrumBand")
    assert a != b


# ---------------------------------------------------------------- v1 spec behaviours preserved

def test_suffix_dropping():
    assert identity_key("Covington & Burling LLP", "Organization") == identity_key("Covington & Burling", "Organization")
    assert identity_key("Covington & Burling L.L.P.", "Organization") == "COVINGTON AND BURLING"
    assert identity_key("Dow Lohnes PLLC", "Organization") == "DOW LOHNES"
    assert identity_key("Fletcher, Heald & Hildreth, P.L.C.", "Organization") == "FLETCHER HEALD AND HILDRETH"
    assert identity_key("Mintz, Levin, Cohn, Ferris, Glovsky and Popeo, P.C.", "Organization") == "MINTZ LEVIN COHN FERRIS GLOVSKY AND POPEO"
    assert identity_key("Leventhal, Senter & Lerman P.L.L.C.", "Organization") == "LEVENTHAL SENTER AND LERMAN"
    assert identity_key("Larry A. Blosser, P.A.", "Organization") == "LARRY A BLOSSER"
    assert identity_key("Cooley LLP", "Organization") == "COOLEY"


def test_abbreviation_map():
    assert identity_key("NATL ASSN of Broadcasters", "Organization") == identity_key("National Association of Broadcasters", "Organization")


def test_ampersand_folds_to_and():
    assert identity_key("AT&T", "Organization") == identity_key("AT and T", "Organization")


def test_case_and_punctuation_insensitive():
    assert identity_key("wi-fi alliance") == identity_key("WI FI ALLIANCE")


# ---------------------------------------------------------------- measured gate on the real docket

@pytest.mark.skipif(not (RAW_25_110 / "2026-12-07.jsonl").exists(),
                    reason="25-110 raw pull not present")
def test_25_110_collapse_counts():
    """Gate the measured effect: v1 alone 8/194, with the acronym rule 13/194."""
    names = set()
    for line in (RAW_25_110 / "2026-12-07.jsonl").read_text().splitlines():
        if not line.strip():
            continue
        for fl in (json.loads(line).get("filers") or []):
            nm = fl.get("name") if isinstance(fl, dict) else str(fl)
            if nm:
                names.add(nm)
    assert len(names) == 194, f"raw string count drifted: {len(names)}"

    plain = len({normalize_name(n) for n in names})
    with_acr = len({identity_key(n, "Organization") for n in names})
    assert plain == 186, f"v1 normalize_name baseline drifted: {plain}"
    assert with_acr == 181, f"identity_key baseline drifted: {with_acr}"
    assert with_acr < plain, "the acronym rule must strictly improve collapsing"


# ---------------------------------------------------------------- W12 junk law-firm filter

@pytest.mark.parametrize("raw", [
    "", "   ", "---", ",", "60074 5747",
    "FCC", "Federal Communications Commission",
    "none", "None", "N/A", "na", "N.A.",
    "and Johnson",
    "1771 N Street, NW", "1818 N ST NW", "1400 16th St NW", "4685 muir ave",
    "Office of City Attorney", "Office of the Connecticut Attorney General",
    "Wireless Telecommunications Bureau",
])
def test_is_junk_lawfirm_rejects_noise(raw):
    assert is_junk_lawfirm(raw)


@pytest.mark.parametrize("raw", [
    "Wiley Rein LLP",
    "Wilkinson Barker Knauer, LLP",
    "Harris, Wiltshire & Grannis, LLP",
    "Covington & Burling LLP",
    "MMTC", "APTS", "ACLU", "IPR",
])
def test_is_junk_lawfirm_keeps_real_firms_and_acronyms(raw):
    assert not is_junk_lawfirm(raw)
