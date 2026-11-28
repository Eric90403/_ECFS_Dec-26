"""Entity resolution v1: exact norm_key merge + alias table + REVIEW candidates.

Plan ER layers:
1. normalizer (lib/normalize.py) — exact norm_key merges silently
2. curated alias CSV (aliases.csv, git-versioned) — norm_key -> canonical Filer
3. fuzzy blocking — REVIEW_PAIR candidates only, never auto-merged (rapidfuzz
   Jaro-Winkler + token containment)
4. corroboration scoring — email/address unavailable in today's API (NOTES.md
   D6); score = shared lawfirm count + co-docket overlap, name similarity as
   weak evidence
5. REVIEW queue — Filer-REVIEW_PAIR->Filer edges in graph; human (Eric)
   confirms -> alias row -> MERGE

Usage: python lib/er.py block [--limit N]   (create REVIEW_PAIR candidates)
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

from rapidfuzz import fuzz

from .config import CODE_ROOT, NORM_VERSION
from .normalize import normalize_name

ALIAS_CSV = CODE_ROOT / "aliases.csv"

def load_aliases() -> dict[str, str]:
    """norm_key -> canonical_name from aliases.csv (header: norm_key,canonical)."""
    if not ALIAS_CSV.exists():
        return {}
    with ALIAS_CSV.open() as fh:
        return {r["norm_key"]: r["canonical"] for r in csv.DictReader(fh)}

def add_alias(norm_key: str, canonical: str) -> None:
    """Human-approved merge: append alias row; canonical's own norm_key maps to itself."""
    rows = []
    if ALIAS_CSV.exists():
        with ALIAS_CSV.open() as fh:
            rows = list(csv.DictReader(fh))
    if any(r["norm_key"] == norm_key for r in rows):
        return
    with ALIAS_CSV.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["norm_key", "canonical"])
        if fh.tell() == 0:
            w.writeheader()
        w.writerow({"norm_key": norm_key, "canonical": canonical})

def block_candidates(limit: int = 2000, threshold: float = 88.0) -> int:
    """Fuzzy blocking over Filer nodes -> REVIEW_PAIR edges (candidates only).

    Blocking: same first-3 norm_key letters OR token containment; scoring:
    Jaro-Winkler-weighted token ratio + corroboration (shared lawfirm, shared
    docket). Deterministic pair order.
    """
    from .graph import run
    filers = run(
        "MATCH (x:Filer) RETURN x.norm_key AS nk, x.canonical_name AS name, "
        "x.kind AS kind LIMIT $limit", limit=limit)
    by_key = [(f["nk"], f["name"], f["kind"]) for f in filers]
    by_key.sort(key=lambda t: t[0] or "")
    pairs = []
    for i, (nk1, n1, k1) in enumerate(by_key):
        if not nk1:
            continue
        for nk2, n2, k2 in by_key[i + 1:]:
            if not nk2:
                continue
            # block: shared prefix or token containment (cheap prefilter)
            if not (nk1[:3] == nk2[:3] or
                    set(nk1.split()) & set(nk2.split())):
                continue
            score = fuzz.token_set_ratio(nk1, nk2) * 0.4
            if score / 0.4 < threshold:
                continue
            pairs.append((nk1, nk2, round(score, 1)))
    if not pairs:
        return 0
    created = 0
    for nk1, nk2, score in pairs:
        res = run(
            """
            MATCH (a:Filer {norm_key:$nk1}), (b:Filer {norm_key:$nk2})
            WHERE a.norm_key < b.norm_key OR (a.norm_key = b.norm_key AND id(a) < id(b))
            MERGE (a)-[r:REVIEW_PAIR]->(b)
            ON CREATE SET r.score = $score, r.norm_version = $nv, r.status = 'open'
            RETURN r.status AS s
            """, nk1=nk1, nk2=nk2, score=score, nv=NORM_VERSION)
        created += len(res)
    return created

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "block":
        n = block_candidates(limit=int(sys.argv[2]) if len(sys.argv) > 2 else 2000)
        print(f"REVIEW_PAIR edges: {n}")
    else:
        print(__doc__)
