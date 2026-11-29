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

_JUNK_EXACT = {"ATTORNEY AT LAW", "ATTORNEY", "ESQ", "ESQUIRE", "LAW OFFICES",
               "LAW OFFICE", "PRO SE", "PER", "C O", "ATTN"}
_JUNK_TOKENS = {"ATTORNEY", "ESQ", "LAW", "OFFICES", "OFFICE", "PRO", "SE",
                "ATTN", "C", "O", "AVE", "ST", "STREET", "AVENUE", "ROAD",
                "RD", "SUITE", "STE", "FIRM"}

def is_junk(norm_key: str) -> bool:
    if not norm_key or norm_key in _JUNK_EXACT:
        return True
    toks = norm_key.split()
    if all(t in _JUNK_TOKENS for t in toks):
        return True
    if any(len(t) == 1 for t in toks):
        return True  # initials-only fragments ('A C', 'A LEE')
    if len(toks) == 1 and len(toks[0]) < 8:
        return True  # bare first names/short codes ('ADAM', 'ABBY', 'ALISON')
    if len(toks) >= 9:
        return True  # coalition-blob names (joined filer lists)
    return False

def block_candidates(limit: int = 2000, threshold: float = 88.0) -> int:
    """Fuzzy blocking over Filer nodes -> REVIEW_PAIR edges (candidates only).

    Blocking: same first-3 norm_key letters OR token containment; scoring:
    name similarity (weak) + corroboration (strong): shared lawfirm count,
    co-docket overlap (NOTES.md D6: contact/address fields unavailable).
    Junk keys (bare 'ATTORNEY AT LAW', street addresses) are skipped.
    """
    from .graph import run
    # D42: ER reviews party entities — Filers backing >=1 standard filing
    # (express-name individuals are out per D36 and would drown the queue)
    filers = run(
        """
        MATCH (x:Filer) WHERE x.norm_key IS NOT NULL
        MATCH (:Filing {kind:'standard'})-[:FILED_BY]->(x)
        WITH DISTINCT x LIMIT $limit
        RETURN x.norm_key AS nk, x.canonical_name AS name, x.kind AS kind
        """, limit=limit)
    by_key = [f for f in ((f["nk"], f["name"], f["kind"]) for f in filers)
              if not is_junk(f[0])]
    by_key.sort(key=lambda t: t[0] or "")
    keys = [k for k, _, _ in by_key]
    pairs = []
    for i, (nk1, n1, k1) in enumerate(by_key):
        t1 = nk1.split()
        for nk2, n2, k2 in by_key[i + 1:]:
            if not (nk1[:3] == nk2[:3] or set(t1) & set(nk2.split())):
                continue
            ratio = fuzz.token_set_ratio(nk1, nk2)
            if ratio < threshold:
                continue
            if (len(t1) == 1 or len(nk2.split()) == 1) and ratio < 95:
                continue  # single-token keys need near-identity
            pairs.append((nk1, nk2, ratio))
    if not pairs:
        return 0
    created = 0
    for nk1, nk2, ratio in pairs:
        corr = run(
            "MATCH (a:Filer {norm_key:$nk1}), (b:Filer {norm_key:$nk2}) "
            "OPTIONAL MATCH (a)<-[e1:FILED_BY]-(:Filing)-[:REPRESENTED_BY]->(lf:Filer),"
            "(b)<-[e2:FILED_BY]-(:Filing)-[:REPRESENTED_BY]->(lf) "
            "WITH a, b, count(DISTINCT lf) AS shared_lf "
            "OPTIONAL MATCH (a)<-[:FILED_BY]-(:Filing)-[:FILED_IN]->(p1:Proceeding),"
            "(b)<-[:FILED_BY]-(:Filing)-[:FILED_IN]->(p1) "
            "WITH shared_lf, count(DISTINCT p1) AS shared_dk "
            "RETURN shared_lf, shared_dk", nk1=nk1, nk2=nk2)
        shared_lf = corr[0]["shared_lf"] if corr else 0
        shared_dk = corr[0]["shared_dk"] if corr else 0
        score = round(ratio * 0.4 + shared_lf * 20 + shared_dk * 5, 1)
        res = run(
            """
            MATCH (a:Filer {norm_key:$nk1}), (b:Filer {norm_key:$nk2})
            WHERE a <> b
            MERGE (a)-[r:REVIEW_PAIR]->(b)
            ON CREATE SET r.score = $score, r.norm_version = $nv,
                          r.status = 'open', r.shared_lawfirms = $slf,
                          r.shared_dockets = $sdk
            RETURN r.status AS s
            """, nk1=nk1, nk2=nk2, score=score, nv=NORM_VERSION,
            slf=shared_lf, sdk=shared_dk)
        created += len(res)
    return created

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "block":
        n = block_candidates(limit=int(sys.argv[2]) if len(sys.argv) > 2 else 2000)
        print(f"REVIEW_PAIR edges: {n}")
    else:
        print(__doc__)


# --- coalition decomposition (D45) ---

def split_coalition(norm_key: str) -> list[str]:
    """Split an AND-joined coalition norm_key into member fragments.
    Protected single-entity names containing AND (AT AND T = AT&T,
    COMPUTER AND COMMUNICATIONS INDUSTRY ASSOCIATION = CCIA) do NOT
    decompose — the caller requires every fragment to be a known party."""
    return [p.strip() for p in norm_key.split(" AND ") if p.strip()]

import re as _re
_COMMA_SPLIT = _re.compile(r"\s*,\s*(?:and\s+)?|\s+and\s+", _re.IGNORECASE)

def split_coalition_raw(raw_name: str) -> list[str]:
    """Split a coalition RAW name (commas preserved: 'Google Inc.,
    Broadcom Corporation, and Microsoft Corporation') into member
    fragments. The normalized norm_key loses commas, which merges
    3-party lists into unrecognizable fragments — this recovers them.
    Every fragment must still normalize to a known party (guard)."""
    return [p.strip() for p in _COMMA_SPLIT.split(raw_name or "") if p.strip()]

def member_filer(fragment: str):
    """Existing party Filer for a coalition fragment, else None. Fragments
    carry entity suffixes the filers' own norm_keys dropped ('MICROSOFT
    CORPORATION' vs norm_key 'MICROSOFT') — normalize the fragment first.
    A member must back >= 3 standard filings: 'COMPUTER' is not a party,
    'MICROSOFT' is."""
    from .graph import run
    nk = normalize_name(fragment)
    if not nk or nk == fragment and " AND " in nk:
        return None
    rows = run(
        "MATCH (x:Filer {norm_key:$nk}) "
        "MATCH (:Filing {kind:'standard'})-[:FILED_BY]->(x) "
        "RETURN x.norm_key AS nk, x.canonical_name AS name", nk=nk)
    return rows[0] if rows else None

def decompose_if_coalition(name: str) -> tuple[bool, list[dict]]:
    """If name (norm_key OR raw name) is a coalition of 2-4 KNOWN parties,
    return (True, members). Otherwise (False, []). Never decomposes when
    any fragment is not an existing party Filer (the AT AND T / CCIA guard).
    Raw names (with commas) split on commas+AND, recovering 3-party lists
    the normalized norm_key flattens ('GOOGLE INC BROADCOM CORPORATION AND
    MICROSOFT' -> Google, Broadcom, Microsoft)."""
    parts = split_coalition_raw(name) if "," in name else split_coalition(name)
    if not (2 <= len(parts) <= 4):
        return False, []
    members = []
    for p in parts:
        m = member_filer(p)
        if not m or m["nk"] == normalize_name(name):
            return False, []
        members.append(m)
    return True, members
