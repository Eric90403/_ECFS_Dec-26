"""Phase 4 web verification for global candidates (gated, no bulk crawl).

Runs only when a trusted search adapter is configured (ECFS_SEARCH_URL) or an
official-URL CSV is supplied. Verifies allowlisted URLs via lib.web_verify,
records evidence, and (with --apply) marks only `verified_web` entities.

CSV schema: `id,url` or `name,url` (id preferred). Extra domains:
`--allow-extra domains.txt` (one host per line).
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib import web_verify  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"
GLOBAL = {"Organization", "Person", "Technology", "SpectrumBand", "Standard",
          "LegalAuthority", "Proceeding"}

spec = importlib.util.spec_from_file_location(
    "cleanup_registry", ROOT / "tools" / "cleanup_registry.py")
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


def load_candidates():
    import sqlite3
    c = sqlite3.connect(REG)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(
        "SELECT id,name,type,review_status FROM canonical "
        "WHERE review_status IN ('candidate','needs_review')")]
    c.close()
    return [r for r in rows if r["type"] in GLOBAL]


def load_urls(path):
    by_id, by_name = {}, {}
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            url = (row.get("url") or "").strip()
            if not url:
                continue
            if row.get("id"):
                by_id[row["id"].strip()] = url
            if row.get("name"):
                by_name[(row["name"] or "").strip().lower()] = url
    return by_id, by_name


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--urls", help="CSV with id,url or name,url")
    ap.add_argument("--allow-extra", help="file of extra allowed hosts")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if args.allow_extra:
        for host in Path(args.allow_extra).read_text().split():
            web_verify.ALLOWED_DOMAINS.add(host.strip().lower())

    cands = load_candidates()
    if args.limit:
        cands = cands[:args.limit]
    provider = bool(os.environ.get("ECFS_SEARCH_URL"))
    if not args.urls and not provider:
        print("GATE: no ECFS_SEARCH_URL and no --urls CSV. "
              "Refusing to search/crawl. Supply one of them.")
        return 2
    print(f"candidates={len(cands)} provider={provider} urls={bool(args.urls)} "
          f"dry_run={args.dry_run}")

    by_id, by_name = load_urls(args.urls) if args.urls else ({}, {})
    results = []
    for r in cands:
        url = by_id.get(r["id"]) or by_name.get((r["name"] or "").lower())
        how = "csv" if url else "search"
        if not url and provider:
            hits = web_verify.search(f'"{r["name"]}" {r["type"]} official', limit=5)
            url = next((h["url"] for h in hits if web_verify._allowed(h["url"])), None)
        if args.dry_run:
            results.append({**r, "url": url, "how": how, "status": "would_verify"})
            continue
        if not url:
            results.append({**r, "url": None, "how": how, "status": "needs_review",
                            "reason": "no allowlisted URL found"})
            continue
        v = web_verify.verify(r["name"], r["type"], url)
        results.append({**r, "url": url, "how": how, **v})

    counts = Counter(x["status"] for x in results)
    report = {"provider": provider, "counts": dict(counts), "results": results}
    out = V3 / "web_verification.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    L = ["# Phase 4 — web verification", "",
         f"candidates: {len(results)}; provider={provider}; counts={dict(counts)}", "",
         "| type | candidate | status | url | reason |", "|---|---|---|---|---|"]
    for x in results:
        L.append(f"| {x['type']} | {x['name'][:55]} | {x['status']} | "
                 f"{x.get('url') or ''} | {(x.get('reason') or '')[:90]} |")
    (V3 / "WEB_VERIFICATION.md").write_text("\n".join(L) + "\n")
    print(f"wrote {out}; {dict(counts)}")

    if args.apply and not args.dry_run:
        verified = [x for x in results if x["status"] == "verified_web"]
        if not verified:
            print("no verified_web rows; nothing applied")
            return 0
        meta = {x["id"]: {"status": "web_verified"} for x in verified}
        import sqlite3
        c = sqlite3.connect(REG)
        for x in verified:
            c.execute("UPDATE canonical SET review_status='web_verified', "
                      "source='web_verified', confidence=max(coalesce(confidence,0),0.9) "
                      "WHERE id=?", (x["id"],))
        c.commit()
        c.close()
        stats = {k: 0 for k in ("canonical_id", "source_node", "target_node",
                                "asserted_by_id", "filer_id", "author_id",
                                "attachment_id", "addressed_to_id", "about_ids",
                                "signatory_ids")}
        changed = 0
        paths = sorted((V3 / "filings").glob("*.filing.json")) + \
            sorted((V3 / "resolutions").glob("*.json"))
        for p in paths:
            b = json.loads(p.read_text())
            before = json.dumps(b, sort_keys=True)
            cleanup.sync_obj(b, {}, meta, stats)
            if json.dumps(b, sort_keys=True) != before:
                changed += 1
                p.write_text(json.dumps(b, indent=2, ensure_ascii=False))
        print(f"applied {len(verified)} web_verified; synced {changed}/{len(paths)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
