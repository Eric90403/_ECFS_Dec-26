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

SUFFIXES = {"LLP", "LLC", "INC", "LTD", "PC", "PA", "CO", "CORP", "CORPORATION",
            "COMPANY", "LP", "PLC", "GMBH", "SRL", "PSC", "PS", "NA", "USA", "US"}

_PUNCT = re.compile(r"[^A-Z0-9 ]")

def normalize_name(name: str) -> str:
    s = (name or "").upper()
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
