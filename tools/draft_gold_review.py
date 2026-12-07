#!/usr/bin/env python3
"""Create an LLM-assisted, full-context draft review of gold worksheets.

This does NOT mark the gold as owner-reviewed. It reads every source chunk,
audits the candidate-based prefill for false positives and missed positions,
and writes review_status=draft_agent_review. The C5 owner gate still requires
human review and explicit approval.

Usage:
    venv/bin/python tools/draft_gold_review.py --docket 25-110
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.extract_schema import EXTRACTOR_VERSION, validate_position
from lib.llm import chat, parse_json
from tools.extract_positions import build_prompt, normalize_extraction_obj

REVIEW_PROMPT = """You are auditing an FCC filing extraction against the FULL filing text.
The current model prefill is below; it may contain false positives and may
have missed positions. Correct it as a careful human reviewer would.

Return ONLY JSON:
{{"positions":[<same position schema as prefill>], "change_notes":["..."]}}

Audit rules:
- Remove positions not actually taken by this filing.
- Add positions the filing clearly takes but prefill missed.
- Correct issue_id, stance, recommendation, and arguments.
- issue_id must be from the issue list.
- Every argument needs a claim_span (the sentence stating the argument's
  point) and may have evidence_spans; every span is an exact quote from ONE
  source chunk with matching page/chunk_id, at sentence/line boundaries.
- Do not invent quotes, issues, or recommendations.

Current prefill:
{prefill}

{extraction_prompt}
"""


def chunks_for_prompt(source_chunks):
    chunks = []
    for chunk_id, chunk in source_chunks.items():
        chunks.append({"id": int(chunk_id) if str(chunk_id).isdigit() else chunk_id,
                       "page": chunk.get("page"),
                       "text": chunk.get("text", "")})
    return sorted(chunks, key=lambda chunk: (chunk["page"] or 0,
                                             str(chunk["id"])))


def valid_positions(obj, source_chunks, issue_ids):
    chunks = chunks_for_prompt(source_chunks)
    source = "\n".join(chunk["text"] for chunk in chunks)
    positions = obj.get("positions", []) if isinstance(obj, dict) else []
    valid, errors = [], []
    for index, position in enumerate(positions):
        position_errors = validate_position(
            position, issue_ids, source, chunks)
        if position_errors:
            errors.extend(f"positions[{index}]: {error}"
                          for error in position_errors)
        else:
            valid.append(position)
    return valid, errors


def apply_draft(worksheet, positions, notes, validation_errors):
    reviewed = dict(worksheet)
    reviewed["review_status"] = "draft_agent_review"
    reviewed["reviewer"] = "Kilo LLM full-context draft; owner approval pending"
    reviewed["draft_extractor_version"] = EXTRACTOR_VERSION
    reviewed["draft_notes"] = notes
    reviewed["draft_validation_errors"] = validation_errors
    reviewed["gold_positions"] = positions
    return reviewed


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docket", default="25-110")
    parser.add_argument("--gold-dir", type=Path, default=None)
    parser.add_argument("--issues", type=Path, default=None)
    parser.add_argument("--sid", default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--max-tokens", type=int, default=20480)
    parser.add_argument("--force", action="store_true",
                        help="also rewrite owner-reviewed files")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    gold_dir = args.gold_dir or (config.GOLD_ROOT / args.docket)
    issue_path = args.issues or (
        config.ENRICH_ROOT / args.docket / "issues.json")
    issues = json.loads(issue_path.read_text())
    issue_ids = {issue["issue_id"] for issue in issues}
    paths = sorted(gold_dir.glob("*.gold.json"))
    if args.sid:
        paths = [path for path in paths if path.name == f"{args.sid}.gold.json"]
    if args.limit:
        paths = paths[:args.limit]
    done = 0
    for path in paths:
        worksheet = json.loads(path.read_text())
        if (worksheet.get("review_status") == "reviewed"
                and not args.force):
            print(f"preserve owner-reviewed {path.name}")
            continue
        chunks = chunks_for_prompt(worksheet.get("source_chunks", {}))
        extraction_prompt = build_prompt(issues, chunks)
        prompt = REVIEW_PROMPT.format(
            prefill=json.dumps(worksheet.get("gold_positions", []))[:30000],
            extraction_prompt=extraction_prompt)
        response = chat([
            {"role": "system",
             "content": "You are a meticulous regulatory-extraction reviewer."},
            {"role": "user", "content": prompt}],
            max_tokens=args.max_tokens, thinking=True)
        try:
            obj = normalize_extraction_obj(parse_json(response["content"]))
        except Exception as exc:
            print(f"{path.stem}: parse failed: {exc}")
            continue
        positions, errors = valid_positions(
            obj, worksheet.get("source_chunks", {}), issue_ids)
        notes = obj.get("change_notes", []) if isinstance(obj, dict) else []
        reviewed = apply_draft(worksheet, positions, notes, errors)
        path.write_text(json.dumps(reviewed, indent=1))
        done += 1
        print(f"{path.stem}: {len(positions)} positions, "
              f"{len(errors)} validation errors, {len(notes)} notes", flush=True)
    print(f"DRAFT_REVIEW_DONE {done}/{len(paths)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())