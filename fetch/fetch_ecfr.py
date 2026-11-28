"""eCFR sync: RuleSection nodes + amendment history + current text (task 8).

Section set: rules mined from /mnt/data chunks_meta.jsonl signals + the plan's
validation CITES. eCFR API (NOTES.md D13):
  versions/title-47.json?section=X  -> per-section amendment history
  full/{date}/title-47.xml?section=X -> current text (needs compression)
Raw: raw/ecfr/{YYYY-MM-DD}/sections.jsonl (history + text per section)
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.fetch import fetch_json
import re

KNOWN_SECTIONS = ["73.3572", "73.3800", "73.6028", "74.799"]

def signal_sections() -> set[str]:
    secs = set(KNOWN_SECTIONS)
    for f in Path("/mnt/data/docs").glob("*/chunks_meta.jsonl"):
        for line in f.open():
            m = json.loads(line)["meta"]
            for r in m.get("rules", []):
                secs.add(r.split()[0].rstrip(","))
    return secs

def section_history(section: str) -> list:
    data = fetch_json(f"{config.ECFR_API}/versions/title-47.json?section={section}")
    return data.get("content_versions") or []

def section_text(date: str, section: str) -> str | None:
    import subprocess
    url = f"{config.ECFR_API}/full/{date}/title-47.xml?section={section}"
    out = subprocess.run(
        ["curl", "-s", "-m", "60", "--compressed", url],
        capture_output=True).stdout.decode("utf-8", errors="replace")
    if out.startswith("<error") or not out.strip():
        return None
    # full text (D33: the 5,000-char cap was data loss — 73.622 and friends
    # are far longer; raw cache now stores complete section text)
    text = re.sub(r"<[^>]+>", " ", out)
    return " ".join(text.split()) or None

def main():
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_dir = config.RAW_ROOT / "ecfr" / day
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "sections.jsonl"
    if out_file.exists():
        print(f"already fetched today: {out_file}")
        return
    sections = sorted(signal_sections())
    print(f"{len(sections)} sections")
    with out_file.open("w") as fh:
        for sec in sections:
            rec = {"ecfr_id": sec}
            try:
                hist = section_history(sec)
            except Exception as e:
                fh.write(json.dumps({"ecfr_id": sec, "error": str(e)}) + "\n")
                continue
            rec["history"] = hist
            if hist:
                dates = sorted({h["issue_date"] for h in hist}, reverse=True)
                rec["current_text_date"] = dates[0]
                rec["text"] = section_text(dates[0], sec)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    (out_dir / "COMPLETE").write_text(f"{len(sections)}\n")
    print(f"done -> {out_file}")

if __name__ == "__main__":
    main()
