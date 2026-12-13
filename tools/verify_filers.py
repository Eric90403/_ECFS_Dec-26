#!/usr/bin/env python3
"""Parallelized, resumable Firecrawl identity verification for Standard-filing Filers (P1.3).

Read-only over Neo4j. Harvests all non-law-firm Standard-filing :Filer nodes
ordered highest-value first:
  tier 1  org_like       organization-keyword match (sorted by filing count DESC)
  tier 2  multi_filing   non-org with >=2 standard filings (sorted by filing count DESC)
  tier 3  single_filing  remaining single-filing standard filers

State under /mnt/data/_ECFS_/identity/filers/:
  filers.json    priority-ordered harvest from Neo4j
  search.jsonl   append-only O(1) crash-resumable search results (one JSON line/filer)
  pages.json     rebuilt from pages/*.md on disk (disk is source of truth)
  pages/*.md     Firecrawl /v2/batch/scrape markdown outputs

Usage:
  venv/bin/python tools/verify_filers.py harvest
  venv/bin/python tools/verify_filers.py search --tier 1 --workers 6
  venv/bin/python tools/verify_filers.py scrape --batch-size 100
  venv/bin/python tools/verify_filers.py report
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib import config  # noqa: E402
from lib.graph import run  # noqa: E402

OUT = config.DATA_ROOT / "identity" / "filers"
FC = Path("/home/eric/.hermes/skills/firecrawl/scripts/fc.py")

ORG_RE = re.compile(
    r"\b(INC|LLC|LLP|PLLC|CORP|CORPORATION|COMPANY|CO|LTD|ASSOC|ASSOCIATION|"
    r"ALLIANCE|COALITION|COUNCIL|COMMISSION|COMMITTEE|FOUNDATION|INSTITUTE|"
    r"UNIVERSITY|COLLEGE|SCHOOL|CITY|COUNTY|STATE|DEPARTMENT|BOARD|AUTHORITY|"
    r"BROADCAST|BROADCASTING|TELEVISION|TV|RADIO|MEDIA|COMMUNICATIONS|TELECOM|"
    r"WIRELESS|NETWORK|NETWORKS|CABLE|SATELLITE|SYSTEMS|TECHNOLOGIES|TECH|"
    r"GROUP|PARTNERS|HOLDINGS|ENTERPRISES|VENTURES|SERVICES|SOLUTIONS|CENTER|"
    r"SOCIETY|FEDERATION|UNION|LEAGUE|CHAMBER|CHURCH|MINISTRIES|HOSPITAL|"
    r"DISTRICT|POLICE|FIRE|PUBLIC|NATIONAL|AMERICAN|INTERNATIONAL|GLOBAL|"
    r"STATION|STATIONS|CHANNEL|LICENSEE|NEWS|PRESS|TRIBUNE|HEARST|NEXSTAR|"
    r"SINCLAIR|TEGNA|GRAY|SCRIPPS|FOX|CBS|NBC|ABC|PBS|NPR)\b", re.I
)

PROMOTE = (("en.wikipedia.org", 0), (".gov", 2), (".org", 3))
DEMOTE = (
    "yelp.com", "facebook.com", "twitter.com", "x.com", "linkedin.com",
    "instagram.com", "youtube.com", "tiktok.com", "pinterest.com",
    "whitepages.com", "spokeo.com", "beenverified.com", "radaris.com",
    "truepeoplesearch.com", "fastpeoplesearch.com", "yellowpages.com",
    "zoominfo.com", "dnb.com", "bizapedia.com", "opencorporates.com",
    "indeed.com", "glassdoor.com", "wikipedia.org/wiki/List",
)


def _url_rank(u: str) -> int:
    lu = (u or "").lower()
    for pat, rank in PROMOTE:
        if pat in lu:
            return rank
    for pat in DEMOTE:
        if pat in lu:
            return 8
    return 1  # likely the organization's own website


def _page_slug(u: str) -> str:
    return u.split("//")[-1].replace("/", "_")[:80]


def _index_disk(outdir: Path) -> dict[str, Path]:
    idx: dict[str, Path] = {}
    for p in outdir.glob("*.md"):
        cut = p.name.find("-")
        if cut != -1:
            idx[p.name[cut + 1:]] = p
    return idx


def _save_json(name: str, obj) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / (name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(OUT / name)


def _load_search() -> dict[str, dict]:
    p = OUT / "search.jsonl"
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


# ---------------------------------------------------------------- harvest

def cmd_harvest(args):
    rows = run("""
        MATCH (x:Filer)<-[:FILED_BY]-(f:Filing {kind:'standard'})
        WHERE x.kind IS NULL OR x.kind <> 'law_firm'
        RETURN x.norm_key AS norm_key, x.canonical_name AS name, count(DISTINCT f) AS filings
        ORDER BY filings DESC
    """)
    filers = []
    for r in rows:
        name = r["name"] or r["norm_key"]
        n = int(r["filings"])
        if ORG_RE.search(name) or ORG_RE.search(r["norm_key"]):
            tier = 1
        elif n >= 2:
            tier = 2
        else:
            tier = 3
        filers.append({
            "norm_key": r["norm_key"],
            "name": name,
            "filings": n,
            "tier": tier,
        })
    filers.sort(key=lambda x: (x["tier"], -x["filings"], x["norm_key"]))
    _save_json("filers.json", {"filers": filers})
    t1 = sum(1 for x in filers if x["tier"] == 1)
    t2 = sum(1 for x in filers if x["tier"] == 2)
    t3 = sum(1 for x in filers if x["tier"] == 3)
    print(f"harvest: {len(filers):,} standard filers -> tier1(org)={t1:,} | tier2(multi)={t2:,} | tier3(single)={t3:,}")
    print(f"         -> {OUT / 'filers.json'}")


# ---------------------------------------------------------------- search

def _search_one(item: dict) -> dict | None:
    name = item["name"]
    nk = item["norm_key"]
    q = f'"{name}"' if item["tier"] == 1 else f'"{name}" FCC'
    tmp = OUT / f"_one_{threading.get_ident()}.json"
    cmd = [sys.executable, str(FC), "search", q, "--limit", "5", "--json-out", str(tmp)]
    p = None
    for attempt in range(4):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            time.sleep(3 * (attempt + 1))
            continue
        if p.returncode == 0 and tmp.exists():
            break
        err = (p.stdout + p.stderr).lower()
        if "429" in err or "rate" in err or "timeout" in err or "502" in err or "503" in err:
            time.sleep(5 * (attempt + 1))
            continue
        break
    if not (p and p.returncode == 0 and tmp.exists()):
        tmp.unlink(missing_ok=True)
        return None
    try:
        d = json.loads(tmp.read_text())
    finally:
        tmp.unlink(missing_ok=True)
    web = (d.get("data") or {}).get("web") or []
    urls = [{"url": r["url"], "title": r.get("title", ""), "description": r.get("description", "")}
            for r in web if r.get("url")]
    urls.sort(key=lambda x: _url_rank(x["url"]))
    return {
        "norm_key": nk,
        "name": name,
        "tier": item["tier"],
        "filings": item["filings"],
        "query": q,
        "credits": d.get("creditsUsed") or 2,
        "results": urls,
    }


def cmd_search(args):
    fpath = OUT / "filers.json"
    if not fpath.exists():
        sys.exit("run `harvest` first")
    filers = json.loads(fpath.read_text())["filers"]
    done = _load_search()

    if args.tier != "all":
        t = int(args.tier)
        filers = [f for f in filers if f["tier"] == t]
    todo = [f for f in filers if f["norm_key"] not in done]
    if args.limit:
        todo = todo[:args.limit]
    if not todo:
        print(f"search: nothing to do ({len(done):,} already searched)")
        return

    OUT.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    ok = fail = credits = 0
    t0 = time.time()
    print(f"search: {len(todo):,} filers queued | workers={args.workers} | already_done={len(done):,}", flush=True)

    with (OUT / "search.jsonl").open("a") as fh:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(_search_one, item) for item in todo]
            for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                rec = fut.result()
                with lock:
                    if rec is None:
                        fail += 1
                    else:
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        fh.flush()
                        ok += 1
                        credits += rec.get("credits", 2)
                if i % 25 == 0 or i == len(todo):
                    rate = i / max(0.1, time.time() - t0)
                    print(f"  [{i}/{len(todo)}] ok={ok} fail={fail} ~{credits}cr ({rate:.1f}/s)", flush=True)

    print(f"search complete: ok={ok:,} fail={fail:,} ~{credits:,} credits -> {OUT / 'search.jsonl'}")


# ---------------------------------------------------------------- scrape

def cmd_scrape(args):
    search = _load_search()
    if not search:
        sys.exit("run `search` first")
    outdir = OUT / "pages"
    outdir.mkdir(parents=True, exist_ok=True)
    disk = _index_disk(outdir)

    pages: dict[str, dict] = {}
    want_by_url: dict[str, list[str]] = {}
    for nk, rec in search.items():
        in_tier = (args.tier == "all" or rec.get("tier") == int(args.tier))
        for r in rec.get("results") or []:
            u = r["url"]
            hit = disk.get(_page_slug(u) + ".md")
            if hit:
                pages[nk] = {"url": u, "file": hit.name, "chars": hit.stat().st_size}
            elif in_tier:
                want_by_url.setdefault(u, []).append(nk)
            break
    _save_json("pages.json", pages)

    if getattr(args, "reindex_only", False):
        print(f"reindex: {len(pages):,}/{len(search):,} searched filers matched on disk -> {OUT / 'pages.json'}")
        return

    urls_todo = list(want_by_url.keys())
    if args.limit:
        urls_todo = urls_todo[:args.limit]
    if not urls_todo:
        print(f"scrape: nothing to fetch ({len(pages):,} filers already have a page)")
        return

    chunk = args.batch_size
    print(f"scrape: {len(urls_todo):,} unique URLs to fetch in batches of {chunk}", flush=True)
    for i in range(0, len(urls_todo), chunk):
        part = urls_todo[i:i + chunk]
        cmd = [sys.executable, str(FC), "batch", *part, "--formats", "markdown", "--out-dir", str(outdir)]
        print(f"  batch {i // chunk + 1}/{(len(urls_todo) + chunk - 1) // chunk}: {len(part)} URLs ...", flush=True)
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if p.returncode != 0:
            err = (p.stderr or p.stdout)[-200:]
            print(f"    FAILED: {err}", flush=True)
            if "0 left" in err or "credits" in err.lower() or "402" in err:
                print("    stopping: Firecrawl credits exhausted", flush=True)
                break
            continue
        disk = _index_disk(outdir)
        for u in part:
            hit = disk.get(_page_slug(u) + ".md")
            if hit:
                for nk in want_by_url[u]:
                    pages[nk] = {"url": u, "file": hit.name, "chars": hit.stat().st_size}
        _save_json("pages.json", pages)

    print(f"scrape complete: {len(pages):,}/{len(search):,} searched filers have a page -> {OUT / 'pages.json'}")


# ---------------------------------------------------------------- report

def cmd_report(args):
    fpath = OUT / "filers.json"
    filers = json.loads(fpath.read_text())["filers"] if fpath.exists() else []
    search = _load_search()
    ppath = OUT / "pages.json"
    pages = json.loads(ppath.read_text()) if ppath.exists() else {}
    print(f"standard filers harvested : {len(filers):,}")
    print(f"  search evidence         : {len(search):,}  ({100*len(search)//max(len(filers),1)}%)")
    print(f"  page content            : {len(pages):,}  ({100*len(pages)//max(len(filers),1)}%)")
    for t, label in ((1, "tier1_org"), (2, "tier2_multi"), (3, "tier3_single")):
        tot = sum(1 for f in filers if f["tier"] == t)
        s_n = sum(1 for f in filers if f["tier"] == t and f["norm_key"] in search)
        p_n = sum(1 for f in filers if f["tier"] == t and f["norm_key"] in pages)
        print(f"    {label:14s}: {s_n:5,}/{tot:5,} searched | {p_n:5,} scraped")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("harvest", cmd_harvest), ("search", cmd_search),
                     ("scrape", cmd_scrape), ("report", cmd_report)):
        sp = sub.add_parser(name)
        sp.add_argument("--tier", default="all", choices=("all", "1", "2", "3"))
        sp.add_argument("--limit", type=int, default=0)
        sp.add_argument("--workers", type=int, default=6)
        sp.add_argument("--batch-size", type=int, default=100)
        sp.add_argument("--reindex-only", action="store_true")
        sp.set_defaults(fn=fn)
    a = ap.parse_args()
    a.fn(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
