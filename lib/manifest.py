"""Shared deduplication helpers for V2 attachment manifest.jsonl files (D80).

fetch_filing_texts.py appends rows across retries and salvage passes, so the
same (sid, n) attachment key can appear multiple times (e.g. 'quarantined' then
'ok'). Consumers must read the latest row per (sid, n), preserving first-seen
order.
"""
from __future__ import annotations

import json
from pathlib import Path


def dedup_manifest_rows(rows: list[dict]) -> list[dict]:
    """Return latest manifest row per (sid, n), preserving first-seen key order."""
    latest: dict[tuple[str, str], dict] = {}
    order: list[tuple[str, str]] = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("sid"):
            continue
        key = (str(row.get("sid")), str(row.get("n") or "1"))
        if key not in latest:
            order.append(key)
        latest[key] = row
    return [latest[k] for k in order]


def load_latest_manifest_rows(path: Path) -> list[dict]:
    """Read a manifest.jsonl file and return the latest row per (sid, n)."""
    if not path.exists():
        return []
    raw_rows: list[dict] = []
    for line in path.open(encoding="utf-8", errors="replace"):
        if not line.strip():
            continue
        try:
            raw_rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return dedup_manifest_rows(raw_rows)


def load_ok_manifest_rows(path: Path) -> list[dict]:
    """Return latest manifest rows whose final status is 'ok'."""
    return [r for r in load_latest_manifest_rows(path) if r.get("status") == "ok"]
