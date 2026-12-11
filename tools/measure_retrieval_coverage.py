#!/usr/bin/env python3
"""D69 retrieval-coverage check (reviewed gold only).

For each reviewed gold position, test whether its claim/evidence/recommendation
chunk_ids are present in that issue's retrieval candidate set (the chunks the
D69 extractor actually saw). Coverage is measured per issue and per span kind,
so a low score identifies whether retrieval or extraction is the bottleneck.

Usage:
    venv/bin/python tools/measure_retrieval_coverage.py --docket 25-110 \
        --gold-dir /mnt/data/_ECFS_/gold/25-110-windowed \
        --extractions-dir /mnt/data/_ECFS_/enrichment/25-110-rag/extractions
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from tools.evaluate_extraction import load_extractions, load_gold_rows


def gold_spans(position):
    for argument in position.get("arguments", []):
        if not isinstance(argument, dict):
            continue
        claim = argument.get("claim_span")
        if isinstance(claim, dict):
            yield "claim", claim
        elif argument.get("quote") is not None:  # legacy flat shape
            yield "claim", {"quote": argument.get("quote"),
                            "page": argument.get("page"),
                            "chunk_id": argument.get("chunk_id")}
        for span in argument.get("evidence_spans") or []:
            if isinstance(span, dict):
                yield "evidence", span
    recommendation = position.get("recommendation")
    if isinstance(recommendation, dict):
        yield "recommendation", recommendation


def span_chunk_ids(span):
    chunk_ids = span.get("chunk_ids")
    if isinstance(chunk_ids, list) and chunk_ids:
        return chunk_ids
    return [span.get("chunk_id")]


def candidate_chunks_by_issue(extraction):
    candidates = {}
    for candidate in extraction.get("candidates", []):
        candidates.setdefault(candidate.get("issue_id"), set()).add(
            candidate.get("chunk_id"))
    return candidates


def measure(gold_rows, extractions):
    totals = Counter()
    per_issue = {}
    for sid, gold in sorted(gold_rows.items()):
        extraction = extractions.get(sid, {})
        candidates = candidate_chunks_by_issue(extraction)
        for position in gold.get("gold_positions", gold.get("positions", [])):
            issue_id = position.get("issue_id")
            stats = per_issue.setdefault(issue_id, Counter())
            stats["positions"] += 1
            spans = list(gold_spans(position))
            if not spans:
                stats["positions_without_spans"] += 1
            for kind, span in spans:
                chunk_ids = span_chunk_ids(span)
                stats[f"{kind}_total"] += 1
                totals[f"{kind}_total"] += 1
                available = candidates.get(issue_id, set())
                if all(chunk_id in available for chunk_id in chunk_ids):
                    stats[f"{kind}_covered"] += 1
                    totals[f"{kind}_covered"] += 1
                else:
                    stats[f"{kind}_missing"] += 1
                    totals[f"{kind}_missing"] += 1
    return totals, per_issue


def rate(covered, total):
    return round(covered / total, 3) if total else 0.0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docket", default="25-110")
    parser.add_argument("--gold-dir", type=Path, required=True)
    parser.add_argument("--extractions-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    gold_rows, skipped = load_gold_rows(args.gold_dir)
    if not gold_rows:
        print(f"WARNING: no reviewed gold rows in {args.gold_dir} "
              f"(skipped: {dict(skipped)})")
    extractions = load_extractions(args.extractions_dir)
    totals, per_issue = measure(gold_rows, extractions)
    report = {
        "gold": {"dir": str(args.gold_dir),
                 "reviewed_filings": len(gold_rows),
                 "skipped_unreviewed": dict(skipped)},
        "candidates": str(args.extractions_dir),
        "totals": dict(totals),
        "rates": {
            kind: rate(totals[f"{kind}_covered"], totals[f"{kind}_total"])
            for kind in ("claim", "evidence", "recommendation")},
        "per_issue": {issue_id: dict(stats)
                      for issue_id, stats in sorted(per_issue.items())},
    }
    output = args.output or (
        config.ENRICH_ROOT / args.docket / "retrieval_coverage.json")
    output.write_text(json.dumps(report, indent=1))
    print(json.dumps({"rates": report["rates"],
                      "totals": report["totals"],
                      "gold": report["gold"]}, indent=1))
    for issue_id, stats in report["per_issue"].items():
        claim = rate(stats.get("claim_covered", 0),
                     stats.get("claim_total", 0))
        evidence = rate(stats.get("evidence_covered", 0),
                        stats.get("evidence_total", 0))
        print(f"{issue_id}: claim {claim:.0%} "
              f"({stats.get('claim_covered', 0)}/{stats.get('claim_total', 0)}) | "
              f"evidence {evidence:.0%} "
              f"({stats.get('evidence_covered', 0)}/{stats.get('evidence_total', 0)})")
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())