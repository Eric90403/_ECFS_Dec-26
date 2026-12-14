#!/usr/bin/env python3
"""Synthesize law-firm identity candidates from Firecrawl evidence (P1.2).

Read-only over Neo4j and /mnt/data/_ECFS_/identity/lawfirms/. Produces a
structured CSV worksheet grouping live Filer {kind:'law_firm'} nodes into:

  Tier A  suffix_punctuation  nodes that collapse under dotted-suffix/PLLC folding
  Tier B  shared_url          distinct live norm_keys sharing an exact scraped URL
  Tier C  lineage_signal      single-node firms whose scraped page mentions a
                              rename, merger, or dissolution (e.g. Dow Lohnes -> Cooley)

Nothing here mutates Neo4j or aliases.csv. Owner reviews the worksheet before
any alias/merge or lineage edge is applied.

Usage:
  venv/bin/python tools/synthesize_lawfirms.py
  venv/bin/python tools/synthesize_lawfirms.py --out /mnt/data/_ECFS_/identity/lawfirms/review_worksheet.csv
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
from lib.normalize import normalize_name  # noqa: E402

LAWFIRM_DIR = config.DATA_ROOT / "identity" / "lawfirms"

# Fold dotted legal suffixes (L.L.P., P.C., P.L.L.C., P.L.C., L.L.C., P.A.)
# and trailing PLLC that v1 normalize_name() currently leaves behind.
_DOTTED_SUFFIX = re.compile(r"\b(P\s+L\s+L\s+C|L\s+L\s+P|L\s+L\s+C|P\s+L\s+C|P\s+C|P\s+A|PLLC)\b$")
_LINEAGE_RE = re.compile(
    r"([^.\n]{0,120}\b(?:merged (?:with|into)|combined with|acquired by|"
    r"dissolved|formerly known as|renamed|changed its name to|succeeded by|"
    r"closed its doors|spun off)[^.\n]{0,160}\.)",
    re.I,
)


def strict_lawfirm_key(norm_key: str) -> str:
    """Apply PLLC + spaced-dotted-suffix folding to an existing v1 norm_key."""
    s = (norm_key or "").strip()
    while True:
        nxt = _DOTTED_SUFFIX.sub("", s).strip()
        if nxt == s or not nxt:
            return s
        s = nxt


def _clean_snippet(text: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # strip markdown links
    s = re.sub(r"\s+", " ", s).strip()
    return s[:260]


def _extract_lineage(md_path: Path) -> str:
    if not md_path.exists():
        return ""
    text = md_path.read_text(errors="replace")[:25_000]
    m = _LINEAGE_RE.search(text)
    return _clean_snippet(m.group(1)) if m else ""


def load_live_lawfirms(docket: str | None = None) -> dict[str, dict]:
    if docket:
        rows = run("""
            MATCH (x:Filer {kind: 'law_firm'})<-[r:REPRESENTED_BY]-(f:Filing)-[:FILED_IN]->(:Proceeding {bureau_id: $docket})
            RETURN x.norm_key AS nk, x.canonical_name AS name, count(r) AS edges
            ORDER BY edges DESC
        """, docket=docket)
    else:
        rows = run("""
            MATCH (x:Filer {kind: 'law_firm'})<-[r:REPRESENTED_BY]-(:Filing)
            RETURN x.norm_key AS nk, x.canonical_name AS name, count(r) AS edges
            ORDER BY edges DESC
        """)
    return {r["nk"]: {"nk": r["nk"], "name": r["name"], "edges": r["edges"]} for r in rows}


_GENERIC_LF_URLS = (
    "wikipedia.org/wiki/list_", "fcc.gov/ecfs", "fcc.gov/edocs", "apps.fcc.gov",
    "docs.fcc.gov", "federalregister.gov", "ecfr.gov", "linkedin.com",
    "facebook.com", "twitter.com", "x.com", "yelp.com", "martindale.com",
    "lawyers.com", "avvo.com", "justia.com", "findlaw.com", "bloomberg.com",
)


def _top_search_url(rec: dict) -> str:
    for r in (rec or {}).get("results") or []:
        u = (r.get("url") or "").split("#")[0].rstrip("/")
        lu = u.lower()
        if not lu or lu.endswith(".pdf"):
            continue
        if any(pat in lu for pat in _GENERIC_LF_URLS):
            continue
        return u
    return ""


def synthesize(
    live: dict[str, dict],
    pages: dict[str, dict],
    pages_dir: Path,
    search: dict[str, dict] | None = None,
) -> list[dict]:
    rows: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()

    # Map live norm_key -> best scraped (url, file), falling back to search.json top URL
    nk_evidence: dict[str, tuple[str, str]] = {}
    for raw, info in pages.items():
        nk = normalize_name(raw)
        if nk in live and nk not in nk_evidence:
            nk_evidence[nk] = (info.get("url", ""), info.get("file", ""))
    for raw, rec in (search or {}).items():
        nk = normalize_name(raw)
        if nk in live and nk not in nk_evidence:
            u = _top_search_url(rec)
            if u:
                nk_evidence[nk] = (u, "")

    # --- Tier A: deterministic suffix/punctuation collisions (PLLC + dotted suffixes) ---
    by_strict: dict[str, list[str]] = collections.defaultdict(list)
    for nk in live:
        by_strict[strict_lawfirm_key(nk)].append(nk)

    for sk, members in sorted(by_strict.items(), key=lambda kv: -sum(live[k]["edges"] for k in kv[1])):
        if len(members) < 2:
            continue
        members.sort(key=lambda k: (-live[k]["edges"], len(k)))
        target = members[0]
        for src in members[1:]:
            seen_pairs.add((src, target))
            url, _ = nk_evidence.get(src) or nk_evidence.get(target) or ("", "")
            rows.append({
                "tier": "A_suffix_punct",
                "suggested_action": "same",
                "source_norm_key": src,
                "source_name": live[src]["name"],
                "source_edges": live[src]["edges"],
                "target_norm_key": target,
                "target_name": live[target]["name"],
                "target_edges": live[target]["edges"],
                "evidence_url": url,
                "evidence_snippet": f"strict_key={sk}",
                "decision": "",
            })

    # --- Tier B: distinct live norm_keys sharing an exact scraped or top search URL ---
    by_url: dict[str, set[str]] = collections.defaultdict(set)
    url_file: dict[str, str] = {}
    for nk, (raw_url, fname) in nk_evidence.items():
        url = (raw_url or "").rstrip("/")
        if nk in live and url:
            by_url[url].add(nk)
            if fname:
                url_file[url] = fname

    for url, members_set in sorted(by_url.items(), key=lambda kv: -sum(live[k]["edges"] for k in kv[1])):
        if len(members_set) < 2:
            continue
        members = sorted(members_set, key=lambda k: (-live[k]["edges"], k))
        target = members[0]
        snippet = _extract_lineage(pages_dir / url_file[url]) if url in url_file else ""
        for src in members[1:]:
            if (src, target) in seen_pairs or (target, src) in seen_pairs:
                continue
            seen_pairs.add((src, target))
            # Distinguish obvious prefix/typo vs. rename/merger
            st, tt = set(strict_lawfirm_key(src).split()), set(strict_lawfirm_key(target).split())
            overlap = len(st & tt) / max(1, min(len(st), len(tt)))
            action = "same_verify" if overlap >= 0.6 else "review_lineage"
            rows.append({
                "tier": "B_shared_url",
                "suggested_action": action,
                "source_norm_key": src,
                "source_name": live[src]["name"],
                "source_edges": live[src]["edges"],
                "target_norm_key": target,
                "target_name": live[target]["name"],
                "target_edges": live[target]["edges"],
                "evidence_url": url,
                "evidence_snippet": snippet or "shared scraped URL",
                "decision": "",
            })

    # --- Tier C: single-node firms with explicit rename/merger/dissolution in scraped page ---
    already_src = {r["source_norm_key"] for r in rows}
    for nk, info in sorted(live.items(), key=lambda kv: -kv[1]["edges"]):
        if nk in already_src or nk not in nk_evidence:
            continue
        url, fname = nk_evidence[nk]
        if not fname:
            continue
        snippet = _extract_lineage(pages_dir / fname)
        if snippet:
            rows.append({
                "tier": "C_lineage_signal",
                "suggested_action": "review_lineage",
                "source_norm_key": nk,
                "source_name": info["name"],
                "source_edges": info["edges"],
                "target_norm_key": "",
                "target_name": "",
                "target_edges": 0,
                "evidence_url": url,
                "evidence_snippet": snippet,
                "decision": "",
            })

    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--docket", default=None,
                    help="Scope candidate synthesis to live law firms in one docket")
    ap.add_argument("--out", type=Path, default=LAWFIRM_DIR / "review_worksheet.csv")
    args = ap.parse_args(argv)

    live = load_live_lawfirms(docket=args.docket)
    ppath = LAWFIRM_DIR / "pages.json"
    pages = json.loads(ppath.read_text()) if ppath.exists() else {}
    spath = LAWFIRM_DIR / "search.json"
    search = json.loads(spath.read_text()) if spath.exists() else {}
    rows = synthesize(live, pages, LAWFIRM_DIR / "pages", search=search)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "tier", "suggested_action", "source_norm_key", "source_name", "source_edges",
        "target_norm_key", "target_name", "target_edges",
        "evidence_url", "evidence_snippet", "decision",
    ]
    with args.out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    counts = collections.Counter(r["tier"] for r in rows)
    print(f"Live law_firm nodes: {len(live)}")
    for tier, n in sorted(counts.items()):
        edges = sum(r["source_edges"] for r in rows if r["tier"] == tier)
        print(f"  {tier:18s}: {n:4d} rows ({edges:5d} source edges)")
    print(f"Worksheet written -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
