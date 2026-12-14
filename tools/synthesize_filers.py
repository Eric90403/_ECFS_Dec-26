#!/usr/bin/env python3
"""Synthesize standard-filer identity candidates from Firecrawl evidence (P1.3).

Read-only over Neo4j and /mnt/data/_ECFS_/identity/filers/. Produces a
structured CSV worksheet grouping live non-law-firm Standard-filing :Filer nodes:

  A_deterministic       collapse under normalize_name v2 + identity_key(Organization)
  B1_shared_url_high    distinct norm_keys sharing a specific Wikipedia/org URL
                        with token overlap >= 0.5 (typos, abbreviations, variants)
  B2_shared_url_review  distinct norm_keys sharing a specific URL with lower
                        token overlap (potential renames, M&A, subsidiaries, or
                        false-positive shared pages — requires review)

Nothing here mutates Neo4j or aliases.csv.

Usage:
  venv/bin/python tools/synthesize_filers.py
  venv/bin/python tools/synthesize_filers.py --out /mnt/data/_ECFS_/identity/filers/review_worksheet.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib import config  # noqa: E402
from lib.graph import run  # noqa: E402
from lib.normalize import identity_key, normalize_name  # noqa: E402

FILER_DIR = config.DATA_ROOT / "identity" / "filers"

# Generic base names that must NOT auto-collapse via trailing-parenthetical strip
GENERIC_BASES = {
    "JOINT COMMENTERS", "COMMENTERS", "INDIVIDUAL", "CITIZEN", "CITIZENS",
    "PUBLIC", "CONSUMER", "CONSUMERS", "BROADCASTERS", "STATIONS",
}

# Generic / multi-entity URLs that appear for unrelated filers and must never
# be treated as shared-identity evidence.
GENERIC_URL_PATTERNS = (
    "wikipedia.org/wiki/list_",
    "wikipedia.org/wiki/federal_communications_commission",
    "fcc.gov/ecfs",
    "fcc.gov/edocs",
    "fcc.gov/proceedings",
    "fcc.gov/document",
    "apps.fcc.gov",
    "docs.fcc.gov",
    "transition.fcc.gov",
    "federalregister.gov",
    "ecfr.gov",
    "linkedin.com",
    "facebook.com",
    "twitter.com",
    "x.com",
    "instagram.com",
    "youtube.com",
    "yelp.com",
    "whitepages.com",
    "spokeo.com",
    "beenverified.com",
    "truepeoplesearch.com",
    "fastpeoplesearch.com",
    "opencorporates.com",
    "dnb.com",
    "zoominfo.com",
    "bizapedia.com",
    "bloomberg.com",
    "crunchbase.com",
    "indeed.com",
    "glassdoor.com",
    "ballotpedia.org",
    "opensecrets.org",
    "legistorm.com",
)


def _is_generic_url(url: str) -> bool:
    lu = (url or "").lower()
    if not lu or lu.endswith(".pdf"):
        return True
    return any(p in lu for p in GENERIC_URL_PATTERNS)


def load_live_filers(docket: str | None = None) -> dict[str, dict]:
    if docket:
        rows = run("""
            MATCH (x:Filer)<-[:FILED_BY]-(f:Filing {kind:'standard'})-[:FILED_IN]->(:Proceeding {bureau_id: $docket})
            WHERE x.kind IS NULL OR x.kind <> 'law_firm'
            RETURN x.norm_key AS nk, x.canonical_name AS name, count(DISTINCT f) AS edges
            ORDER BY edges DESC
        """, docket=docket)
    else:
        rows = run("""
            MATCH (x:Filer)<-[:FILED_BY]-(f:Filing {kind:'standard'})
            WHERE x.kind IS NULL OR x.kind <> 'law_firm'
            RETURN x.norm_key AS nk, x.canonical_name AS name, count(DISTINCT f) AS edges
            ORDER BY edges DESC
        """)
    return {r["nk"]: {"nk": r["nk"], "name": r["name"] or r["nk"], "edges": int(r["edges"])}
            for r in rows}


def load_search() -> dict[str, dict]:
    p = FILER_DIR / "search.jsonl"
    out: dict[str, dict] = {}
    if not p.exists():
        return out
    for line in p.open():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            if rec.get("norm_key"):
                out[rec["norm_key"]] = rec
        except Exception:
            continue
    return out


def synthesize(live: dict[str, dict], search: dict[str, dict]) -> list[dict]:
    rows: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()

    # --- Tier A: deterministic normalize_name v2 + identity_key(Organization) ---
    by_id: dict[str, list[str]] = collections.defaultdict(list)
    for nk, info in live.items():
        ki = identity_key(info["name"], "Organization")
        if ki and ki not in GENERIC_BASES:
            by_id[ki].append(nk)

    for ki, members in sorted(by_id.items(), key=lambda kv: -sum(live[k]["edges"] for k in kv[1])):
        if len(members) < 2:
            continue
        members.sort(key=lambda k: (-live[k]["edges"], len(k), k))
        target = members[0]
        for src in members[1:]:
            seen_pairs.add((src, target))
            rows.append({
                "tier": "A_deterministic",
                "suggested_action": "same",
                "source_norm_key": src,
                "source_name": live[src]["name"],
                "source_edges": live[src]["edges"],
                "target_norm_key": target,
                "target_name": live[target]["name"],
                "target_edges": live[target]["edges"],
                "evidence_url": "",
                "evidence_note": f"identity_key={ki}",
                "decision": "",
            })

    # --- Tier B: shared top non-generic URL across live standard Filers ---
    by_url: dict[str, set[str]] = collections.defaultdict(set)
    for nk, rec in search.items():
        if nk not in live:
            continue
        for r in rec.get("results") or []:
            u = (r.get("url") or "").split("#")[0].rstrip("/")
            if not _is_generic_url(u):
                by_url[u].add(nk)
                break  # top specific URL per filer only

    # Drop any URL that attracts >12 distinct filers (almost certainly a generic directory/hub)
    for url, members_set in sorted(by_url.items(), key=lambda kv: -sum(live[k]["edges"] for k in kv[1])):
        if len(members_set) < 2 or len(members_set) > 12:
            continue
        members = sorted(members_set, key=lambda k: (-live[k]["edges"], k))
        target = members[0]
        tt = set(identity_key(live[target]["name"], "Organization").split())
        for src in members[1:]:
            if (src, target) in seen_pairs or (target, src) in seen_pairs:
                continue
            seen_pairs.add((src, target))
            st = set(identity_key(live[src]["name"], "Organization").split())
            overlap = len(st & tt) / max(1, min(len(st), len(tt)))
            is_wiki = "en.wikipedia.org/wiki/" in url.lower()
            tier = "B1_shared_url_high" if overlap >= 0.5 else "B2_shared_url_review"
            rows.append({
                "tier": tier,
                "suggested_action": "same_verify" if tier == "B1_shared_url_high" else "review",
                "source_norm_key": src,
                "source_name": live[src]["name"],
                "source_edges": live[src]["edges"],
                "target_norm_key": target,
                "target_name": live[target]["name"],
                "target_edges": live[target]["edges"],
                "evidence_url": url,
                "evidence_note": f"overlap={overlap:.2f}" + (" wiki" if is_wiki else ""),
                "decision": "",
            })

    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--docket", default=None,
                    help="Scope candidate synthesis to live Filers in one docket")
    ap.add_argument("--out", type=Path, default=FILER_DIR / "review_worksheet.csv")
    args = ap.parse_args(argv)

    live = load_live_filers(docket=args.docket)
    search = load_search()
    rows = synthesize(live, search)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "tier", "suggested_action", "source_norm_key", "source_name", "source_edges",
        "target_norm_key", "target_name", "target_edges",
        "evidence_url", "evidence_note", "decision",
    ]
    with args.out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    counts = collections.Counter(r["tier"] for r in rows)
    print(f"Live standard non-law-firm Filers: {len(live):,} | searched: {len(search):,}")
    for tier in ("A_deterministic", "B1_shared_url_high", "B2_shared_url_review"):
        n = counts[tier]
        edges = sum(r["source_edges"] for r in rows if r["tier"] == tier)
        print(f"  {tier:22s}: {n:4d} rows ({edges:5d} source edges)")
    print(f"Worksheet written -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
