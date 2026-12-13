"""Fetch & parse eCFR Title 47 structure JSON and 47 CFR § 2.106 XML footnotes.

Sources (eCFR Versioner API, D75):
  - versions/title-47.json?section=2.106              -> latest issue_date
  - structure/{date}/title-47.json                    -> all 77 Title 47 Parts
  - full/{date}/title-47.xml?part=2&section=2.106&subpart=B
                                                      -> § 2.106 (b)-(e) footnotes
Raw cache: /mnt/data/_ECFS_/raw/ecfr_allocations/{YYYY-MM-DD}/
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.fetch import fetch_json

FOOTNOTE_RE = re.compile(
    r"^(?:\([0-9a-zA-Z]+\)\s*)?"
    r"(?P<code>(?:5\.\d+[A-Z]?|US\d+[A-Z]?|NG\d+[A-Z]?|G\d+[A-Z]?))"
    r"\s+(?P<body>.+)$"
)

BAND_MENTION_RE = re.compile(
    r"\b(\d+(?:[\s,]\d{3})*(?:\.\d+)?)\s*[-–]\s*(\d+(?:[\s,]\d{3})*(?:\.\d+)?)\s*(kHz|MHz|GHz)\b"
)


def latest_2_106_date() -> str:
    data = fetch_json(f"{config.ECFR_API}/versions/title-47.json?section=2.106")
    vers = data.get("content_versions") or []
    if not vers:
        raise RuntimeError("No eCFR versions returned for 47 CFR 2.106")
    return sorted({v["issue_date"] for v in vers if v.get("issue_date")})[-1]


def _curl_get(url: str, timeout: int = 60) -> str:
    proc = subprocess.run(
        ["curl", "-sS", "-m", str(timeout), "--compressed", url],
        capture_output=True,
        text=True,
        check=True,
    )
    if proc.stdout.startswith("<error") or not proc.stdout.strip():
        raise RuntimeError(f"eCFR returned error/empty body for {url}")
    return proc.stdout


def parse_title47_structure(struct_data: dict) -> list[dict]:
    """Extract all Title 47 CFR Parts with their subparts and section counts."""
    parts: list[dict] = []

    def count_sections(node: dict) -> int:
        if node.get("type") == "section":
            return 1
        return sum(count_sections(c) for c in (node.get("children") or []))

    def collect_subparts(node: dict) -> list[dict]:
        subs = []
        for c in node.get("children") or []:
            if c.get("type") == "subpart":
                subs.append({
                    "identifier": c.get("identifier"),
                    "label": c.get("label"),
                    "description": c.get("label_description"),
                    "section_count": count_sections(c),
                })
        return subs

    def walk(node: dict) -> None:
        if node.get("type") == "part":
            parts.append({
                "part": str(node.get("identifier")),
                "label": node.get("label"),
                "description": node.get("label_description"),
                "reserved": bool(node.get("reserved")),
                "section_count": count_sections(node),
                "subparts": collect_subparts(node),
            })
            return
        for c in node.get("children") or []:
            walk(c)

    walk(struct_data)
    return parts


def footnote_category(code: str) -> str:
    if code.startswith("5."):
        return "international"
    if code.startswith("US"):
        return "united_states"
    if code.startswith("NG"):
        return "non_federal"
    if code.startswith("G"):
        return "federal"
    return "other"


def extract_band_mentions(text: str) -> list[str]:
    seen = []
    for m in BAND_MENTION_RE.finditer(text):
        lo = re.sub(r"[\s,]", "", m.group(1))
        hi = re.sub(r"[\s,]", "", m.group(2))
        unit = m.group(3)
        s = f"{lo}-{hi} {unit}"
        if s not in seen:
            seen.append(s)
    return seen


def parse_2_106_footnotes(xml_text: str) -> list[dict]:
    """Parse structured footnotes (5.###, US###, NG###, G###) from 47 CFR 2.106 XML."""
    root = ET.fromstring(xml_text)
    footnotes: dict[str, dict] = {}
    current_code: str | None = None

    for p in root.findall(".//P"):
        txt = " ".join("".join(p.itertext()).split())
        if not txt:
            continue
        m = FOOTNOTE_RE.match(txt)
        if m:
            code = m.group("code")
            body = m.group("body").strip()
            current_code = code
            footnotes[code] = {
                "code": code,
                "category": footnote_category(code),
                "text": body,
                "band_mentions": extract_band_mentions(body),
            }
        elif current_code and (
            txt.startswith("(") or txt.startswith("Note") or txt.startswith("Table")
        ):
            # Continuation sub-paragraph of the active footnote
            entry = footnotes[current_code]
            entry["text"] = f"{entry['text']} {txt}"
            for bm in extract_band_mentions(txt):
                if bm not in entry["band_mentions"]:
                    entry["band_mentions"].append(bm)
        elif re.match(r"^\([b-e]\)\s+", txt):
            # Section heading for (b) International, (c) US, (d) Non-Federal, (e) Federal
            current_code = None

    return list(footnotes.values())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="eCFR point-in-time date YYYY-MM-DD (default: latest 2.106 issue_date)")
    ap.add_argument("--force", action="store_true", help="Re-fetch even if today's COMPLETE exists")
    args = ap.parse_args()

    ecfr_date = args.date or latest_2_106_date()
    out_dir = config.RAW_ROOT / "ecfr_allocations" / ecfr_date
    out_dir.mkdir(parents=True, exist_ok=True)
    complete_marker = out_dir / "COMPLETE"
    if complete_marker.exists() and not args.force:
        print(f"already fetched for {ecfr_date}: {out_dir}")
        return

    print(f"Fetching eCFR Title 47 structure + 47 CFR 2.106 XML for {ecfr_date}...")
    struct_url = f"{config.ECFR_API}/structure/{ecfr_date}/title-47.json"
    xml_url = f"{config.ECFR_API}/full/{ecfr_date}/title-47.xml?part=2&section=2.106&subpart=B"

    struct_raw = _curl_get(struct_url)
    xml_raw = _curl_get(xml_url)

    (out_dir / "title-47-structure.json").write_text(struct_raw, encoding="utf-8")
    (out_dir / "section-2.106.xml").write_text(xml_raw, encoding="utf-8")

    parts = parse_title47_structure(json.loads(struct_raw))
    footnotes = parse_2_106_footnotes(xml_raw)

    with (out_dir / "rule_parts.jsonl").open("w", encoding="utf-8") as fh:
        for p in parts:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")

    with (out_dir / "footnotes_2_106.jsonl").open("w", encoding="utf-8") as fh:
        for fn in footnotes:
            fh.write(json.dumps(fn, ensure_ascii=False) + "\n")

    counts = {
        "ecfr_date": ecfr_date,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "rule_parts": len(parts),
        "footnotes_total": len(footnotes),
        "footnotes_by_category": {
            cat: sum(1 for f in footnotes if f["category"] == cat)
            for cat in ("international", "united_states", "non_federal", "federal")
        },
    }
    complete_marker.write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
