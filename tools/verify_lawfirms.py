#!/usr/bin/env python3
"""Verify law-firm identities against the web (Brave Search + Wikipedia / Firecrawl), read-only.

WHY: ECFS stores law-firm names as free text typed by humans. Across the pulled
dockets there are ~955 real law-firm strings for what is a much smaller number of
actual firms (e.g. "Covington & Burling" + "Covington & Burling LLP"). Some
differences are typos, some are renames ("Wiley Rein & Fielding LLP" -> "Wiley
Rein LLP", 2008), some are dissolutions (Dow Lohnes -> Cooley, 2014). Only the
last two need external knowledge; this tool gathers that evidence.

Three phases, each resumable (state files under OUT):

  harvest   extract the law-firm strings from the raw ECFS pulls (no network)
  search    Brave Search (default, `pass show brave_api`) or Firecrawl /search -> candidate URLs
  scrape    0-credit Wikipedia MediaWiki API + guarded Firecrawl /batch/scrape (--proxy basic, no PDFs/DEMOTE)

Run `report` afterwards to summarise. Nothing here writes to Neo4j.

Usage:
  venv/bin/python tools/verify_lawfirms.py harvest
  venv/bin/python tools/verify_lawfirms.py search --provider brave --limit 20
  venv/bin/python tools/verify_lawfirms.py scrape --limit 60
  venv/bin/python tools/verify_lawfirms.py report
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lib import brave_search  # noqa: E402
from lib.normalize import is_junk_lawfirm as is_junk  # noqa: E402

RAW = Path("/mnt/data/_ECFS_/raw/ecfs-filings")
OUT = Path("/mnt/data/_ECFS_/identity/lawfirms")
FC = Path(os.environ.get("ECFS_FC_CLI", Path.home() / ".hermes" / "skills" / "firecrawl" / "scripts" / "fc.py")).expanduser()

# Identity evidence ranks in this order. Wikipedia carries the canonical name,
# founding, headquarters AND the rename/merger history; the firm's own site is
# next. Directories, social and aggregators are last — they are never the best
# source for identity, and the first run picked Yelp and Facebook pages for
# firms that had no Wikipedia entry.
PROMOTE = (("en.wikipedia.org", 0), (".gov", 3))
MID = ("chambers.com", "law360.com", "legal500.com")
DEMOTE = (
    "yelp.com", "facebook.com", "twitter.com", "x.com", "linkedin.com",
    "instagram.com", "youtube.com", "martindale.com", "lawyers.com", "avvo.com",
    "justia.com", "findlaw.com", "bcgsearch.com", "legistorm.com",
    "lawcrossing.com", "usnews.com", "indeed.com", "glassdoor.com",
    "bloomberg.com", "zoominfo.com", "dnb.com", "bizapedia.com",
    "opencorporates.com", "pitchbook.com", "crunchbase.com", "wikipedia.org/wiki/list",
)
GENERIC_SKIP = (
    "wikipedia.org/wiki/list_",
    "fcc.gov/ecfs", "fcc.gov/edocs", "apps.fcc.gov", "docs.fcc.gov",
    "federalregister.gov", "ecfr.gov", "govinfo.gov",
)


def _is_pdf_url(u: str) -> bool:
    path = urllib.parse.urlparse((u or "").strip()).path.lower()
    return path.endswith(".pdf") or ".pdf/" in path


def _url_rank(u: str) -> int:
    lu = (u or "").lower()
    if _is_pdf_url(lu):
        return 9
    for pat in DEMOTE:
        if pat in lu:
            return 8
    for pat, rank in PROMOTE:
        if pat in lu:
            return rank
    for pat in MID:
        if pat in lu:
            return 4
    return 2  # unknown domain — most likely the firm's own site


def is_scrapeable_url(u: str) -> bool:
    """Block PDFs, demoted social/directory domains, and generic hubs before scraping (D78)."""
    lu = (u or "").strip().lower()
    if not lu or not (lu.startswith("http://") or lu.startswith("https://")):
        return False
    if _is_pdf_url(lu):
        return False
    if any(pat in lu for pat in DEMOTE):
        return False
    if any(pat in lu for pat in GENERIC_SKIP):
        return False
    return True


def pick_scrape_url(results: list[dict]) -> str | None:
    for r in results or []:
        u = r.get("url") or ""
        if is_scrapeable_url(u):
            return u
    return None


def _page_slug(u: str) -> str:
    """fc.py's filename slug for a URL."""
    return u.split("//")[-1].replace("/", "_")[:80]


def _index_disk(outdir: Path) -> dict:
    """slug -> Path for every page on disk — the authoritative record.

    fc.py names files '{i:03d}-{slug}.md' (and wiki direct fetch names files
    'wiki-{slug}.md'); strip the prefix before the first '-' when matching.
    """
    idx = {}
    for p in outdir.glob("*.md"):
        nm = p.name
        cut = nm.find("-")
        if cut != -1:
            idx[nm[cut + 1:]] = p
    return idx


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


def _firms_filename(docket: str | None) -> str:
    return f"lawfirms_{docket}.json" if docket else "lawfirms.json"


# ---------------------------------------------------------------- harvest

def cmd_harvest(args):
    docket = getattr(args, "docket", None)
    lawfirms = collections.Counter()
    per_docket = collections.defaultdict(set)
    represents = collections.defaultdict(collections.Counter)

    dirs = [str(RAW / docket)] if docket else sorted(glob.glob(str(RAW / "*")))
    for d in dirs:
        if not os.path.isdir(d):
            continue
        dk = os.path.basename(d)
        files = [f for f in sorted(glob.glob(os.path.join(d, "*.jsonl")))
                 if os.path.getsize(f) > 0]
        if not files:
            continue
        seen_sids: set[str] = set()
        for fpath in files:
            with open(fpath, errors="replace") as fh:
                for line in fh:
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    sid = str(r.get("id_submission") or "")
                    if sid:
                        if sid in seen_sids:
                            continue
                        seen_sids.add(sid)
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

    fname = _firms_filename(docket)
    _save(fname, {"firms": rows, "junk": junk})
    print(f"harvest: {len(rows)} law-firm strings to verify, {len(junk)} filtered as non-firms")
    print(f"         {sum(lawfirms.values())} filing->lawfirm references across {len(per_docket)} dockets")
    print(f"         -> {OUT / fname}")


# ---------------------------------------------------------------- search

def cmd_search(args):
    fname = _firms_filename(getattr(args, "docket", None))
    data = _state(fname, None)
    if not data:
        sys.exit("run `harvest` first")
    firms = data["firms"]
    results = _state("search.json", {})
    todo = [f for f in firms if f["name"] not in results]
    if args.limit:
        todo = todo[:args.limit]

    provider = getattr(args, "provider", "brave")
    if provider == "brave" and todo:
        brave_search.get_api_key()

    credits = 0
    for i, f in enumerate(todo, 1):
        name = f["name"]
        q = f'"{name}" law firm'
        if provider == "brave":
            try:
                urls = brave_search.web_search(q, count=5)
            except Exception as exc:
                print(f"  [{i}/{len(todo)}] FAILED {name!r}: {exc}")
                continue
        else:
            tmp = OUT / "_one.json"
            cmd = [sys.executable, str(FC), "search", q, "--limit", "5", "--json-out", str(tmp)]
            p = None
            for attempt in range(3):
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
                if p.returncode == 0 and tmp.exists():
                    break
                if "429" in (p.stdout + p.stderr) or "rate" in (p.stdout + p.stderr).lower():
                    time.sleep(5 * (attempt + 1))
                    continue
                break
            if not (p and p.returncode == 0 and tmp.exists()):
                print(f"  [{i}/{len(todo)}] FAILED {name!r}: {((p.stderr or p.stdout) if p else '')[-160:]}")
                continue
            d = json.loads(tmp.read_text())
            tmp.unlink(missing_ok=True)
            web = (d.get("data") or {}).get("web") or []
            credits += d.get("creditsUsed") or 2
            urls = [
                {"url": r["url"], "title": r.get("title", ""), "description": r.get("description", "")}
                for r in web if r.get("url")
            ]

        urls.sort(key=lambda x: _url_rank(x["url"]))
        results[name] = {
            "filings": f["filings"],
            "query": q,
            "provider": provider,
            "results": urls,
        }
        _save("search.json", results)
        print(f"  [{i}/{len(todo)}] {name!r} -> {len(urls)} results ({provider})")

    print(f"\nsearch ({provider}): {len(todo)} firms queried, fc_credits={credits}")
    print(f"        {len(results)}/{len(firms)} firms have search evidence")
    print(f"        -> {OUT / 'search.json'}")


# ---------------------------------------------------------------- scrape

def cmd_scrape(args):
    """Fetch one high-priority scrapeable URL per firm.

    Wikipedia URLs are fetched via the zero-credit MediaWiki API; non-Wikipedia
    firm sites are batch-scraped via Firecrawl with `--proxy basic` (skipping
    PDFs, demoted directories, and generic hubs).
    """
    search = _state("search.json", None)
    if not search:
        sys.exit("run `search` first")
    docket = getattr(args, "docket", None)
    scoped_names: set[str] | None = None
    if docket:
        ddata = _state(_firms_filename(docket), None)
        if ddata:
            scoped_names = {f["name"] for f in ddata.get("firms", [])}
    outdir = OUT / "pages"
    outdir.mkdir(parents=True, exist_ok=True)

    disk = _index_disk(outdir)
    pages: dict[str, dict] = dict(_state("pages.json", {})) if docket else {}
    want_wiki: dict[str, list[str]] = {}
    want_fc: dict[str, list[str]] = {}
    skipped = 0

    for name, rec in search.items():
        if scoped_names is not None and name not in scoped_names:
            continue
        u = pick_scrape_url(rec.get("results") or [])
        if not u:
            for r in rec.get("results") or []:
                hit = disk.get(_page_slug(r.get("url", "")) + ".md")
                if hit:
                    pages[name] = {"url": r["url"], "file": hit.name, "chars": hit.stat().st_size}
                    break
            else:
                if rec.get("results"):
                    skipped += 1
            continue
        hit = disk.get(_page_slug(u) + ".md")
        if hit:
            pages[name] = {"url": u, "file": hit.name, "chars": hit.stat().st_size}
        elif brave_search.wikipedia_title_from_url(u):
            want_wiki.setdefault(u, []).append(name)
        else:
            want_fc.setdefault(u, []).append(name)
    _save("pages.json", pages)

    wiki_urls = list(want_wiki.keys())
    if args.limit:
        wiki_urls = wiki_urls[:args.limit]
    if wiki_urls:
        print(f"scrape(wiki-direct, 0 credits): {len(wiki_urls)} Wikipedia articles ...")
        fetched = 0
        for u in wiki_urls:
            txt = brave_search.fetch_wikipedia_text(u)
            if txt:
                fname = f"wiki-{_page_slug(u)}.md"
                fpath = outdir / fname
                fpath.write_text(txt)
                sz = fpath.stat().st_size
                for nm in want_wiki[u]:
                    pages[nm] = {"url": u, "file": fname, "chars": sz}
                fetched += 1
        _save("pages.json", pages)
        print(f"  wiki-direct: {fetched}/{len(wiki_urls)} saved (0 Firecrawl credits)")

    fc_urls = list(want_fc.keys())
    if args.limit:
        fc_urls = fc_urls[:max(0, args.limit - len(wiki_urls))]

    if not fc_urls:
        print(f"scrape: {len(pages)}/{len(search)} firms have a page (skipped {skipped} PDF/demoted/generic)")
        return

    if getattr(args, "wiki_only", False):
        print(f"scrape: {len(fc_urls)} non-Wikipedia firm URLs skipped (--wiki-only)")
        return

    chunk = getattr(args, "batch_size", 0) or 100
    print(f"scrape(firecrawl, proxy=basic): {len(fc_urls)} unique URLs in batches of {chunk} (skipped {skipped} PDF/demoted)")
    for i in range(0, len(fc_urls), chunk):
        part = fc_urls[i:i + chunk]
        cmd = [
            sys.executable, str(FC), "batch", *part,
            "--formats", "markdown", "--proxy", "basic", "--out-dir", str(outdir),
        ]
        print(f"  batch {i // chunk + 1}: {len(part)} URLs ...")
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if p.returncode != 0:
            err = (p.stderr or p.stdout)[-200:]
            print(f"    FAILED: {err}")
            if "0 left" in err or "credits" in err.lower() or "402" in err:
                print("    stopping: Firecrawl credits exhausted")
                break
            continue
        disk = _index_disk(outdir)
        for u in part:
            hit = disk.get(_page_slug(u) + ".md")
            if hit:
                for nm in want_fc[u]:
                    pages[nm] = {"url": u, "file": hit.name, "chars": hit.stat().st_size}
        _save("pages.json", pages)

    print(f"scrape: {len(pages)}/{len(search)} firms have a page")
    print(f"        -> {OUT / 'pages.json'}")


# ---------------------------------------------------------------- report

def cmd_report(args):
    search = _state("search.json", {})
    pages = _state("pages.json", {})
    fname = _firms_filename(getattr(args, "docket", None))
    data = _state(fname, {"firms": [], "junk": []})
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


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("harvest", cmd_harvest), ("search", cmd_search),
                     ("scrape", cmd_scrape), ("report", cmd_report),
                     ("all", cmd_all)):
        sp = sub.add_parser(name)
        sp.add_argument("--docket", default=None,
                        help="Scope harvest/search/scrape/report to one docket without clobbering lawfirms.json")
        sp.add_argument("--provider", default="brave", choices=("brave", "firecrawl"))
        sp.add_argument("--wiki-only", action="store_true",
                        help="Fetch Wikipedia pages via MediaWiki API only (0 Firecrawl credits)")
        sp.add_argument("--batch-size", type=int, default=100)
        sp.add_argument("--limit", type=int, default=0)
        sp.set_defaults(fn=fn)
    return ap


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
