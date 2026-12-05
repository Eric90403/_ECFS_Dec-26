#!/usr/bin/env python3
"""Extract the issue/question ontology from a docket's NOI.

The NOI supplies the top-down issue spine; emergent filing topics must go
through review rather than being silently appended. Output is written under
DATA_ROOT/enrichment/<docket>/.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import chat, parse_json
from lib.extract_schema import norm_ws, quote_in_source

CATEGORIES = ("spectrum", "technology", "interference", "resilience",
              "timing", "economic", "legal", "public_safety",
              "national_security", "other")
DEFAULT_NOI_PDF = (config.PROBE_ROOT / "2026-12-04-v2-discovery" /
                   "FCC-25-20A1_NOI.pdf")

PROMPT = """You are extracting the issue/question ontology from an FCC Notice of Inquiry.
Return ONLY JSON: {{"issues":[{{"name":"...","category":"...","noi_para":N,"description":"...","quote":"..."}}]}}
Rules:
- One issue per distinct question/topic the NOI asks about.
- category one of: {cats}.
- noi_para = paragraph number where the issue appears (integer).
- quote = verbatim sentence(s) from the NOI stating the issue.
NOI text:
{text}
"""


def build_issues(raw, source_text, docket):
    """Validate LLM output, assign issue_ids, return (issues, errors)."""
    issues, errors = [], []
    rows = raw.get("issues", []) if isinstance(raw, dict) else []
    if not isinstance(rows, list):
        return [], ["issues is not a list"]
    for number, row in enumerate(rows, 1):
        issue_id = f"{docket}:I{number:02d}"
        if not isinstance(row, dict):
            errors.append(f"{issue_id}: issue is not an object")
            continue
        if not (row.get("name") or "").strip():
            errors.append(f"{issue_id}: missing name")
            continue
        if row.get("category") not in CATEGORIES:
            errors.append(f"{issue_id}: bad category {row.get('category')!r}")
        if not isinstance(row.get("noi_para"), int):
            errors.append(f"{issue_id}: noi_para must be int")
        if not quote_in_source(row.get("quote", ""), source_text):
            errors.append(f"{issue_id}: quote not in NOI")
        issues.append({
            "issue_id": issue_id,
            "name": row["name"].strip(),
            "category": row.get("category", "other"),
            "noi_para": row.get("noi_para"),
            "description": (row.get("description") or "").strip(),
            "quote": norm_ws(row.get("quote", "")),
            "docket": docket,
            "source": "noi_question",
        })
    return issues, errors


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docket", nargs="?", default="25-110")
    parser.add_argument("--pdf", type=Path, default=DEFAULT_NOI_PDF)
    parser.add_argument("--text", type=Path, default=None,
                        help="existing pdftotext output (default: enrichment/<docket>/noi.txt)")
    parser.add_argument("--max-tokens", type=int, default=16384)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    out = config.ENRICH_ROOT / args.docket
    out.mkdir(parents=True, exist_ok=True)
    text_path = args.text or (out / "noi.txt")
    if not text_path.exists():
        if not args.pdf.exists():
            print(f"NOI PDF not found: {args.pdf}", file=sys.stderr)
            return 2
        subprocess.run(["pdftotext", "-layout", str(args.pdf), str(text_path)],
                       check=True)
    source = text_path.read_text(errors="replace")
    response = chat([
        {"role": "system", "content": "You extract structured regulatory ontologies."},
        {"role": "user", "content": PROMPT.format(
            cats=", ".join(CATEGORIES), text=source)}],
        max_tokens=args.max_tokens, thinking=True)
    try:
        raw = parse_json(response["content"])
    except Exception as exc:
        print(f"could not parse LLM response: {exc}", file=sys.stderr)
        (out / "issues_raw_response.txt").write_text(
            response.get("content", "") + "\n--- REASONING ---\n" +
            response.get("reasoning", ""))
        return 1
    issues, errors = build_issues(raw, source, args.docket)
    (out / "issues.json").write_text(json.dumps(issues, indent=1))
    with (out / "issue_spans.jsonl").open("w") as handle:
        for issue in issues:
            handle.write(json.dumps({
                "issue_id": issue["issue_id"],
                "noi_para": issue["noi_para"],
                "quote": issue["quote"],
            }) + "\n")
    print(f"issues: {len(issues)} | warnings: {len(errors)}")
    for error in errors[:30]:
        print("  WARN", error)
    return 1 if not issues else 0


if __name__ == "__main__":
    raise SystemExit(main())