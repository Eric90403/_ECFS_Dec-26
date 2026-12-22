#!/usr/bin/env python3
"""Parallelized, resumable web identity verification for Standard-filing Filers (P1.3, D78).

Read-only over Neo4j. Harvests non-law-firm Standard-filing :Filer nodes ordered
highest-value first:
  tier 1  org_or_represented  organization-keyword match OR represented by counsel
                              (sorted by filing count DESC)
  tier 2  multi_filing        remaining non-org with >=2 standard filings
  tier 3  single_filing       remaining single-filing standard filers

Search defaults to Brave Search (`--provider brave`, `pass show brave_api`) scoped
to Tier 1 organizations and skipping private-citizen person names unless
`--include-persons` is explicitly passed (D78).

Scrape defaults to zero-credit Wikipedia MediaWiki API extracts only, because
`tools/synthesize_filers.py` consumes search URLs only (`search.jsonl`). Sending
non-Wikipedia URLs to Firecrawl requires explicit `--confirm-firecrawl`, always
uses `--proxy basic`, and blocks `.pdf`, demoted, and generic URLs.

State under /mnt/data/_ECFS_/identity/filers/:
  filers.json    priority-ordered harvest from Neo4j
  search.jsonl   append-only O(1) crash-resumable search results (one JSON line/filer)
  pages.json     rebuilt from pages/*.md on disk (disk is source of truth)
  pages/*.md     Wikipedia MediaWiki / Firecrawl markdown outputs

Usage:
  venv/bin/python tools/verify_filers.py harvest
  venv/bin/python tools/verify_filers.py search --tier 1 --provider brave --workers 8
  venv/bin/python tools/verify_filers.py scrape --tier 1
  venv/bin/python tools/verify_filers.py report
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib import brave_search, config  # noqa: E402
from lib.graph import run  # noqa: E402

OUT = config.DATA_ROOT / "identity" / "filers"
FC = Path(os.environ.get("ECFS_FC_CLI", Path.home() / ".hermes" / "skills" / "firecrawl" / "scripts" / "fc.py")).expanduser()

ORG_RE = re.compile(
    r"(?:\b(?:INC|INCORPORATED|LLC|LLP|PLLC|CORP|CORPORATION|COMPANY|COMPANIES|CO|LTD|"
    r"LIMITED|ASSOC|ASSOCIATION|ALLIANCE|COALITION|COUNCIL|COMMISSION|COMMITTEE|CONFERENCE|"
    r"FOUNDATION|INSTITUTE|UNIVERSITY|COLLEGE|SCHOOL|CITY|COUNTY|STATE|DEPARTMENT|DIVISION|"
    r"BOARD|AUTHORITY|OFFICE|BUREAU|AGENCY|MINISTRY|GOVERNMENT|MUNICIPAL|GUILD|"
    r"BROADCAST|BROADCASTING|BROADCASTERS|TELECASTING|TELEVISION|TV|RADIO|MEDIA|ENTERTAINMENT|"
    r"COMMUNICATIONS|TELECOM|TELECOMMUNICATIONS|WIRELESS|MOBILE|FREQUENCY|SPECTRUM|TELESIS|"
    r"NETWORK|NETWORKS|CABLE|SATELLITE|SYSTEMS|TECHNOLOGIES|TECHNOLOGY|TECH|ELECTRONICS|"
    r"ELECTRIC|ENERGY|POWER|GROUP|PARTNERS|HOLDINGS|ENTERPRISES|VENTURES|SERVICES|SOLUTIONS|"
    r"CENTER|CONSULTANTS|CONSULTING|LABORATORIES|LABS|INDUSTRIES|MANUFACTURING|"
    r"SOCIETY|FEDERATION|UNION|LEAGUE|CHAMBER|CHURCH|MINISTRIES|HOSPITAL|"
    r"DISTRICT|POLICE|FIRE|PUBLIC|NATIONAL|AMERICAN|INTERNATIONAL|GLOBAL|"
    r"STATION|STATIONS|CHANNEL|LICENSEE|NEWS|PRESS|TRIBUNE|HEARST|NEXSTAR|"
    r"SINCLAIR|TEGNA|GRAY|SCRIPPS|FOX|CBS|NBC|ABC|PBS|NPR|AT&T|VIACOM|COMCAST|"
    r"VERIZON|SPRINT|T-MOBILE|DISH|ECHOSTAR|CHARTER|COX|DIRECTV|SIRIUS|XM)\b|"
    r"\b(?:L\.L\.C\.|L\.L\.P\.|P\.L\.L\.C\.|P\.C\.))",
    re.I,
)

_JUNK_FILER_EXACT = {
    "", "A", "NONE", "N/A", "NA", "UNKNOWN", "ANONYMOUS", "NUMEROUS",
    "UNDEFINED", "UNDEFINED UNDEFINED", "NULL", "TEST", "SELF", "INDIVIDUAL",
    "CITIZEN", "CONCERNED CITIZEN", "PUBLIC", "VARIOUS", "MULTIPLE",
}

_PERSON_NAME_RE = re.compile(
    r"^[A-Za-z][A-Za-z.'-]{1,24}(?:\s+[A-Za-z]\.?)?\s+[A-Za-z][A-Za-z.'-]{1,28}"
    r"(?:\s+(?:Jr|Sr|II|III|IV|V|MD|PhD|Esq)\.?)?$",
    re.I,
)

PROMOTE = (("en.wikipedia.org", 0), (".gov", 2), (".org", 3))
DEMOTE = (
    "yelp.com", "facebook.com", "twitter.com", "x.com", "linkedin.com",
    "instagram.com", "youtube.com", "tiktok.com", "pinterest.com",
    "whitepages.com", "spokeo.com", "beenverified.com", "radaris.com",
    "truepeoplesearch.com", "fastpeoplesearch.com", "yellowpages.com",
    "usphonebook.com", "rocketreach.co", "legacy.com", "zillow.com",
    "zoominfo.com", "dnb.com", "bizapedia.com", "opencorporates.com",
    "indeed.com", "glassdoor.com", "wikipedia.org/wiki/list",
)

# Generic/multi-entity hubs ignored by synthesize_filers.py — never spend credits scraping them.
GENERIC_SKIP = (
    "wikipedia.org/wiki/list_",
    "wikipedia.org/wiki/federal_communications_commission",
    "fcc.gov/ecfs",
    "fcc.gov/edocs",
    "fcc.gov/proceedings",
    "fcc.gov/document",
    "apps.fcc.gov",
    "docs.fcc.gov",
    "transition.fcc.gov",
    "ecfsapi.fcc.gov",
    "federalregister.gov",
    "ecfr.gov",
    "govinfo.gov",
    "archive.org/stream/",
    "bloomberg.com",
    "crunchbase.com",
    "ballotpedia.org",
    "opensecrets.org",
    "legistorm.com",
)


def is_junk_filer(name: str) -> bool:
    s = re.sub(r"\s+", " ", (name or "").strip())
    if not s or len(s) <= 1:
        return True
    up = s.upper()
    if up in _JUNK_FILER_EXACT:
        return True
    if not re.search(r"[A-Za-z]", s):
        return True
    return False


def is_person_like(name: str, *, represented: bool = False) -> bool:
    """Heuristic guard to avoid spraying web queries at private citizen commenters."""
    if represented:
        return False
    s = re.sub(r"\s+", " ", (name or "").strip())
    if not s or ORG_RE.search(s):
        return False
    if any(ch in s for ch in ("&", "/", "(", ")", "@", ":")):
        return False
    return bool(_PERSON_NAME_RE.match(s))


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
    return 1  # likely the organization's own website


def is_scrapeable_url(u: str) -> bool:
    """Return False for PDFs, demoted social/people-search sites, and generic hubs."""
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
    """Select the highest-priority scrapeable URL, or None if all results are filtered."""
    for r in results or []:
        u = r.get("url") or ""
        if is_scrapeable_url(u):
            return u
    return None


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


def _filers_filename(docket: str | None) -> str:
    return f"filers_{docket}.json" if docket else "filers.json"


# ---------------------------------------------------------------- harvest

def cmd_harvest(args):
    docket = getattr(args, "docket", None)
    if docket:
        rows = run("""
            MATCH (x:Filer)<-[:FILED_BY]-(f:Filing {kind:'standard'})-[:FILED_IN]->(:Proceeding {bureau_id: $docket})
            WHERE x.kind IS NULL OR x.kind <> 'law_firm'
            WITH x, f, EXISTS { (f)-[:REPRESENTED_BY]->(:Filer {kind:'law_firm'}) } AS is_rep
            RETURN x.norm_key AS norm_key,
                   x.canonical_name AS name,
                   count(DISTINCT f) AS filings,
                   sum(CASE WHEN is_rep THEN 1 ELSE 0 END) AS rep_filings
            ORDER BY filings DESC
        """, docket=docket)
    else:
        rows = run("""
            MATCH (x:Filer)<-[:FILED_BY]-(f:Filing {kind:'standard'})
            WHERE x.kind IS NULL OR x.kind <> 'law_firm'
            WITH x, f, EXISTS { (f)-[:REPRESENTED_BY]->(:Filer {kind:'law_firm'}) } AS is_rep
            RETURN x.norm_key AS norm_key,
                   x.canonical_name AS name,
                   count(DISTINCT f) AS filings,
                   sum(CASE WHEN is_rep THEN 1 ELSE 0 END) AS rep_filings
            ORDER BY filings DESC
        """)
    filers = []
    skipped_junk = 0
    for r in rows:
        name = r["name"] or r["norm_key"]
        if is_junk_filer(name) or is_junk_filer(r["norm_key"]):
            skipped_junk += 1
            continue
        n = int(r["filings"])
        rep = int(r.get("rep_filings") or 0) > 0
        org_match = bool(ORG_RE.search(name) or ORG_RE.search(r["norm_key"]))
        if org_match or rep:
            tier = 1
        elif n >= 2:
            tier = 2
        else:
            tier = 3
        filers.append({
            "norm_key": r["norm_key"],
            "name": name,
            "filings": n,
            "represented": rep,
            "person_like": is_person_like(name, represented=rep),
            "tier": tier,
        })
    filers.sort(key=lambda x: (x["tier"], -x["filings"], x["norm_key"]))
    fname = _filers_filename(docket)
    _save_json(fname, {"filers": filers})
    t1 = sum(1 for x in filers if x["tier"] == 1)
    t2 = sum(1 for x in filers if x["tier"] == 2)
    t3 = sum(1 for x in filers if x["tier"] == 3)
    persons = sum(1 for x in filers if x["person_like"])
    print(
        f"harvest: {len(filers):,} standard filers (skipped {skipped_junk} junk) -> "
        f"tier1(org/rep)={t1:,} | tier2(multi)={t2:,} | tier3(single)={t3:,} | person_like={persons:,}"
    )
    print(f"         -> {OUT / fname}")


# ---------------------------------------------------------------- search

def _search_one_brave(item: dict) -> dict | None:
    name = item["name"]
    nk = item["norm_key"]
    q = f'"{name}"' if item["tier"] == 1 else f'"{name}" FCC'
    try:
        urls = brave_search.web_search(q, count=5)
    except Exception:
        return None
    urls.sort(key=lambda x: _url_rank(x["url"]))
    return {
        "norm_key": nk,
        "name": name,
        "tier": item["tier"],
        "filings": item["filings"],
        "query": q,
        "provider": "brave",
        "credits": 0,
        "results": urls,
    }


def _search_one_firecrawl(item: dict) -> dict | None:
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
        "provider": "firecrawl",
        "credits": d.get("creditsUsed") or 2,
        "results": urls,
    }


def cmd_search(args):
    fname = _filers_filename(getattr(args, "docket", None))
    fpath = OUT / fname
    if not fpath.exists():
        sys.exit("run `harvest` first")
    filers = json.loads(fpath.read_text())["filers"]
    done = _load_search()

    if args.tier != "all":
        t = int(args.tier)
        filers = [f for f in filers if f["tier"] == t]

    skipped_junk = 0
    skipped_persons = 0
    todo = []
    for f in filers:
        if f["norm_key"] in done:
            continue
        if is_junk_filer(f["name"]):
            skipped_junk += 1
            continue
        if not args.include_persons:
            pl = f.get("person_like")
            if pl is None:
                pl = is_person_like(f["name"], represented=bool(f.get("represented")))
            if pl:
                skipped_persons += 1
                continue
        todo.append(f)

    if args.limit:
        todo = todo[:args.limit]
    if not todo:
        print(
            f"search: nothing to do ({len(done):,} already searched; "
            f"skipped {skipped_persons:,} person_like, {skipped_junk:,} junk)"
        )
        return

    search_fn = _search_one_brave if args.provider == "brave" else _search_one_firecrawl
    if args.provider == "brave":
        # Validate Brave key once up front before spinning up worker threads.
        brave_search.get_api_key()

    OUT.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    ok = fail = credits = 0
    t0 = time.time()
    print(
        f"search: {len(todo):,} filers queued | provider={args.provider} | workers={args.workers} | "
        f"already_done={len(done):,} | skipped_persons={skipped_persons:,}",
        flush=True,
    )

    with (OUT / "search.jsonl").open("a") as fh:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(search_fn, item) for item in todo]
            for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                rec = fut.result()
                with lock:
                    if rec is None:
                        fail += 1
                    else:
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        fh.flush()
                        ok += 1
                        credits += rec.get("credits", 0)
                if i % 25 == 0 or i == len(todo):
                    rate = i / max(0.1, time.time() - t0)
                    print(
                        f"  [{i}/{len(todo)}] ok={ok} fail={fail} fc_credits={credits} ({rate:.1f}/s)",
                        flush=True,
                    )

    print(
        f"search complete ({args.provider}): ok={ok:,} fail={fail:,} "
        f"fc_credits={credits:,} -> {OUT / 'search.jsonl'}"
    )


# ---------------------------------------------------------------- scrape

def cmd_scrape(args):
    search = _load_search()
    if not search:
        sys.exit("run `search` first")
    outdir = OUT / "pages"
    outdir.mkdir(parents=True, exist_ok=True)
    disk = _index_disk(outdir)

    pages: dict[str, dict] = {}
    want_wiki: dict[str, list[str]] = {}
    want_fc: dict[str, list[str]] = {}
    skipped_unscrapeable = 0

    for nk, rec in search.items():
        in_tier = (args.tier == "all" or rec.get("tier") == int(args.tier))
        u = pick_scrape_url(rec.get("results") or [])
        if not u:
            # Preserve existing disk hit from legacy runs if any result is already cached
            for r in rec.get("results") or []:
                hit = disk.get(_page_slug(r.get("url", "")) + ".md")
                if hit:
                    pages[nk] = {"url": r["url"], "file": hit.name, "chars": hit.stat().st_size}
                    break
            else:
                if in_tier and (rec.get("results") or []):
                    skipped_unscrapeable += 1
            continue

        hit = disk.get(_page_slug(u) + ".md")
        if hit:
            pages[nk] = {"url": u, "file": hit.name, "chars": hit.stat().st_size}
        elif in_tier:
            if brave_search.wikipedia_title_from_url(u):
                want_wiki.setdefault(u, []).append(nk)
            else:
                want_fc.setdefault(u, []).append(nk)

    _save_json("pages.json", pages)

    if getattr(args, "reindex_only", False):
        print(f"reindex: {len(pages):,}/{len(search):,} searched filers matched on disk -> {OUT / 'pages.json'}")
        return

    # 1. Zero-credit direct Wikipedia MediaWiki API fetch
    wiki_urls = list(want_wiki.keys())
    if args.limit:
        wiki_urls = wiki_urls[:args.limit]
    if wiki_urls:
        print(f"scrape(wiki-direct, 0 credits): fetching {len(wiki_urls):,} Wikipedia articles ...", flush=True)
        fetched = 0
        for u in wiki_urls:
            txt = brave_search.fetch_wikipedia_text(u)
            if txt:
                fname = f"wiki-{_page_slug(u)}.md"
                fpath = outdir / fname
                fpath.write_text(txt)
                sz = fpath.stat().st_size
                for nk in want_wiki[u]:
                    pages[nk] = {"url": u, "file": fname, "chars": sz}
                fetched += 1
        _save_json("pages.json", pages)
        print(f"  wiki-direct: {fetched:,}/{len(wiki_urls):,} saved (0 Firecrawl credits)", flush=True)

    # 2. Guarded Firecrawl batch scrape (explicit opt-in only)
    fc_urls = list(want_fc.keys())
    if args.limit:
        remaining = max(0, args.limit - len(wiki_urls))
        fc_urls = fc_urls[:remaining]

    if not fc_urls:
        print(
            f"scrape complete: {len(pages):,}/{len(search):,} searched filers have a page "
            f"(skipped {skipped_unscrapeable:,} PDF/demoted/generic) -> {OUT / 'pages.json'}"
        )
        return

    if not args.confirm_firecrawl:
        print(
            f"scrape: {len(fc_urls):,} non-Wikipedia URLs skipped (Firecrawl guard — D78).\n"
            f"  NOTE: tools/synthesize_filers.py uses search.jsonl URLs only and does NOT read pages/*.md.\n"
            f"  Pass --confirm-firecrawl to batch-scrape non-Wikipedia URLs with --proxy basic.",
            flush=True,
        )
        return

    chunk = args.batch_size
    print(
        f"scrape(firecrawl, proxy=basic): {len(fc_urls):,} unique non-PDF/non-demoted URLs "
        f"in batches of {chunk} (skipped {skipped_unscrapeable:,} PDF/demoted/generic)",
        flush=True,
    )
    for i in range(0, len(fc_urls), chunk):
        part = fc_urls[i:i + chunk]
        cmd = [
            sys.executable, str(FC), "batch", *part,
            "--formats", "markdown", "--proxy", "basic", "--out-dir", str(outdir),
        ]
        print(f"  batch {i // chunk + 1}/{(len(fc_urls) + chunk - 1) // chunk}: {len(part)} URLs ...", flush=True)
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
                for nk in want_fc[u]:
                    pages[nk] = {"url": u, "file": hit.name, "chars": hit.stat().st_size}
        _save_json("pages.json", pages)

    print(f"scrape complete: {len(pages):,}/{len(search):,} searched filers have a page -> {OUT / 'pages.json'}")


# ---------------------------------------------------------------- report

def cmd_report(args):
    fname = _filers_filename(getattr(args, "docket", None))
    fpath = OUT / fname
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


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("harvest", cmd_harvest), ("search", cmd_search),
                     ("scrape", cmd_scrape), ("report", cmd_report)):
        sp = sub.add_parser(name)
        sp.add_argument("--docket", default=None,
                        help="Scope harvest/search/report to a single docket without clobbering filers.json")
        sp.add_argument("--tier", default="1" if name in ("search", "scrape") else "all",
                        choices=("all", "1", "2", "3"))
        sp.add_argument("--provider", default="brave", choices=("brave", "firecrawl"))
        sp.add_argument("--include-persons", action="store_true",
                        help="Include private-citizen person-like names during search (off by default, D78)")
        sp.add_argument("--confirm-firecrawl", action="store_true",
                        help="Allow Firecrawl batch scraping of non-Wikipedia URLs (default: Wikipedia-only)")
        sp.add_argument("--limit", type=int, default=0)
        sp.add_argument("--workers", type=int, default=8)
        sp.add_argument("--batch-size", type=int, default=100)
        sp.add_argument("--reindex-only", action="store_true")
        sp.set_defaults(fn=fn)
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    a.fn(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
