#!/usr/bin/env python3
"""Retrieval-driven extraction (D69): per issue, retrieve the filing's
most relevant chunks from Qdrant and extract from those alone.

No whole-filing or window prompts, no embedding/reranker calls: issue
vectors come from the docket's cached issue_vectors.json, chunk vectors
from Qdrant payload. Each issue is one small prompt, so long filings never
hit the attention-dilution bail. Output shape matches extract_positions.

Usage:
    ECFS_NO_VECTOR_CALLS=1 /mnt/data/embed/venv/bin/python \
        tools/extract_retrieval.py 25-110 --sids-file sids.json \
        --out-dir /mnt/data/_ECFS_/enrichment/25-110-rag
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.candidates import top_k
from lib.extract_schema import EXTRACTOR_VERSION
from tools.extract_positions import (build_extraction, build_prompt,
                                     extract_json, manifest_sids,
                                     scroll_filing_vectors)

RAG_VERSION = f"{EXTRACTOR_VERSION}-rag"


def select_issue_chunks(issue_vector, filing_chunks, k):
    """Top-k chunks for one issue, returned in filing order."""
    hits = top_k(issue_vector, filing_chunks, k)
    return sorted(hits, key=lambda chunk: chunk["id"])


def issue_extraction_path(run_dir, sid, issue_id):
    safe = issue_id.replace(":", "_").replace("/", "_")
    return run_dir / "issue_results" / sid / f"{safe}.json"


def extract_issue(sid, docket, issue, issue_vector, filing_chunks, args):
    from types import SimpleNamespace
    chunks = select_issue_chunks(issue_vector, filing_chunks, args.k)
    sub_args = SimpleNamespace(
        k=args.k, cap=max(args.k, 1), max_tokens=args.max_tokens,
        reasoning_effort=args.reasoning_effort)
    prompt = build_prompt([issue], chunks)
    try:
        obj, fell_back = extract_json(
            prompt, sub_args.max_tokens,
            reasoning_effort=sub_args.reasoning_effort)
    except Exception as exc:
        obj = {"positions": [], "parse_error": str(exc)}
        fell_back = False
    extraction, errors = build_extraction(
        obj, sid, docket, chunks, {issue["issue_id"]})
    if fell_back:
        extraction["extraction_retry"] = (
            "no-thinking" if args.reasoning_effort else "thinking")
    if isinstance(obj, dict) and obj.get("parse_error"):
        errors = list(errors) + [f"parse_error: {obj['parse_error']}"]
        extraction["validation_errors"] = errors
        extraction["valid_position_indices"] = []
    extraction["issue_id"] = issue["issue_id"]
    extraction["retrieved_chunk_ids"] = [chunk["id"] for chunk in chunks]
    extraction["extracted_at"] = time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return extraction


def combine_issue_results(results, sid, docket):
    positions = []
    errors = []
    candidates = {}
    for extraction in results:
        issue_id = extraction.get("issue_id")
        for error in extraction.get("validation_errors", []):
            errors.append(f"{issue_id}: {error}")
        for position in extraction.get("positions", []):
            positions.append(position)
        issue_candidates = extraction.get("candidates", [])
        if not issue_candidates:
            issue_candidates = [
                {"issue_id": issue_id, "chunk_id": chunk_id}
                for chunk_id in extraction.get("retrieved_chunk_ids", [])]
        for candidate in issue_candidates:
            candidates[(candidate.get("issue_id"),
                        candidate.get("chunk_id"))] = candidate
    return {
        "submission_id": sid,
        "docket": docket,
        "extractor": config.LLM_LABEL,
        "extractor_version": RAG_VERSION,
        "extracted_at": max((extraction.get("extracted_at", "")
                             for extraction in results), default=""),
        "positions": positions,
        "validation_errors": errors,
        "valid_position_indices": list(range(len(positions))),
        "candidates": list(candidates.values()),
        "retrieval": {"k": None},
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docket", nargs="?", default="25-110")
    parser.add_argument("--sid", default=None)
    parser.add_argument("--sids-file", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--k", type=int, default=6)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--max-tokens", type=int, default=32768)
    parser.add_argument("--reasoning-effort", default="xhigh")
    parser.add_argument("--fresh", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    from qdrant_client import QdrantClient

    args = parse_args(argv)
    enrichment = config.ENRICH_ROOT / args.docket
    run_dir = args.out_dir or enrichment
    extraction_dir = run_dir / "extractions"
    extraction_dir.mkdir(parents=True, exist_ok=True)
    issues = json.loads((enrichment / "issues.json").read_text())
    cache_path = enrichment / "issue_vectors.json"
    if not cache_path.exists():
        raise SystemExit(
            f"missing {cache_path}; refusing to call the embedding endpoint")
    issue_vectors = json.loads(cache_path.read_text())
    if args.sids_file:
        raw = args.sids_file.read_text()
        data = json.loads(raw) if args.sids_file.suffix == ".json" else raw
        sids = sorted(data["sids"] if isinstance(data, dict) else
                      data if isinstance(data, list) else raw.splitlines())
    else:
        sids = manifest_sids(
            config.RAW_ROOT / "ecfs-filing-text" / args.docket / "manifest.jsonl")
    if args.sid:
        sids = [sid for sid in sids if sid == args.sid]

    client = QdrantClient(url=config.QDRANT_URL, timeout=120)
    collection = config.docket_collection(args.docket)
    for sid in sids:
        filing_chunks = scroll_filing_vectors(client, collection, sid)
        if not filing_chunks:
            print(f"{sid}: no chunks, skip", flush=True)
            continue
        issue_dir = run_dir / "issue_results" / sid
        issue_dir.mkdir(parents=True, exist_ok=True)
        pending = [issue for issue in issues
                   if args.fresh or not issue_extraction_path(
                       run_dir, sid, issue["issue_id"]).exists()]
        print(f"{sid}: {len(filing_chunks)} chunks, "
              f"{len(pending)} issue calls (k={args.k})", flush=True)
        if pending:
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=args.workers) as pool:
                futures = {
                    pool.submit(extract_issue, sid, args.docket, issue,
                                issue_vectors[issue["issue_id"]],
                                filing_chunks, args): issue
                    for issue in pending}
                for future in concurrent.futures.as_completed(futures):
                    issue = futures[future]
                    extraction = future.result()
                    issue_extraction_path(
                        run_dir, sid, issue["issue_id"]).write_text(
                            json.dumps(extraction, indent=1))
        results = []
        for issue in issues:
            path = issue_extraction_path(run_dir, sid, issue["issue_id"])
            if path.exists():
                results.append(json.loads(path.read_text()))
        merged = combine_issue_results(results, sid, args.docket)
        merged["retrieval"] = {"k": args.k, "issues": len(results)}
        (extraction_dir / f"{sid}.json").write_text(
            json.dumps(merged, indent=1))
        print(f"  {sid}: {len(merged['positions'])} positions, "
              f"{len(merged['validation_errors'])} errors", flush=True)
    print("RETRIEVAL_EXTRACT_DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())