"""FR sync: all Federal Register documents for the FCC -> raw cache (task 8).

FR API (NOTES.md D13): open, no key. Pagination via page param (per_page=100).
Raw: /mnt/data/_ECFS_/raw/fr/{YYYY-MM-DD}/fr-docs.jsonl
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

def main():
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_dir = config.RAW_ROOT / "fr" / day
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "fr-docs.jsonl"
    if out_file.exists():
        print(f"already fetched today: {out_file}")
        return
    total = 0
    url = None
    page = 1
    with out_file.open("w") as fh:
        while True:
            if url is None:
                p = [("conditions[agencies][]", "federal-communications-commission"),
                     ("per_page", "100"), ("page", str(page)), ("order", "newest")]
                p += [("fields[]", f) for f in FIELDS]
                url = BASE + "?" + urllib.parse.urlencode(p, doseq=True)
            data = fr_get(url)
            results = data.get("results") or []
            if not results:
                break
            for r in results:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            total += len(results)
            url = data.get("next_page_url")  # deep paging past FR's page cap
            page += 1
            if url is None:
                break
            if total % 1000 == 0:
                print(f"  {total} FR docs...")
    (out_dir / "COMPLETE").write_text(f"{total}\n")
    print(f"done: {total} FR docs -> {out_file}")

if __name__ == "__main__":
    main()
