#!/usr/bin/env python3
"""Verify law-firm identities against the web (Firecrawl), read-only over the graph.

WHY: ECFS stores law-firm names as free text typed by humans. Across the pulled
dockets there are ~955 real law-firm strings for what is a much smaller number of
actual firms (e.g. "Covington & Burling" + "Covington & Burling LLP"). Some
differences are typos, some are renames ("Wiley Rein & Fielding LLP" -> "Wiley
Rein LLP", 2008), some are dissolutions (Dow Lohnes -> Cooley, 2014). Only the
last two need external knowledge; this tool gathers that evidence.

Three phases, each resumable (state files under OUT):

  harvest   extract the law-firm strings from the raw ECFS pulls (no network)
  search    Firecrawl /search per firm -> candidate URLs (2 credits per firm)
  scrape    Firecrawl /batch/scrape the collected URLs (1 credit per page)

Run `report` afterwards to summarise. Nothing here writes to Neo4j.

Usage:
  venv/bin/python tools/verify_lawfirms.py harvest
  venv/bin/python tools/verify_lawfirms.py search --limit 20
  venv/bin/python tools/verify_lawfirms.py scrape --limit 60
  venv/bin/python tools/verify_lawfirms.py report
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = Path("/mnt/data/_ECFS_/raw/ecfs-filings")
OUT = Path("/mnt/data/_ECFS_/identity/lawfirms")
FC = Path("/home/eric/.hermes/skills/firecrawl/scripts/fc.py")

# ECFS puts non-firms in lawfirms[]: the Commission itself, bureaus, placeholders,
# and government legal offices (which are not retained counsel).
JUNK = re.compile(
    r"^(FCC|Federal Communications Commission|None|N/A|NA|N\.A\.|n\.a|none|-|"
    r".*Bureau|Office of .*|.*Attorney General.*)$", re.I)

# Fragments that survive when ECFS splits a multi-firm string, plus stray
# contact details. Observed in the real data: ',', '---', 'and Johnson',
# '1818 N ST NW', '1400 16th St NW', '60074 5747'.
# Deliberately does NOT catch all-letter acronyms (MMTC, APTS, ACLU, IPR are real).
FRAGMENT = re.compile(
    r"^[^A-Za-z]*$"                                        # no letters at all
    r"|^and\s"                                             # leading 'and ' -> split fragment
    r"|^\d+\s+\S+\s+(st|street|ave|avenue|blvd|rd|dr)\b"   # street address
    r"|^\d+\s+\S+\s+(nw|ne|sw|se)\b", re.I)                # quadrant address


def is_junk(name: str) -> bool:
    n = (name or "").strip()
    return bool(JUNK.match(n) or FRAGMENT.match(n))

# Sources that reliably carry a firm's canonical identity, in priority order.
PRIORITY = (
    ("en.wikipedia.org", 0),
    (".gov", 3),
    ("linkedin.com", 4),
    ("bloomberg.com", 4),
    ("chambers", 4),
    ("law360", 4),
)


def _state(name: str, default):
    p = OUT / name
    if p.exists():
        return json.loads(p.read_text())
    return default


def _save(name: str, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / (name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(OUT / name)


def _url_rank(u: str) -> int:
    for pat, rank in PRIORITY:
        if pat in u:
            return rank
    return 2  # unknown but non-priority: better than social, worse than wiki


# ---------------------------------------------------------------- harvest

def cmd_harvest(args):
    lawfirms = collections.Counter()
    per_docket = collections.defaultdict(set)
    represents = collections.defaultdict(collections.Counter)

    for d in sorted(glob.glob(str(RAW / "*"))):
        if not os.path.isdir(d):
            continue
        dk = os.path.basename(d)
        files = [f for f in sorted(glob.glob(os.path.join(d, "*.jsonl")))
                 if os.path.getsize(f) > 0]
        if not files:
            continue
        for line in open(files[-1]):
            try:
                r = json.loads(line)
            except Exception:
                continue
            fls = [(x.get("name") if isinstance(x, dict) else str(x))
                   for x in (r.get("filers") or [])]
            for lf in (r.get("lawfirms") or []):
                nm = lf.get("name") if isinstance(lf, dict) else str(lf)
                if not nm:
                    continue
                lawfirms[nm] += 1
                per_docket[dk].add(nm)
                for fl in fls:
                    if fl:
                        represents[nm][fl] += 1

    junk = sorted(n for n in lawfirms if is_junk(n))
    real = {n: c for n, c in lawfirms.items() if not is_junk(n)}
    rows = [{
        "name": n,
        "filings": c,
        "dockets": sorted(dk for dk in per_docket if n in per_docket[dk]),
        "represents": [f for f, _ in represents[n].most_common(8)],
    } for n, c in sorted(real.items(), key=lambda x: -x[1])]

    _save("lawfirms.json", {"firms": rows, "junk": junk})
    print(f"harvest: {len(rows)} law-firm strings to verify, {len(junk)} filtered as non-firms")
    print(f"         {sum(lawfirms.values())} filing->lawfirm references across {len(per_docket)} dockets")
    print(f"         -> {OUT / 'lawfirms.json'}")


# ---------------------------------------------------------------- search

def cmd_search(args):
    data = _state("lawfirms.json", None)
    if not data:
        sys.exit("run `harvest` first")
    firms = data["firms"]
    results = _state("search.json", {})
    todo = [f for f in firms if f["name"] not in results]
    if args.limit:
        todo = todo[:args.limit]

    credits = 0
    for i, f in enumerate(todo, 1):
        name = f["name"]
        tmp = OUT / "_one.json"
        q = f'"{name}" law firm'
        cmd = [sys.executable, str(FC), "search", q, "--limit", "5", "--json-out", str(tmp)]
        for attempt in range(3):
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            if p.returncode == 0 and tmp.exists():
                break
            if "429" in (p.stdout + p.stderr) or "rate" in (p.stdout + p.stderr).lower():
                time.sleep(5 * (attempt + 1))
                continue
            break
        if not (p.returncode == 0 and tmp.exists()):
            print(f"  [{i}/{len(todo)}] FAILED {name!r}: {(p.stderr or p.stdout)[-160:]}")
            continue
        d = json.loads(tmp.read_text())
        tmp.unlink(missing_ok=True)
        web = (d.get("data") or {}).get("web") or []
        credits += d.get("creditsUsed") or 2
        urls = []
        for r in web:
            u = r.get("url")
            if u:
                urls.append({"url": u, "title": r.get("title", ""),
                             "description": r.get("description", "")})
        urls.sort(key=lambda x: _url_rank(x["url"]))
        results[name] = {"filings": f["filings"], "query": q, "results": urls}
        _save("search.json", results)
        print(f"  [{i}/{len(todo)}] {name!r} -> {len(urls)} results")

    print(f"\nsearch: {len(todo)} firms queried, ~{credits} credits")
    print(f"        {len(results)}/{len(firms)} firms have search evidence")
    print(f"        -> {OUT / 'search.json'}")


# ---------------------------------------------------------------- scrape

def cmd_scrape(args):
    """Batch-scrape the top URLs per firm. Prefers wikipedia + official site."""
    search = _state("search.json", None)
    if not search:
        sys.exit("run `search` first")
    pages = _state("pages.json", {})
    outdir = OUT / "pages"
    outdir.mkdir(parents=True, exist_ok=True)

    def _fc_name(u):
        """fc.py's filename for a URL: '{i:03d}-{slug}.md'."""
        return "-" + u.split("//")[-1].replace("/", "_")[:80] + ".md"

    # One URL per firm: the highest-priority result. If we already hold the page
    # from an earlier run, record it and move on — never re-spend credits.
    on_disk = {p.name: p for p in outdir.glob("*.md")}
    want = {}
    for name, rec in search.items():
        if name in pages:
            continue
        for r in rec["results"]:
            u = r["url"]
            hit = next((p for fn, p in on_disk.items() if fn.endswith(_fc_name(u))), None)
            if hit:
                pages[name] = {"url": u, "file": hit.name, "chars": hit.stat().st_size}
                break
            want[name] = u
            break
    _save("pages.json", pages)

    todo = list(want.items())
    if args.limit:
        todo = todo[:args.limit]
    if not todo:
        print(f"scrape: nothing to fetch ({len(pages)} firms already have a page)")
        return

    urls = [u for _, u in todo]
    cmd = [sys.executable, str(FC), "batch", *urls, "--formats", "markdown",
           "--out-dir", str(outdir)]
    print(f"scrape: batch of {len(urls)} URLs ...")
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if p.returncode != 0:
        sys.exit(f"batch scrape failed: {(p.stderr or p.stdout)[-400:]}")

    # fc.py writes "{i:03d}-{slug}.md" where slug = url.split("//")[-1].replace("/","_")[:80]
    on_disk = {p.name: p for p in outdir.glob("*.md")}
    got = 0
    for name, u in todo:
        target = "-" + u.split("//")[-1].replace("/", "_")[:80] + ".md"
        hit = next((p for fn, p in on_disk.items() if fn.endswith(target)), None)
        if hit:
            pages[name] = {"url": u, "file": hit.name, "chars": hit.stat().st_size}
            got += 1
        else:
            print(f"    no page returned for {name!r}")
    _save("pages.json", pages)
    print(f"scrape: {got}/{len(todo)} pages captured (~{len(urls)} credits)")
    print(f"        -> {OUT / 'pages.json'}")


# ---------------------------------------------------------------- report

def cmd_report(args):
    search = _state("search.json", {})
    pages = _state("pages.json", {})
    data = _state("lawfirms.json", {"firms": [], "junk": []})
    total = len(data["firms"])
    print(f"law firms to verify : {total}")
    print(f"  search evidence   : {len(search)}  ({100*len(search)//max(total,1)}%)")
    print(f"  page content      : {len(pages)}  ({100*len(pages)//max(total,1)}%)")
    print(f"  filtered as junk  : {len(data['junk'])}")
    print()
    print("sample (highest filing counts):")
    for f in data["firms"][:8]:
        n = f["name"]
        s = search.get(n, {}).get("results", [])
        print(f"  {f['filings']:>4}  {n[:46]:<46} -> {s[0]['url'][:52] if s else '(no search yet)'}")


def cmd_all(args):
    """Full run: harvest -> search -> scrape -> report. The repo-resident
    entry point, so no shell driver is needed outside version control."""
    cmd_harvest(args)
    print()
    cmd_search(args)
    print()
    cmd_scrape(args)
    print()
    cmd_report(args)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("harvest", cmd_harvest), ("search", cmd_search),
                     ("scrape", cmd_scrape), ("report", cmd_report),
                     ("all", cmd_all)):
        sp = sub.add_parser(name)
        sp.add_argument("--limit", type=int, default=0)
        sp.set_defaults(fn=fn)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
