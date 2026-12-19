#!/usr/bin/env python3
"""Extract deterministic Filing -> SpectrumBand mention evidence (D88).

Scans processed docket chunks (`chunks/<docket>/chunks.jsonl`) using the shared
certified matcher (`lib/spectrum_match.py`) and writes one evidence edge type:

  (:Filing)-[:MENTIONS_SPECTRUM_TERM {mention_id, method, matched_text,
      evidence_span, chunk_id, page, confidence, review_status,
      extractor_version}]->(:SpectrumBand)

Metadata mentions (filing/document title/description from cached raw filings)
are a separate togglable channel (`method='metadata_mention'`), default off.

Usage:
    venv/bin/python tools/extract_band_mentions.py 26-54
    venv/bin/python tools/extract_band_mentions.py --all
    venv/bin/python tools/extract_band_mentions.py --all --include-metadata --no-load
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.spectrum_match import (
    EXTRACTOR_VERSION,
    METHOD_METADATA,
    REVIEW_STATUS,
    SpectrumMatcher,
    make_mention_id,
)
from load import load_band_mentions

CHUNK_ROOT = config.DATA_ROOT / "chunks"
DOCKET_RE = re.compile(r"^\d{2}-\d{2,4}$")


def processed_dockets(chunk_root: Path = CHUNK_ROOT) -> list[str]:
    if not chunk_root.exists():
        return []
    return sorted(
        d.name for d in chunk_root.iterdir()
        if d.is_dir() and DOCKET_RE.match(d.name) and (d / "chunks.jsonl").exists()
    )


def load_chunks(docket: str, chunk_root: Path = CHUNK_ROOT) -> list[dict[str, Any]]:
    path = chunk_root / docket / "chunks.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"missing chunks for {docket}: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8")]


def extract_chunk_rows(
    chunks: list[dict[str, Any]],
    matcher: SpectrumMatcher,
    docket: str | None = None,
) -> tuple[list[dict[str, Any]], set[str]]:
    """Pure-ish deterministic extraction over normalized chunk records."""
    rows: list[dict[str, Any]] = []
    submission_ids: set[str] = set()
    for chunk in chunks:
        text = chunk.get("text") or ""
        sid = str(chunk.get("doc_id") or chunk.get("submission_id") or "")
        if not sid:
            continue
        submission_ids.add(sid)
        if not text.strip():
            continue
        chunk_id = chunk.get("id", chunk.get("chunk_id"))
        page = chunk.get("page")
        row_docket = docket or chunk.get("docket")
        for match in matcher.match_text(text):
            row = {
                "mention_id": make_mention_id(
                    sid, match["term_id"], chunk_id,
                    match["start"], match["end"], match["method"],
                    docket=row_docket,
                ),
                "submission_id": sid,
                "docket": row_docket,
                "term_id": match["term_id"],
                "chunk_id": chunk_id,
                "page": page,
                "method": match["method"],
                "matched_text": match["matched_text"],
                "evidence_span": match["evidence_span"],
                "confidence": match["confidence"],
                "review_status": REVIEW_STATUS,
                "extractor_version": EXTRACTOR_VERSION,
            }
            rows.append(row)
    return rows, submission_ids


def _raw_metadata_for_docket(docket: str) -> dict[str, list[str]]:
    """Read cached raw filing metadata descriptions (title/description channel)."""
    root = config.RAW_ROOT / "ecfs-filings" / docket
    if not root.exists():
        return {}
    by_sid: dict[str, set[str]] = {}
    for path in sorted(root.glob("*.jsonl")):
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("express_comment") == 1:
                    continue
                sid = str(rec.get("id_submission") or "")
                if not sid:
                    continue
                texts = by_sid.setdefault(sid, set())
                desc = rec.get("description")
                if isinstance(desc, str) and desc.strip():
                    texts.add(desc.strip())
                for doc in rec.get("documents") or []:
                    if not isinstance(doc, dict):
                        continue
                    ddesc = doc.get("description")
                    if isinstance(ddesc, str) and ddesc.strip():
                        texts.add(ddesc.strip())
    return {sid: sorted(texts) for sid, texts in by_sid.items() if texts}


def extract_metadata_rows(
    metadata_by_sid: dict[str, list[str]],
    matcher: SpectrumMatcher,
    docket: str | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sid in sorted(metadata_by_sid):
        for text in metadata_by_sid[sid]:
            if not text.strip():
                continue
            for match in matcher.match_text(text):
                rows.append({
                    "mention_id": make_mention_id(
                        sid, match["term_id"], "metadata",
                        match["start"], match["end"], METHOD_METADATA,
                        docket=docket,
                    ),
                    "submission_id": sid,
                    "docket": docket,
                    "term_id": match["term_id"],
                    "chunk_id": None,
                    "page": None,
                    "method": METHOD_METADATA,
                    "matched_text": match["matched_text"],
                    "evidence_span": match["evidence_span"],
                    "confidence": 0.75,
                    "review_status": REVIEW_STATUS,
                    "extractor_version": EXTRACTOR_VERSION,
                })
    return rows


def extract_docket(
    docket: str,
    matcher: SpectrumMatcher,
    *,
    include_metadata: bool = False,
    chunk_root: Path = CHUNK_ROOT,
) -> tuple[list[dict[str, Any]], set[str], dict[str, Any]]:
    chunks = load_chunks(docket, chunk_root)
    rows, chunk_sids = extract_chunk_rows(chunks, matcher, docket=docket)
    scope_sids = set(chunk_sids)
    meta_sids: set[str] = set()
    if include_metadata:
        meta_map = _raw_metadata_for_docket(docket)
        meta_sids = set(meta_map)
        scope_sids |= meta_sids
        rows.extend(extract_metadata_rows(meta_map, matcher, docket=docket))
    seen: set[str] = set()
    deduped = []
    for row in rows:
        if row["mention_id"] in seen:
            continue
        seen.add(row["mention_id"])
        deduped.append(row)
    stats = {
        "docket": docket,
        "chunks": len(chunks),
        "filings_with_text": len(chunk_sids),
        "filings_with_metadata": len(meta_sids),
        "mentions": len(deduped),
        "terms": len({r["term_id"] for r in deduped}),
    }
    return deduped, scope_sids, stats


def write_rows(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dockets", nargs="*", help="Processed docket IDs (e.g. 26-54)")
    ap.add_argument("--all", action="store_true", help="All processed dockets under chunks/")
    ap.add_argument("--include-metadata", action="store_true",
                    help="Also extract metadata_mention channel (default off)")
    ap.add_argument("--load", dest="load", action="store_true", default=True,
                    help="Load edges into Neo4j (default)")
    ap.add_argument("--no-load", dest="load", action="store_false",
                    help="Write JSONL artifacts only, do not touch Neo4j")
    ap.add_argument("--out-dir", type=Path, default=None,
                    help="JSONL output directory (default enrichment/<docket>/)")
    args = ap.parse_args(argv)

    if not args.dockets and not args.all:
        ap.error("provide docket ids and/or --all")
    dockets = sorted(set(args.dockets) | (set(processed_dockets()) if args.all else set()))
    if not dockets:
        print("No processed dockets found under chunks/", file=sys.stderr)
        return 1

    matcher = SpectrumMatcher()
    total_mentions = 0
    for docket in dockets:
        rows, scope_sids, stats = extract_docket(
            docket, matcher, include_metadata=args.include_metadata)
        out_dir = args.out_dir or (config.ENRICH_ROOT / docket)
        out_path = out_dir / "band_mentions.jsonl"
        write_rows(rows, out_path)
        loaded = 0
        if args.load:
            loaded = load_band_mentions.load_mention_rows(
                rows,
                replace_docket=docket,
                preserve_method=None if args.include_metadata else METHOD_METADATA,
            )
        total_mentions += stats["mentions"]
        print(
            f"{docket}: chunks={stats['chunks']} filings_with_text={stats['filings_with_text']} "
            f"metadata_filings={stats['filings_with_metadata']} mentions={stats['mentions']} "
            f"terms={stats['terms']} loaded={loaded} -> {out_path}"
        )
    print(f"total mentions extracted: {total_mentions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
