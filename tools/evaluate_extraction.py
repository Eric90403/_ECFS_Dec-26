#!/usr/bin/env python3
"""Evaluate extraction quality against the REVIEWED gold set.

Metrics (computed only on gold rows with review_status == 'reviewed'):
  - position detection P/R/F1 (issue_id presence per filing)
  - stance P/R/F1 on positions whose issue_id was detected
  - argument-type micro P/R/F1 on detected issues
  - recommendation canonical-match rate
  - argument quote validity + sentence/line-boundary rate
  - filing-level zero-error rate

Candidate extraction dirs may be repeated; every candidate is scored against
the SAME reviewed gold rows (no re-prefill, no cross-contamination). Writes
a JSON report for the owner gate.

Usage:
    venv/bin/python tools/evaluate_extraction.py --docket 25-110
    venv/bin/python tools/evaluate_extraction.py --docket 25-110 \
        --gold-dir /mnt/data/_ECFS_/gold/25-110 \
        --extractions-dir /mnt/data/_ECFS_/enrichment/25-110-xhigh/extractions \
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
from lib.extract_schema import (norm_quote, quote_in_source,
                                span_at_boundary)


def position_pairs(positions):
    return Counter((position.get("issue_id"), position.get("stance"))
                   for position in positions)


def multiset_counts(predicted, gold):
    """Legacy stance-pair multiset counts (kept for compatibility)."""
    predicted_counts = position_pairs(predicted)
    gold_counts = position_pairs(gold)
    true_positive = sum((predicted_counts & gold_counts).values())
    false_positive = sum((predicted_counts - gold_counts).values())
    false_negative = sum((gold_counts - predicted_counts).values())
    return true_positive, false_positive, false_negative


def prf(true_positive, false_positive, false_negative):
    precision = (true_positive / (true_positive + false_positive)
                 if true_positive + false_positive else 0.0)
    recall = (true_positive / (true_positive + false_negative)
              if true_positive + false_negative else 0.0)
    f1 = (2 * precision * recall / (precision + recall)
          if precision + recall else 0.0)
    return {"precision": precision, "recall": recall, "f1": f1,
            "true_positive": true_positive, "false_positive": false_positive,
            "false_negative": false_negative}


def load_gold_rows(gold_dir, reviewed_only=True):
    """Load gold worksheets; by default ONLY review_status == 'reviewed'.

    Returns (rows, skipped) where rows is keyed by submission_id and skipped
    counts the statuses that were excluded.
    """
    gold_dir = Path(gold_dir)
    rows = {}
    skipped = Counter()
    for path in sorted(gold_dir.glob("*.gold.json")):
        gold = json.loads(path.read_text())
        status = gold.get("review_status", "prefill_unreviewed")
        if reviewed_only and status != "reviewed":
            skipped[status] += 1
            continue
        rows[gold["submission_id"]] = gold
    return rows, skipped


def recommendation_key(position, canonical_text):
    recommendation = position.get("recommendation")
    if isinstance(recommendation, dict):  # D62 span object
        recommendation = recommendation.get("quote")
    text = norm_quote(recommendation or "").lower()
    if not text:
        return None
    return canonical_text.get(text, text)


def recommendation_matches(predicted, gold, canonical_text):
    gold_by_pair = {}
    for position in gold:
        gold_by_pair.setdefault(
            (position.get("issue_id"), position.get("stance")), []).append(position)
    matched = correct = 0
    for position in predicted:
        key = recommendation_key(position, canonical_text)
        if key is None:
            continue
        pair = (position.get("issue_id"), position.get("stance"))
        candidates = gold_by_pair.get(pair, [])
        if not candidates:
            continue
        matched += 1
        gold_keys = {recommendation_key(candidate, canonical_text)
                     for candidate in candidates}
        if key in gold_keys:
            correct += 1
    return correct, matched


def argument_spans(argument):
    """Yield (kind, span) for every span object of a v4 argument."""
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


def span_chunk_ids(span):
    """Chunk ids covering a span (D71 cross-chunk spans carry chunk_ids)."""
    chunk_ids = span.get("chunk_ids")
    if isinstance(chunk_ids, list) and chunk_ids:
        return chunk_ids
    return [span.get("chunk_id")]


def argument_quote_valid(position, source_chunks):
    arguments = [argument for argument in position.get("arguments", [])
                 if isinstance(argument, dict)]
    if not arguments:
        return 0, 0, 0
    valid = bounded = total = 0
    for argument in arguments:
        for kind, span in argument_spans(argument):
            total += 1
            chunks = [source_chunks.get(str(chunk_id))
                      for chunk_id in span_chunk_ids(span)]
            if not chunks or any(chunk is None for chunk in chunks):
                continue
            joined = " ".join(chunk.get("text", "") for chunk in chunks)
            quote = span.get("quote", "")
            if (span.get("page") == chunks[0].get("page")
                    and quote_in_source(quote, joined)):
                valid += 1
                if span_at_boundary(quote, joined):
                    bounded += 1
    return valid, bounded, total


def issue_set(positions):
    return {position.get("issue_id") for position in positions
            if position.get("issue_id") is not None}


def stance_counts(positions, issue_filter):
    counts = Counter()
    for position in positions:
        issue_id = position.get("issue_id")
        if issue_id in issue_filter:
            counts[(issue_id, position.get("stance"))] += 1
    return counts


def argument_type_counts(positions, issue_filter):
    counts = Counter()
    for position in positions:
        issue_id = position.get("issue_id")
        if issue_id not in issue_filter:
            continue
        for argument in position.get("arguments", []):
            if isinstance(argument, dict):
                counts[(issue_id, argument.get("arg_type"))] += 1
    return counts


def evaluate(extractions, gold_rows, canonical_recommendations, aliases=None):
    canonical_text = aliases or {
        norm_quote(rec["rec_text"]).lower(): rec["rec_id"]
        for rec in canonical_recommendations}
    totals = Counter()
    filing_reports = []
    for sid, gold in sorted(gold_rows.items()):
        gold_positions = gold.get("gold_positions", gold.get("positions", []))
        extraction = extractions.get(sid, {})
        predicted = list(extraction.get("positions", []))
        gold_issues = issue_set(gold_positions)
        predicted_issues = issue_set(predicted)
        matched_issues = gold_issues & predicted_issues

        det_tp = len(matched_issues)
        det_fp = len(predicted_issues - gold_issues)
        det_fn = len(gold_issues - predicted_issues)
        totals.update(detection_tp=det_tp, detection_fp=det_fp,
                      detection_fn=det_fn)

        gold_stances = stance_counts(gold_positions, matched_issues)
        pred_stances = stance_counts(predicted, matched_issues)
        stance_tp = sum((gold_stances & pred_stances).values())
        stance_fp = sum((pred_stances - gold_stances).values())
        stance_fn = sum((gold_stances - pred_stances).values())
        totals.update(stance_tp=stance_tp, stance_fp=stance_fp,
                      stance_fn=stance_fn)

        gold_args = argument_type_counts(gold_positions, matched_issues)
        pred_args = argument_type_counts(predicted, matched_issues)
        arg_tp = sum((gold_args & pred_args).values())
        arg_fp = sum((pred_args - gold_args).values())
        arg_fn = sum((gold_args - pred_args).values())
        totals.update(argument_type_tp=arg_tp, argument_type_fp=arg_fp,
                      argument_type_fn=arg_fn)

        correct, matched = recommendation_matches(
            predicted, gold_positions, canonical_text)
        totals.update(recommendation_correct=correct,
                      recommendation_matched=matched)
        source_chunks = gold.get("source_chunks", {})
        for position in predicted:
            valid, bounded, count = argument_quote_valid(position, source_chunks)
            totals.update(argument_quotes_valid=valid,
                          arguments_bounded=bounded, arguments=count)
        totals["filings"] += 1
        if not extraction.get("validation_errors"):
            totals["zero_error_filings"] += 1
        filing_reports.append({
            "submission_id": sid,
            "review_status": gold.get("review_status"),
            "predicted_positions": len(predicted),
            "gold_positions": len(gold_positions),
            "detection_tp": det_tp, "detection_fp": det_fp,
            "detection_fn": det_fn,
            "stance_tp": stance_tp, "stance_fp": stance_fp,
            "stance_fn": stance_fn,
            "argument_type_tp": arg_tp, "argument_type_fp": arg_fp,
            "argument_type_fn": arg_fn,
            "recommendation_correct": correct,
            "recommendation_matched": matched,
        })
    detection = prf(totals["detection_tp"], totals["detection_fp"],
                    totals["detection_fn"])
    stance = prf(totals["stance_tp"], totals["stance_fp"],
                 totals["stance_fn"])
    argument_type = prf(totals["argument_type_tp"],
                        totals["argument_type_fp"],
                        totals["argument_type_fn"])
    metrics = {
        "detection": detection,
        "stance": stance,
        "argument_type": argument_type,
        # aliases kept for compatibility: detection-level P/R/F1 + counts
        "precision": detection["precision"],
        "recall": detection["recall"],
        "f1": detection["f1"],
        "true_positive": detection["true_positive"],
        "false_positive": detection["false_positive"],
        "false_negative": detection["false_negative"],
        "recommendation_match_rate": (
            totals["recommendation_correct"] / totals["recommendation_matched"]
            if totals["recommendation_matched"] else 0.0),
        "argument_quote_validity": (
            totals["argument_quotes_valid"] / totals["arguments"]
            if totals["arguments"] else 0.0),
        "argument_span_boundary_rate": (
            totals["arguments_bounded"] / totals["arguments"]
            if totals["arguments"] else 0.0),
        "filing_zero_error_rate": (
            totals["zero_error_filings"] / totals["filings"]
            if totals["filings"] else 0.0),
        "filings_evaluated": totals["filings"],
    }
    return {"metrics": metrics, "totals": dict(totals),
            "filings": filing_reports}


def load_extractions(directory):
    return {path.stem: json.loads(path.read_text())
            for path in Path(directory).glob("*.json")}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docket", default="25-110")
    parser.add_argument("--gold-dir", type=Path, default=None)
    parser.add_argument("--extractions-dir", type=Path, action="append",
                        default=None,
                        help="candidate extraction dir; repeatable; every "
                             "candidate is scored against the same reviewed gold")
    parser.add_argument("--output", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    enrichment = config.ENRICH_ROOT / args.docket
    gold_dir = args.gold_dir or (config.GOLD_ROOT / args.docket)
    output = args.output or (enrichment / "evaluation.json")
    gold_rows, skipped = load_gold_rows(gold_dir)
    if not gold_rows:
        print(f"WARNING: no reviewed gold rows in {gold_dir} "
              f"(skipped: {dict(skipped)})")
    recommendations = []
    aliases = None
    rec_path = enrichment / "recommendations.json"
    if rec_path.exists():
        rec_data = json.loads(rec_path.read_text())
        recommendations = rec_data.get("canonical_recommendations", [])
        aliases = rec_data.get("recommendation_aliases")
    extraction_dirs = args.extractions_dir or [enrichment / "extractions"]
    gold_summary = {
        "dir": str(gold_dir),
        "reviewed_filings": len(gold_rows),
        "skipped_unreviewed": dict(skipped),
    }
    if len(extraction_dirs) == 1:
        result = evaluate(load_extractions(extraction_dirs[0]), gold_rows,
                          recommendations, aliases=aliases)
        report = {"gold": gold_summary,
                  "extractions_dir": str(extraction_dirs[0]), **result}
    else:
        report = {"gold": gold_summary, "candidates": {}}
        for directory in extraction_dirs:
            report["candidates"][str(directory)] = evaluate(
                load_extractions(directory), gold_rows, recommendations,
                aliases=aliases)
    output.write_text(json.dumps(report, indent=1))
    if len(extraction_dirs) == 1:
        print(json.dumps(report["metrics"], indent=1))
        print("gold:", gold_summary)
    else:
        for directory, result in report["candidates"].items():
            metrics = result["metrics"]
            print(directory)
            print("  detection", {k: round(v, 3) for k, v in
                                  metrics["detection"].items()
                                  if k in ("precision", "recall", "f1")})
            print("  stance   ", {k: round(v, 3) for k, v in
                                  metrics["stance"].items()
                                  if k in ("precision", "recall", "f1")})
            print("  arg_type ", {k: round(v, 3) for k, v in
                                  metrics["argument_type"].items()
                                  if k in ("precision", "recall", "f1")})
        print("gold:", gold_summary)
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())