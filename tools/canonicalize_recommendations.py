#!/usr/bin/env python3
"""Canonicalize extracted recommendations for graph loading.

Two complementary passes:
  * exact dedupe on normalized position/recommendation text (re-filed copies)
  * semantic clustering of recommendation text per issue, with a medoid label

Writes DATA_ROOT/enrichment/<docket>/recommendations.json. Raw extractions are
never mutated. Use --fresh to recompute the embedding cache.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.extract_schema import norm_quote
from lib.llm import embed
from lib.cluster import greedy_clusters, medoid


def position_key(position, index):
    return f"{position['submission_id']}|{position['issue_id']}|{index}"


def recommendation_key(position, index):
    return f"{position['submission_id']}|r:{position['issue_id']}|{index}"


def extraction_positions(extractions, valid_only=True):
    """Flatten extractions, preserving deterministic per-filing position index.

    With valid_only, positions rejected by extraction validation are excluded
    from canonicalization and recommendation counts.
    """
    positions = []
    for sid in sorted(extractions):
        extraction = extractions[sid]
        if valid_only:
            valid = extraction.get("valid_position_indices")
            if valid is None and extraction.get("validation_errors"):
                valid = []
            if valid is not None:
                valid = set(valid)
        else:
            valid = None
        for index, raw in enumerate(extraction.get("positions", [])):
            if valid is not None and index not in valid:
                continue
            position = dict(raw)
            position["submission_id"] = sid
            position["_index"] = index
            position["_key"] = position_key(position, index)
            positions.append(position)
    return positions


def recommendation_text(value) -> str:
    """Extract normalized recommendation text from either legacy str or extract-v4 span dict."""
    if isinstance(value, dict):
        return norm_quote(value.get("quote") or "")
    return norm_quote(value or "")


def position_signature(position):
    def _arg_sig(argument):
        cs = argument.get("claim_span") if isinstance(argument.get("claim_span"), dict) else {}
        claim = argument.get("claim") or cs.get("quote") or ""
        quote = argument.get("quote") or cs.get("quote") or ""
        return (argument.get("arg_type"), norm_quote(claim).lower(), norm_quote(quote).lower())

    arguments = tuple(sorted(
        _arg_sig(argument)
        for argument in position.get("arguments", [])
        if isinstance(argument, dict)))
    return (position.get("issue_id"), position.get("stance"),
            recommendation_text(position.get("recommendation")).lower(), arguments)


def exact_dedup(positions):
    """Map every position key to a representative of its exact-text group."""
    groups = defaultdict(list)
    for position in positions:
        groups[position_signature(position)].append(position["_key"])
    mapping = {}
    for keys in groups.values():
        representative = keys[0]
        for key in keys:
            mapping[key] = representative
    return mapping


def recommendation_entries(positions):
    entries = []
    for position in positions:
        text = recommendation_text(position.get("recommendation"))
        if not text:
            continue
        entry = dict(position)
        entry["rec_key"] = recommendation_key(position, position["_index"])
        entry["rec_text"] = text
        entries.append(entry)
    return entries


def rec_id(issue_id, text):
    signature = f"{issue_id}|{norm_quote(text).lower()}"
    return "rec:" + hashlib.sha1(signature.encode()).hexdigest()[:16]


def exact_recommendation_dedup(entries):
    groups = defaultdict(list)
    for entry in entries:
        key = (entry["issue_id"], norm_quote(entry["rec_text"]).lower())
        groups[key].append(entry["rec_key"])
    mapping = {}
    for keys in groups.values():
        for key in keys:
            mapping[key] = keys[0]
    return mapping


def semantic_recommendation_clusters(entries, vectors, threshold=0.92):
    """Map each recommendation key to its issue-local cluster medoid key."""
    by_issue = defaultdict(list)
    for entry in entries:
        by_issue[entry["issue_id"]].append(entry)
    mapping = {}
    for issue_entries in by_issue.values():
        keys = [entry["rec_key"] for entry in issue_entries]
        if len(keys) == 1:
            mapping[keys[0]] = keys[0]
            continue
        clusters = greedy_clusters(
            keys, [vectors[key] for key in keys], threshold=threshold)
        by_key = {entry["rec_key"]: entry for entry in issue_entries}
        for cluster in clusters:
            center = medoid(cluster, [vectors[key] for key in cluster])
            for key in cluster:
                mapping[key] = center
    return mapping


def build_recommendations(positions, vectors, threshold=0.92):
    entries = recommendation_entries(positions)
    exact_positions = exact_dedup(positions)
    exact_recs = exact_recommendation_dedup(entries)
    semantic = semantic_recommendation_clusters(entries, vectors, threshold)
    entry_by_key = {entry["rec_key"]: entry for entry in entries}

    groups = defaultdict(list)
    for entry in entries:
        canonical_key = semantic.get(
            entry["rec_key"], exact_recs.get(entry["rec_key"], entry["rec_key"]))
        groups[canonical_key].append(entry)

    recommendations = []
    key_to_rec = {}
    for canonical_key, members in groups.items():
        representative = entry_by_key.get(canonical_key, members[0])
        identifier = rec_id(representative["issue_id"], representative["rec_text"])
        recommendations.append({
            "rec_id": identifier,
            "issue_id": representative["issue_id"],
            "rec_text": representative["rec_text"],
            "support_count": len(members),
            "filing_count": len({entry["submission_id"] for entry in members}),
            "filing_sids": sorted({entry["submission_id"] for entry in members}),
        })
        for member in members:
            key_to_rec[member["rec_key"]] = identifier
    recommendations.sort(key=lambda row: (row["issue_id"], -row["filing_count"],
                                          row["rec_id"]))
    aliases = {}
    for entry in entries:
        identifier = key_to_rec.get(entry["rec_key"])
        if identifier:
            aliases[norm_quote(entry["rec_text"]).lower()] = identifier
    return {
        "exact_positions": exact_positions,
        "exact_recommendations": exact_recs,
        "semantic_recommendations": semantic,
        "rec_key_to_canonical_rec_id": key_to_rec,
        "canonical_recommendations": recommendations,
        "recommendation_aliases": aliases,
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docket", nargs="?", default="25-110")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="alternate enrichment dir (default: ENRICH_ROOT/<docket>)")
    parser.add_argument("--threshold", type=float, default=0.92)
    parser.add_argument("--fresh", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    out = args.out_dir or (config.ENRICH_ROOT / args.docket)
    extractions = {}
    for path in sorted((out / "extractions").glob("*.json")):
        data = json.loads(path.read_text())
        extractions[path.stem] = data
    positions = extraction_positions(extractions)
    entries = recommendation_entries(positions)
    cache = out / "recommendation_vectors.json"
    vectors = {} if args.fresh or not cache.exists() else json.loads(cache.read_text())
    missing = [entry for entry in entries if entry["rec_key"] not in vectors]
    if missing:
        for i in range(0, len(missing), 64):
            batch = missing[i:i + 64]
            embedded = embed([entry["rec_text"] for entry in batch])
            for entry, vector in zip(batch, embedded):
                vectors[entry["rec_key"]] = vector
        cache.write_text(json.dumps(vectors))
    result = build_recommendations(positions, vectors, args.threshold)
    result["docket"] = args.docket
    (out / "recommendations.json").write_text(json.dumps(result, indent=1))
    print(f"positions={len(positions)} exact_groups="
          f"{len(set(result['exact_positions'].values()))} "
          f"recommendations={len(result['canonical_recommendations'])} "
          f"semantic_groups={len(set(result['semantic_recommendations'].values()))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())