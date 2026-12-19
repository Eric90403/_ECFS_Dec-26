#!/usr/bin/env python3
"""Idempotent loader for Filing -> SpectrumBand mention evidence (D88).

Loads one edge type only:
  (:Filing)-[:MENTIONS_SPECTRUM_TERM {mention_id, method, matched_text,
      evidence_span, chunk_id, page, confidence, review_status,
      extractor_version}]->(:SpectrumBand)
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.graph import run_write

EDGE_TYPE = "MENTIONS_SPECTRUM_TERM"


def load_mention_rows(
    rows: list[dict[str, Any]],
    *,
    replace_docket: str | None = None,
    preserve_method: str | None = None,
    batch_size: int = 400,
) -> int:
    """Upsert mention edges; optionally reconcile stale edges for a docket."""
    deduped: dict[str, dict[str, Any]] = {}
    for row in rows:
        deduped[str(row["mention_id"])] = row
    rows = list(deduped.values())

    if replace_docket is not None:
        run_write(
            "MATCH ()-[r:MENTIONS_SPECTRUM_TERM]->() "
            "WHERE r.docket = $docket "
            "AND ($preserve_method IS NULL OR r.method <> $preserve_method) "
            "DELETE r",
            docket=replace_docket,
            preserve_method=preserve_method,
        )

    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        run_write(
            "UNWIND $rows AS row "
            "MATCH (f:Filing {submission_id: row.submission_id}), "
            "      (b:SpectrumBand {band_id: row.term_id}) "
            "MERGE (f)-[r:MENTIONS_SPECTRUM_TERM {mention_id: row.mention_id}]->(b) "
            "SET r.docket = row.docket, "
            "    r.method = row.method, "
            "    r.matched_text = row.matched_text, "
            "    r.evidence_span = row.evidence_span, "
            "    r.chunk_id = row.chunk_id, "
            "    r.page = row.page, "
            "    r.confidence = row.confidence, "
            "    r.review_status = row.review_status, "
            "    r.extractor_version = row.extractor_version",
            rows=batch,
        )
    return len(rows)
