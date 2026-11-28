"""FR sync: ALL Federal Register documents for the FCC -> raw cache (task 8).

FR API caps retrieval at 10,000 results per query, but per-year windows are
small (FCC publishes ~400-1000 FR docs/year), so we walk year windows
(1994->current) each with its own next_page_url cursor chain (D27).

Raw: /mnt/data/_ECFS_/raw/fr/{YYYY-MM-DD}/fr-docs.jsonl (+ .manifest.json
with per-year counts).
"""
from __future__ import annotations

import json
import sys
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config

BASE = config.FR_API + "/documents.json"
FIELDS = ["title", "type", "publication_date", "document_number", "docket_ids",
          "cfr_references", "regulation_id_numbers", "citation", "action",
          "volume", "start_page", "end_page", "abstract", "comments_close_on",
          "agencies", "significant", "html_url", "full_text_xml_url"]

def fr_get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "ecfs-graph/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())

def year_window(year: int, fh, counts: dict) -> None:
    p = [("conditions[agencies][]", "federal-communications-commission"),
         ("conditions[publication_date][gte]", f"{year}-01-01"),
         ("conditions[publication_date][lte]", f"{year}-12-31"),
         ("per_page", "100"), ("page", "1"), ("order", "newest")]
    p += [("fields[]", f) for f in FIELDS]
    url = BASE + "?" + urllib.parse.urlencode(p, doseq=True)
    total = 0
    while True:
        data = fr_get(url)
        results = data.get("results") or []
        if not results:
            break
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        total += len(results)
        url = data.get("next_page_url")
        if url is None:
            break
    counts[str(year)] = total

def main():
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_dir = config.RAW_ROOT / "fr" / day
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "fr-docs.jsonl"
    manifest = out_dir / ".manifest.json"
    if out_file.exists() and manifest.exists():
        print(f"already fetched today: {out_file}")
        return
    this_year = datetime.now(timezone.utc).year
    counts: dict = {}
    total = 0
    with out_file.open("w") as fh:
        for year in range(1994, this_year + 1):
            year_window(year, fh, counts)
            total += counts[str(year)]
            print(f"  {year}: {counts[str(year)]}")
    manifest.write_text(json.dumps({"counts": counts, "total": total}) + "\n")
    (out_dir / "COMPLETE").write_text(f"{total}\n")
    print(f"done: {total} FR docs -> {out_file}")

if __name__ == "__main__":
    main()