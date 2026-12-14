"""Filer name normalizer (plan ER layer 1 — deterministic).

uppercase -> strip punctuation -> abbreviation dictionary -> drop entity
suffixes -> collapse whitespace -> norm_key.
norm_version in lib/config.py; bump when this changes.
"""
from __future__ import annotations

import re

ABBREVIATIONS = {
    "ASSN": "ASSOCIATION",
    "ASSOC": "ASSOCIATION",
    "NATL": "NATIONAL",
    "NAT": "NATIONAL",
    "GOVT": "GOVERNMENT",
    "DEPT": "DEPARTMENT",
    "COMM": "COMMISSION",
    "COMMITTEE": "COMMITTEE",
    "CTR": "CENTER",
    "COUNCIL": "COUNCIL",
    "FED": "FEDERAL",
    "FEDERATION": "FEDERATION",
    "AMER": "AMERICAN",
    "INTL": "INTERNATIONAL",
    "TEL": "TELECOM",
}

SUFFIXES = {"LLP", "LLC", "PLLC", "INC", "LTD", "PC", "PA", "CO", "CORP", "CORPORATION",
            "COMPANY", "LP", "PLC", "GMBH", "SRL", "PSC", "PS", "NA", "USA", "US"}

# Fold dotted legal suffixes (e.g. L.L.P. -> LLP, P.L.L.C. -> PLLC, P.C. -> PC)
# BEFORE stripping punctuation so they don't split into single-letter tokens.
_DOTTED_LEGAL = re.compile(
    r"\b(?:P\.L\.L\.C\.?|L\.L\.P\.?|L\.L\.C\.?|P\.L\.C\.?|P\.C\.?|P\.A\.?|L\.P\.?)(?=\s|$|,)",
    re.I,
)
_PUNCT = re.compile(r"[^A-Z0-9 ]")

def normalize_name(name: str) -> str:
    s = (name or "").upper()
    s = _DOTTED_LEGAL.sub(lambda m: m.group(0).replace(".", ""), s)
    s = s.replace("&", " AND ")
    s = _PUNCT.sub(" ", s)
    tokens = [t for t in s.split() if t]
    out = []
    for i, t in enumerate(tokens):
        out.append(ABBREVIATIONS.get(t, t))
    # drop entity suffixes anywhere after the first token (protects "CO" names
    # like "COX" which tokenize fine; single-word names keep everything)
    while len(out) > 1 and out[-1] in SUFFIXES:
        out.pop()
    return " ".join(out)


# Trailing parentheticals are how filers append an acronym: "GPS Innovation
# Alliance (GPSIA)". Stripping is safe for party-like types and UNSAFE for
# value-like ones, where the parenthetical is part of the value:
# "1525-1559 MHz (MSS downlink)" and "1525-1559 MHz (RNSS allocation)" are
# different bands and must not collapse.
_ACRONYM = re.compile(r"\s*\([^)]*\)\s*$")
ACRONYM_TYPES = {"organization", "person", "role"}


def strip_trailing_acronym(name: str) -> str:
    return _ACRONYM.sub("", (name or "").strip()).strip()


def identity_key(name: str, entity_type: str | None = None) -> str:
    """The key two names must share to denote the same thing.

    v1's normalize_name (uppercase, abbreviation map, drop trailing legal
    suffixes) plus a trailing-acronym strip, applied only to party-like types.

    Verified: the nine ECFS spellings of T-Mobile collapse to one key
    ("T MOBILE"), where the v3 norm() produced six.
    """
    s = name or ""
    if (entity_type or "").lower() in ACRONYM_TYPES:
        s = strip_trailing_acronym(s)
    return normalize_name(s)


# ECFS puts non-firms in lawfirms[]: blank strings, placeholders, the Commission
# itself, bureaus, government legal offices (not retained counsel), split
# fragments, and street addresses (W12, D72).
# Deliberately does NOT catch all-letter acronyms (MMTC, APTS, ACLU, IPR are real).
_JUNK_LAWFIRM = re.compile(
    r"^(FCC|Federal Communications Commission|None|N/A|NA|N\.A\.|n\.a|none|-|"
    r".*Bureau|Office of .*|.*Attorney General.*)$", re.I)

_JUNK_FRAGMENT = re.compile(
    r"^[^A-Za-z]*$"                                        # empty or no letters
    r"|^and\s"                                             # leading 'and ' -> split fragment
    r"|^\d+\s+\S+\s+(st|street|ave|avenue|blvd|rd|dr)\b"   # street address
    r"|^\d+\s+\S+\s+(nw|ne|sw|se)\b", re.I)                # quadrant address


def is_junk_lawfirm(name: str | None) -> bool:
    """Return True if an ECFS lawfirms[] string is blank, placeholder, address,
    split fragment, or non-retained government office (W12)."""
    n = (name or "").strip()
    if not n or not normalize_name(n):
        return True
    return bool(_JUNK_LAWFIRM.match(n) or _JUNK_FRAGMENT.match(n))


_COMMISSION_DA_RE = re.compile(r"^(?:FCC|DA|DOC)[-\s]\d", re.I)
_COMMISSION_RELEASE_SHORTS = {
    "ORDER", "NOI", "NPRM", "FURTH NPRM", "FNPRM", "R&O", "MO&O",
    "PUB NOTICE", "PUBLIC NOTICE", "ERRATA", "TENT DEC",
}


def is_commission_document(record: dict) -> bool:
    """Return True if an ECFS raw filing record is an FCC/Bureau release rather
    than a party filing (D80).

    ECFS emits is_staff_upload=0 on ~2,884 historical EDOCS-injected releases
    including DA-26-1000 (MB 26-263 Public Notice). Conversely, ~31,450 party
    filings carry a non-null id_edocs and 2 RIPS-era party filings carry bare
    unprefixed numbers in delegated_authority_number, so id_edocs is ignored and
    bare DA numbers require an official FCC release submissiontype.
    """
    if not isinstance(record, dict):
        return False
    if record.get("is_staff_upload") == 1:
        return True
    st = record.get("submissiontype") or {}
    short = (st.get("short") or "").strip().upper() if isinstance(st, dict) else ""
    da = (record.get("delegated_authority_number") or "").strip()
    if da and (_COMMISSION_DA_RE.match(da) or short in _COMMISSION_RELEASE_SHORTS):
        return True
    if isinstance(st, dict) and str(st.get("flag_public") or "").upper() == "N":
        return True
    for doc in record.get("documents") or []:
        src = (doc.get("src") or "").strip().lower()
        if src.startswith(("https://docs.fcc.gov/", "http://docs.fcc.gov/")):
            return True
    return False

