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
