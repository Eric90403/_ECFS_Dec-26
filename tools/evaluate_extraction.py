#!/usr/bin/env python3
"""Evaluate extraction quality against the reviewed gold set.

Metrics: position precision/recall/F1 (issue_id + stance), recommendation
canonical-match rate, argument quote validity against cited source chunks,
and filing-level zero-error rate. Writes a JSON report for the owner gate.

Usage:
    venv/bin/python tools/evaluate_extraction.py --docket 25-110
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.extract_schema import norm_quote, quote_in_source


def position_pairs(positions):
    return Counter((position.get("issue_id"), position.get("stance"))
                   for position in positions)


def multiset_counts(predicted, gold):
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


def recommendation_key(position, canonical_text):
    text = norm_quote(position.get("recommendation") or "").lower()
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


def argument_quote_valid(position, source_chunks):
    arguments = [argument for argument in position.get("arguments", [])
                 if isinstance(argument, dict)]
    if not arguments:
        return 0, 0
    valid = 0
    for argument in arguments:
        chunk = source_chunks.get(str(argument.get("chunk_id")))
        if not chunk:
            continue
        if (argument.get("page") == chunk.get("page")
                and quote_in_source(argument.get("quote", ""), chunk.get("text", ""))):
            valid += 1
    return valid, len(arguments)


def evaluate(extractions, gold_rows, canonical_recommendations, aliases=None):
    canonical_text = aliases or {
        norm_quote(rec["rec_text"]).lower(): rec["rec_id"]
        for rec in canonical_recommendations}
    totals = Counter()
    filing_reports = []
    for sid, gold in sorted(gold_rows.items()):
        gold_positions = gold.get("gold_positions", gold.get("positions", []))
        extraction = extractions.get(sid, {})
        valid_indices = extraction.get("valid_position_indices")
        all_positions = extraction.get("positions", [])
        if valid_indices is None:
            predicted = ([] if extraction.get("validation_errors")
                         else list(all_positions))
        else:
            predicted = [all_positions[index] for index in valid_indices
                         if 0 <= index < len(all_positions)]
        true_positive, false_positive, false_negative = multiset_counts(
            predicted, gold_positions)
        totals.update(true_positive=true_positive, false_positive=false_positive,
                      false_negative=false_negative)
        correct, matched = recommendation_matches(
            predicted, gold_positions, canonical_text)
        totals.update(recommendation_correct=correct,
                      recommendation_matched=matched)
        source_chunks = gold.get("source_chunks", {})
        for position in predicted:
            valid, count = argument_quote_valid(position, source_chunks)
            totals.update(argument_quotes_valid=valid, arguments=count)
        totals["filings"] += 1
        if not extraction.get("validation_errors"):
            totals["zero_error_filings"] += 1
        filing_reports.append({
            "submission_id": sid,
            "review_status": gold.get("review_status"),
            "predicted_positions": len(predicted),
            "gold_positions": len(gold_positions),
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "recommendation_correct": correct,
            "recommendation_matched": matched,
        })
    metrics = prf(totals["true_positive"], totals["false_positive"],
                  totals["false_negative"])
    metrics["recommendation_match_rate"] = (
        totals["recommendation_correct"] / totals["recommendation_matched"]
        if totals["recommendation_matched"] else 0.0)
    metrics["argument_quote_validity"] = (
        totals["argument_quotes_valid"] / totals["arguments"]
        if totals["arguments"] else 0.0)
    metrics["filing_zero_error_rate"] = (
        totals["zero_error_filings"] / totals["filings"]
        if totals["filings"] else 0.0)
    return {"metrics": metrics, "totals": dict(totals),
            "filings": filing_reports}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docket", default="25-110")
    parser.add_argument("--gold-dir", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    enrichment = config.ENRICH_ROOT / args.docket
    gold_dir = args.gold_dir or (config.GOLD_ROOT / args.docket)
    output = args.output or (enrichment / "evaluation.json")
    extractions = {}
    for path in (enrichment / "extractions").glob("*.json"):
        extractions[path.stem] = json.loads(path.read_text())
    gold_rows = {}
    for path in sorted(gold_dir.glob("*.gold.json")):
        gold = json.loads(path.read_text())
        gold_rows[gold["submission_id"]] = gold
    recommendations = []
    aliases = None
    rec_path = enrichment / "recommendations.json"
    if rec_path.exists():
        rec_data = json.loads(rec_path.read_text())
        recommendations = rec_data.get("canonical_recommendations", [])
        aliases = rec_data.get("recommendation_aliases")
    report = evaluate(extractions, gold_rows, recommendations,
                      aliases=rec_data.get("recommendation_aliases"))
    statuses = Counter(gold.get("review_status") for gold in gold_rows.values())
    report["review_status"] = dict(statuses)
    output.write_text(json.dumps(report, indent=1))
    print(json.dumps(report["metrics"], indent=1))
    print("review statuses:", dict(statuses))
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())