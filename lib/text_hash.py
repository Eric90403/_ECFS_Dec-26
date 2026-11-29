"""text_hash per plan spec: NFKC -> strip control chars -> lowercase ->
collapse whitespace -> fold punctuation variants (curly->straight quotes,
en/em dash->hyphen; do NOT strip punctuation) -> SHA-256 hex.
norm_version pinned in lib/config.py; stored on every hashed node."""
from __future__ import annotations

import hashlib
import unicodedata

# curly -> straight quotes; dashes -> hyphen
_PUNCT_MAP = {
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2010": "-", "\u2011": "-",
    "\u00a0": " ",  # nbsp
}

def normalize_text(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    # control chars fold to ONE space each (D48): stripping them entirely
    # made "A\tB" collide with "AB" in the hash. Cc + Cf categories fold;
    # a literal space is already the fold target.
    out = []
    for ch in s:
        cat = unicodedata.category(ch)[0]
        if cat in ("C",) and ch != " ":
            out.append(" ")
        else:
            out.append(ch)
    s = "".join(out)
    s = "".join(_PUNCT_MAP.get(ch, ch) for ch in s)
    s = s.lower()
    return " ".join(s.split())

def text_hash(s: str) -> str:
    return hashlib.sha256(normalize_text(s).encode("utf-8")).hexdigest()
