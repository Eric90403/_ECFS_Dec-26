#!/usr/bin/env python3
"""Prepare a human-review gold worksheet from extraction prefill.

Creates one file per selected filing under DATA_ROOT/gold/<docket>/. The
worksheet contains model prefill, source chunks, and review metadata. Existing
files are never overwritten unless --force is passed, so owner corrections are
safe across reruns.

Usage:
    venv/bin/python tools/prepare_gold.py --docket 25-110
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.extract_schema import normalize_position_spans, validate_position
from lib.manifest import load_latest_manifest_rows


def load_jsonl(path):
    return [json.loads(line) for line in path.open(encoding="utf-8")]


def filing_source_chunks(chunks_path, sid):
    chunks = {}
    if not chunks_path.exists():
        return chunks
    for chunk in load_jsonl(chunks_path):
        if chunk.get("doc_id") == sid:
            chunks[str(chunk.get("id"))] = {
                "page": chunk.get("page"),
                "text": chunk.get("text", ""),
            }
    return chunks


def prefill_positions(extraction, source_chunks=None, issue_ids=None,
                      snap=True):
    """ALL model positions (honest prefill): gold must include false
    positives so the C5 eval measures real precision/recall. Each position
    carries source_position_index plus any per-position validation errors
    (prefill_errors) as reviewer hints. Spans are snapped to full-filing
    sentence boundaries first (D71) so chunk-cut fragments are healed."""
    positions = extraction.get("positions", [])
    chunks = None
    source = ""
    if source_chunks is not None:
        chunks = [{"id": int(cid) if str(cid).isdigit() else cid,
                   "page": chunk.get("page"),
                   "text": chunk.get("text", "")}
                  for cid, chunk in source_chunks.items()]
        source = "\n".join(chunk["text"] for chunk in chunks)
    prefilled = []
    for index, position in enumerate(positions):
        item = copy.deepcopy(position)
        item["source_position_index"] = index
        if chunks is not None and snap:
            normalize_position_spans(item, chunks)
        if issue_ids is not None and chunks is not None:
            errors = validate_position(item, issue_ids, source, chunks)
            if errors:
                item["prefill_errors"] = errors
        prefilled.append(item)
    return prefilled


def build_worksheet(sid, extraction, meta, source_chunks, issue_ids=None):
    return {
        "submission_id": sid,
        "docket": extraction.get("docket"),
        "filer": meta.get("filer_raw"),
        "type": meta.get("type"),
        "date_received": meta.get("date_received"),
        "review_status": "prefill_unreviewed",
        "instructions": (
            "Review positions against source_chunks (D62 quote-first schema: "
            "arguments are verbatim spans + arg_type; no claims). Edit "
            "gold_positions to add missing issues/stances, remove false "
            "positives, fix arg_types, and adjust spans (each must start/end "
            "at a sentence or line boundary). Set review_status to reviewed "
            "and reviewer before saving."),
        "gold_positions": prefill_positions(extraction, source_chunks,
                                            issue_ids),
        "source_chunks": source_chunks,
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docket", default="25-110")
    parser.add_argument("--sids", type=Path, default=None,
                        help="JSON file with sids list (default: enrichment/<docket>/pilot_sids.json)")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--extractions-dir", type=Path, default=None,
                        help="alternate extractions dir (A/B runs; default: "
                             "enrichment/<docket>/extractions)")
    parser.add_argument("--force", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    enrichment = config.ENRICH_ROOT / args.docket
    sids_path = args.sids or (enrichment / "pilot_sids.json")
    sids = json.loads(sids_path.read_text())["sids"]
    out = args.output or (config.GOLD_ROOT / args.docket)
    out.mkdir(parents=True, exist_ok=True)
    chunks_path = config.DATA_ROOT / "chunks" / args.docket / "chunks.jsonl"
    issue_ids = {issue["issue_id"] for issue in json.loads(
        (enrichment / "issues.json").read_text())}
    manifest = {row["sid"]: row for row in load_latest_manifest_rows(
        config.RAW_ROOT / "ecfs-filing-text" / args.docket / "manifest.jsonl")}

    written = skipped = 0
    for sid in sids:
        destination = out / f"{sid}.gold.json"
        if destination.exists() and not args.force:
            skipped += 1
            continue
        extraction_path = ((args.extractions_dir or
                            (enrichment / "extractions")) / f"{sid}.json")
        if not extraction_path.exists():
            print(f"missing extraction: {sid}")
            continue
        extraction = json.loads(extraction_path.read_text())
        worksheet = build_worksheet(
            sid, extraction, manifest.get(sid, {}),
            filing_source_chunks(chunks_path, sid), issue_ids)
        destination.write_text(json.dumps(worksheet, indent=1))
        written += 1
    print(f"gold worksheets: {written} written, {skipped} preserved; dir={out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())