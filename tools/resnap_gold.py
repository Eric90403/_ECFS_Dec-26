#!/usr/bin/env python3
"""D71: snap gold spans to full-filing sentence boundaries (dry-run default).

Re-chunks are a separate, destructive step. This tool is the non-destructive
half: it reuses each gold file's own `source_chunks`, expands mid-sentence
fragments across chunk boundaries, and records `chunk_ids`/`page_end` when a
sentence spans chunks. `chunk_id` stays the start chunk, so existing anchors
remain valid.

Dry-run prints what would change. `--write` backs up the gold directory first.

Usage:
    python tools/resnap_gold.py --gold-dir /mnt/data/_ECFS_/gold/25-110-xhigh
    python tools/resnap_gold.py --sid 104280476117508 --write
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.extract_schema import (normalize_position_spans, norm_quote,
                                span_at_boundary, validate_position)


def source_chunks_to_chunks(source_chunks):
    chunks = []
    for chunk_id, chunk in (source_chunks or {}).items():
        chunks.append({
            "id": int(chunk_id) if str(chunk_id).isdigit() else chunk_id,
            "page": chunk.get("page"),
            "text": chunk.get("text", ""),
        })
    return chunks


def gold_spans(position):
    recommendation = position.get("recommendation")
    if isinstance(recommendation, dict) and recommendation.get("quote"):
        yield "recommendation", recommendation
    for argument in position.get("arguments") or []:
        claim = argument.get("claim_span")
        if isinstance(claim, dict) and claim.get("quote"):
            yield "claim", claim
        for evidence in argument.get("evidence_spans") or []:
            if isinstance(evidence, dict) and evidence.get("quote"):
                yield "evidence", evidence


def span_signature(span):
    return {
        "quote": norm_quote(span.get("quote", "")),
        "chunk_id": span.get("chunk_id"),
        "chunk_ids": span.get("chunk_ids"),
        "page": span.get("page"),
        "page_end": span.get("page_end"),
    }


def spans_of(position):
    return [(kind, span_signature(span))
            for kind, span in gold_spans(position)]


def count_errors(positions, issue_ids, source, chunks):
    all_errors = []
    for position in positions:
        all_errors.extend(
            validate_position(position, issue_ids, source, chunks))
    circular = sum(1 for error in all_errors
                   if "circular evidence" in error)
    return len(all_errors), circular, len(all_errors) - circular


def resnap_row(gold):
    chunks = source_chunks_to_chunks(gold.get("source_chunks"))
    source = "\n".join(chunk["text"] for chunk in chunks)
    positions = gold.get("gold_positions") or []
    issue_ids = {position.get("issue_id") for position in positions
                 if position.get("issue_id") is not None}
    changes = []
    positions_before = positions
    positions_after = copy.deepcopy(positions)
    for before, after in zip(positions_before, positions_after):
        before_spans = dict(enumerate(spans_of(before)))
        normalize_position_spans(after, chunks)
        after_spans = dict(enumerate(spans_of(after)))
        for index, (before_kind, before_sig) in before_spans.items():
            after_kind, after_sig = after_spans.get(index, (None, None))
            if before_sig != after_sig:
                changes.append({
                    "issue_id": after.get("issue_id"),
                    "role": before_kind,
                    "before": before_sig,
                    "after": after_sig,
                })
    errors_before, circ_before, other_before = count_errors(
        positions_before, issue_ids, source, chunks)
    errors_after, circ_after, other_after = count_errors(
        positions_after, issue_ids, source, chunks)
    return (positions_after, changes,
            (errors_before, circ_before, other_before),
            (errors_after, circ_after, other_after))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-dir", type=Path,
                        default=config.GOLD_ROOT / "25-110-xhigh")
    parser.add_argument("--sid", default=None,
                        help="only this submission_id (default: all)")
    parser.add_argument("--write", action="store_true",
                        help="write snapped gold (default: dry-run)")
    parser.add_argument("--status", action="append", default=None,
                        help="only files with this review_status "
                             "(repeatable; default: all)")
    parser.add_argument("--show", type=int, default=5,
                        help="example changes to print per file")
    args = parser.parse_args(argv)

    gold_dir = args.gold_dir
    paths = sorted(gold_dir.glob("*.gold.json"))
    if args.sid:
        paths = [path for path in paths
                 if path.stem.split(".")[0] == args.sid]
    selected = []
    for path in paths:
        gold = json.loads(path.read_text())
        if args.status and gold.get("review_status") not in set(args.status):
            continue
        selected.append((path, gold))
    if not selected:
        print(f"no gold files in {gold_dir} (sid={args.sid}, "
              f"status={args.status})")
        return 1

    backup = None
    if args.write:
        backup = gold_dir.with_name(
            f"{gold_dir.name}-presnap-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copytree(gold_dir, backup)
        print(f"backup: {backup}")

    total_changes = total_before = total_after = 0
    for path, gold in selected:
        positions, changes, errors_before, errors_after = resnap_row(gold)
        sid = gold.get("submission_id", path.stem)
        cross = sum(1 for change in changes
                    if change["after"].get("chunk_ids"))
        print(f"{sid} [{gold.get('review_status', '?')}]: "
              f"{len(changes)} spans changed, {cross} now cross-chunk, "
              f"errors {errors_before[0]} -> {errors_after[0]} "
              f"(non-circular {errors_before[2]} -> {errors_after[2]}, "
              f"circular {errors_before[1]} -> {errors_after[1]})")
        for change in changes[:args.show]:
            before = " ".join(change["before"]["quote"].split())[:90]
            after = " ".join(change["after"]["quote"].split())[:110]
            print(f"  [{change['issue_id']} {change['role']}] "
                  f"{before!r} -> {after!r}")
        total_changes += len(changes)
        total_before += errors_before[0]
        total_after += errors_after[0]
        if args.write:
            gold["gold_positions"] = positions
            path.write_text(json.dumps(gold, indent=1, ensure_ascii=False))
    print(f"\nTOTAL: {total_changes} spans changed; "
          f"errors {total_before} -> {total_after}; "
          f"{'written' if args.write else 'dry-run'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())