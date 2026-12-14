#!/usr/bin/env python3
"""Load validated V2 enrichment into Neo4j (idempotent, provenance-first).

Inputs come from DATA_ROOT/enrichment/<docket>/:
  issues.json
  extractions/<sid>.json
  recommendations.json

Full filing text remains in chunks/Qdrant; Argument nodes carry only the
verbatim quote, page, chunk id, and extractor provenance. Invalid positions
identified during extraction repair are never loaded.

Usage:
    venv/bin/python load/load_enrichment.py --docket 25-110
    venv/bin/python load/load_enrichment.py --docket 25-110 --replace-docket
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import run_write, install_schema
from tools.canonicalize_recommendations import (extraction_positions,
                                                 recommendation_key,
                                                 recommendation_text)

CONSTRAINTS = [
    "CREATE CONSTRAINT issue_id IF NOT EXISTS FOR (i:Issue) REQUIRE i.issue_id IS UNIQUE",
    "CREATE CONSTRAINT position_id IF NOT EXISTS FOR (p:Position) REQUIRE p.position_id IS UNIQUE",
    "CREATE CONSTRAINT recommendation_id IF NOT EXISTS FOR (r:Recommendation) REQUIRE r.rec_id IS UNIQUE",
    "CREATE CONSTRAINT argument_id IF NOT EXISTS FOR (a:Argument) REQUIRE a.argument_id IS UNIQUE",
    "CREATE CONSTRAINT technology_id IF NOT EXISTS FOR (t:Technology) REQUIRE t.tech_id IS UNIQUE",
    "CREATE CONSTRAINT spectrum_band_id IF NOT EXISTS FOR (s:SpectrumBand) REQUIRE s.band_id IS UNIQUE",
    "CREATE CONSTRAINT experiment_id IF NOT EXISTS FOR (e:Experiment) REQUIRE e.experiment_id IS UNIQUE",
    "CREATE INDEX position_docket IF NOT EXISTS FOR (p:Position) ON (p.docket)",
    "CREATE INDEX argument_arg_type IF NOT EXISTS FOR (a:Argument) ON (a.arg_type)",
    "CREATE INDEX issue_docket IF NOT EXISTS FOR (i:Issue) ON (i.docket)",
    "CREATE INDEX recommendation_issue IF NOT EXISTS FOR (r:Recommendation) ON (r.issue_id)",
]


def stable_id(prefix, *parts):
    return prefix + ":" + hashlib.sha1(
        "|".join(str(part) for part in parts).encode()).hexdigest()[:20]


def position_id(sid, issue_id, index):
    return stable_id("pos", sid, issue_id, index)


def argument_id(pos_id, index):
    return stable_id("arg", pos_id, index)


def install_enrichment_schema():
    count = install_schema()
    for statement in CONSTRAINTS:
        run_write(statement)
    return count + len(CONSTRAINTS)


def replace_docket(docket):
    for label in ("Position", "Argument", "Recommendation", "Issue"):
        run_write(f"MATCH (n:{label} {{docket:$docket}}) DETACH DELETE n",
                  docket=docket)


def load_issues(issues):
    for issue in issues:
        run_write(
            "MERGE (i:Issue {issue_id:$issue_id}) "
            "SET i.name=$name, i.category=$category, i.noi_para=$noi_para, "
            "i.description=$description, i.quote=$quote, i.docket=$docket, "
            "i.source=$source, i.source_doc=$source_doc, i.anchor_ref=$anchor_ref",
            issue_id=issue["issue_id"],
            name=issue.get("name"),
            category=issue.get("category"),
            noi_para=issue.get("noi_para"),
            description=issue.get("description"),
            quote=issue.get("quote"),
            docket=issue.get("docket"),
            source=issue.get("source"),
            source_doc=issue.get("source_doc"),
            anchor_ref=issue.get("anchor_ref"),
        )


def loadable_positions(extractions):
    """Flatten extractions, dropping positions that failed validation."""
    positions = []
    for sid in sorted(extractions):
        extraction = extractions[sid]
        valid = extraction.get("valid_position_indices")
        if valid is None:
            if extraction.get("validation_errors"):
                continue
            valid = list(range(len(extraction.get("positions", []))))
        valid = set(valid)
        for index, raw in enumerate(extraction.get("positions", [])):
            if index not in valid:
                continue
            position = dict(raw)
            position["submission_id"] = sid
            position["_index"] = index
            position["_key"] = f"{sid}|{position.get('issue_id')}|{index}"
            positions.append(position)
    return positions


def aggregate_candidates(extractions):
    """One DISCUSSES edge per filing/issue: best candidate + count."""
    grouped = {}
    for sid, extraction in extractions.items():
        for candidate in extraction.get("candidates", []):
            issue_id = candidate.get("issue_id")
            if not issue_id:
                continue
            key = (sid, issue_id)
            current = grouped.get(key)
            score = float(candidate.get("score", 0.0))
            if current is None:
                grouped[key] = {"sid": sid, "issue_id": issue_id,
                                "score": score, "chunk_id": candidate.get("chunk_id"),
                                "candidate_count": 1}
            else:
                current["candidate_count"] += 1
                if score > current["score"]:
                    current["score"] = score
                    current["chunk_id"] = candidate.get("chunk_id")
    return sorted(grouped.values(), key=lambda row: (row["sid"], row["issue_id"]))


def load_candidates(extractions, docket):
    for row in aggregate_candidates(extractions):
        run_write(
            "MATCH (f:Filing {submission_id:$sid}), "
            "(i:Issue {issue_id:$issue_id}) "
            "MERGE (f)-[r:DISCUSSES]->(i) "
            "SET r.score=$score, r.chunk_id=$chunk_id, "
            "r.candidate_count=$candidate_count, r.docket=$docket",
            docket=docket, **row)


def load_recommendations(data, docket):
    for rec in data.get("canonical_recommendations", []):
        run_write(
            "MATCH (i:Issue {issue_id:$issue_id}) "
            "MERGE (r:Recommendation {rec_id:$rec_id}) "
            "SET r.rec_text=$rec_text, r.issue_id=$issue_id, "
            "r.support_count=$support_count, r.filing_count=$filing_count, "
            "r.docket=$docket "
            "MERGE (r)-[:ON_ISSUE]->(i)",
            docket=docket, **rec)


def load_positions(positions, data, docket):
    pos_ids = {}
    for position in positions:
        pos_id = position_id(position["submission_id"],
                             position["issue_id"], position["_index"])
        pos_ids[position["_key"]] = pos_id
    exact_map = data.get("exact_positions", {})
    rec_map = data.get("rec_key_to_canonical_rec_id", {})
    extraction_meta = {
        sid: {"extractor": extraction.get("extractor"),
              "extractor_version": extraction.get("extractor_version"),
              "extracted_at": extraction.get("extracted_at")}
        for sid, extraction in data.get("extractions", {}).items()
    }

    for position in positions:
        sid = position["submission_id"]
        pos_id = pos_ids[position["_key"]]
        meta = extraction_meta.get(sid, {})
        duplicate_key = exact_map.get(position["_key"])
        duplicate_id = pos_ids.get(duplicate_key) if duplicate_key else None
        if duplicate_id == pos_id:
            duplicate_id = None
        run_write(
            "MATCH (f:Filing {submission_id:$sid}), "
            "(i:Issue {issue_id:$issue_id}) "
            "MERGE (p:Position {position_id:$position_id}) "
            "SET p.docket=$docket, p.stance=$stance, "
            "p.recommendation_text=$recommendation_text, "
            "p.confidence=$confidence, p.extractor=$extractor, "
            "p.extractor_version=$extractor_version, "
            "p.extracted_at=$extracted_at, p.duplicate_of=$duplicate_of "
            "MERGE (f)-[:HAS_POSITION]->(p) "
            "MERGE (p)-[:ON_ISSUE]->(i) "
            "WITH p "
            "MATCH (f2:Filing {submission_id:$sid})-[:FILED_BY]->(filer:Filer) "
            "MERGE (filer)-[:TAKES_POSITION]->(p) "
            "WITH p "
            "OPTIONAL MATCH (canonical:Position {position_id:$duplicate_of}) "
            "FOREACH (_ IN CASE WHEN canonical IS NULL THEN [] ELSE [1] END | "
            "MERGE (p)-[:DUPLICATE_OF]->(canonical))",
            sid=sid, issue_id=position.get("issue_id"),
            position_id=pos_id, docket=docket,
            stance=position.get("stance"),
            recommendation_text=recommendation_text(position.get("recommendation")) or None,
            confidence=position.get("confidence"),
            extractor=meta.get("extractor"),
            extractor_version=meta.get("extractor_version"),
            extracted_at=meta.get("extracted_at"),
            duplicate_of=duplicate_id)

        if recommendation_text(position.get("recommendation")):
            rec_key = recommendation_key(position, position["_index"])
            rec_id = rec_map.get(rec_key)
            if rec_id:
                run_write(
                    "MATCH (p:Position {position_id:$position_id}), "
                    "(r:Recommendation {rec_id:$rec_id}) "
                    "MERGE (p)-[:PROPOSES]->(r)",
                    position_id=pos_id, rec_id=rec_id)

        for index, argument in enumerate(position.get("arguments", [])):
            if not isinstance(argument, dict):
                continue
            arg_id = argument_id(pos_id, index)
            cs = argument.get("claim_span") if isinstance(argument.get("claim_span"), dict) else {}
            quote = argument.get("quote") or cs.get("quote")
            claim = argument.get("claim") or quote
            page = argument.get("page") if argument.get("page") is not None else cs.get("page")
            chunk_id = argument.get("chunk_id") if argument.get("chunk_id") is not None else cs.get("chunk_id")
            run_write(
                "MATCH (p:Position {position_id:$position_id}) "
                "MERGE (a:Argument {argument_id:$argument_id}) "
                "SET a.docket=$docket, a.doc_id=$doc_id, a.arg_type=$arg_type, "
                "a.claim=$claim, a.quote=$quote, a.page=$page, "
                "a.chunk_id=$chunk_id, a.extractor=$extractor, "
                "a.extractor_version=$extractor_version, "
                "a.extracted_at=$extracted_at "
                "MERGE (p)-[:HAS_ARGUMENT]->(a)",
                position_id=pos_id, argument_id=arg_id, docket=docket,
                doc_id=sid, arg_type=argument.get("arg_type"),
                claim=claim, quote=quote,
                page=page, chunk_id=chunk_id,
                extractor=meta.get("extractor"),
                extractor_version=meta.get("extractor_version"),
                extracted_at=meta.get("extracted_at"))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docket_pos", nargs="?", default=None)
    parser.add_argument("--docket", default=None)
    parser.add_argument("--issues", type=Path, default=None)
    parser.add_argument("--extractions", type=Path, default=None)
    parser.add_argument("--recommendations", type=Path, default=None)
    parser.add_argument("--replace-docket", action="store_true",
                        help="delete this docket's derived nodes before reload")
    parser.add_argument("--skip-candidates", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    docket = args.docket or args.docket_pos or "25-110"
    root = config.ENRICH_ROOT / docket
    issues_path = args.issues or (root / "issues.json")
    extraction_dir = args.extractions or (root / "extractions")
    rec_path = args.recommendations or (root / "recommendations.json")

    issues = json.loads(issues_path.read_text())
    extractions = {}
    if extraction_dir.exists():
        for path in sorted(extraction_dir.glob("*.json")):
            extractions[path.stem] = json.loads(path.read_text())
    rec_data = json.loads(rec_path.read_text()) if rec_path.exists() else {}
    rec_data["extractions"] = extractions

    install_enrichment_schema()
    if args.replace_docket:
        replace_docket(docket)
    load_issues(issues)
    if not args.skip_candidates:
        load_candidates(extractions, docket)
    load_recommendations(rec_data, docket)
    positions = loadable_positions(extractions)
    load_positions(positions, rec_data, docket)

    counts = run_write(
        "MATCH (p:Position {docket:$docket}) WITH count(p) AS positions "
        "MATCH (a:Argument {docket:$docket}) WITH positions, count(a) AS arguments "
        "MATCH (r:Recommendation {docket:$docket}) "
        "RETURN positions, arguments, count(r) AS recommendations",
        docket=docket)
    print(f"loaded {docket}: issues={len(issues)} positions={len(positions)} "
          f"arguments={sum(len(p.get('arguments', [])) for p in positions)} "
          f"recommendations={len(rec_data.get('canonical_recommendations', []))}")
    if counts:
        print("graph:", dict(counts[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())