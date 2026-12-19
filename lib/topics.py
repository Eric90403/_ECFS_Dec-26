"""Curated Issue -> Policy Topic crosswalk validation and coverage (D86)."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from lib.taxonomy import TAXONOMY_DIR, VALID_STATUSES

POLICY_TOPICS_FILE = "policy_topics.yaml"
ISSUE_TOPIC_MAP_FILE = "issue_topic_map.yaml"
TOPIC_MATCH_VALUES = ("exact", "narrower", "broader", "related")
REQUIRED_MAPPING_FIELDS = (
    "issue_id",
    "topic_id",
    "match",
    "primary",
    "confidence",
    "rationale",
    "status",
    "reviewed_by",
    "reviewed_at",
)


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected top-level YAML mapping")
    return data


def load_policy_topics(taxonomy_dir: Path = TAXONOMY_DIR) -> dict[str, Any]:
    return _load_yaml(Path(taxonomy_dir) / POLICY_TOPICS_FILE)


def load_issue_topic_map(taxonomy_dir: Path = TAXONOMY_DIR) -> dict[str, Any]:
    return _load_yaml(Path(taxonomy_dir) / ISSUE_TOPIC_MAP_FILE)


def _valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def validate_issue_topic_map(
    taxonomy_dir: Path = TAXONOMY_DIR,
    *,
    issue_ids: set[str] | None = None,
    require_certified: bool = False,
) -> list[str]:
    """Return validation errors for issue_topic_map.yaml (empty list == PASS)."""
    errors: list[str] = []
    top = load_policy_topics(taxonomy_dir)
    topic_ids = {
        str(t.get("id"))
        for t in (top.get("terms") or [])
        if isinstance(t, dict) and t.get("id")
    }

    try:
        data = load_issue_topic_map(taxonomy_dir)
    except FileNotFoundError:
        return [f"missing {ISSUE_TOPIC_MAP_FILE}"]

    cert = data.get("certification_status")
    if cert not in VALID_STATUSES:
        errors.append(f"[issue_topic_map] invalid certification_status: {cert!r}")
    elif require_certified and cert != "certified":
        errors.append(f"[issue_topic_map] certification_status is {cert!r}, not 'certified'")
    if not str(data.get("taxonomy_version") or "").strip():
        errors.append("[issue_topic_map] missing non-empty taxonomy_version")

    mappings = data.get("mappings")
    if not isinstance(mappings, list) or not mappings:
        return errors + ["[issue_topic_map] missing or empty 'mappings' list"]

    seen_pairs: set[tuple[str, str]] = set()
    primary_counts: dict[str, int] = {}
    for idx, m in enumerate(mappings):
        if not isinstance(m, dict):
            errors.append(f"[issue_topic_map] mapping #{idx} is not a mapping")
            continue
        for req in REQUIRED_MAPPING_FIELDS:
            if req not in m:
                errors.append(f"[issue_topic_map] mapping #{idx} ({m.get('issue_id')}) missing required field '{req}'")
        issue_id = m.get("issue_id")
        topic_id = m.get("topic_id")
        if not isinstance(issue_id, str) or not issue_id.strip():
            errors.append(f"[issue_topic_map] mapping #{idx} invalid issue_id: {issue_id!r}")
            issue_id = None
        if not isinstance(topic_id, str) or topic_id not in topic_ids:
            errors.append(f"[issue_topic_map] mapping #{idx} unknown topic_id: {topic_id!r}")
            topic_id = None
        if issue_id and topic_id:
            pair = (issue_id, topic_id)
            if pair in seen_pairs:
                errors.append(f"[issue_topic_map] duplicate (issue_id, topic_id): {issue_id} -> {topic_id}")
            seen_pairs.add(pair)
            if issue_ids is not None and issue_id not in issue_ids:
                errors.append(f"[issue_topic_map] unknown issue_id: {issue_id}")

        match = m.get("match")
        if match not in TOPIC_MATCH_VALUES:
            errors.append(
                f"[issue_topic_map] {issue_id} -> {topic_id}: invalid match {match!r}; "
                f"expected one of {TOPIC_MATCH_VALUES}"
            )
        primary = m.get("primary")
        if not isinstance(primary, bool):
            errors.append(f"[issue_topic_map] {issue_id} -> {topic_id}: primary must be boolean")
        elif primary and issue_id:
            primary_counts[issue_id] = primary_counts.get(issue_id, 0) + 1

        conf = m.get("confidence")
        if not isinstance(conf, (int, float)) or isinstance(conf, bool) or not (0.0 <= float(conf) <= 1.0):
            errors.append(f"[issue_topic_map] {issue_id} -> {topic_id}: invalid confidence {conf!r}")
        for req in ("rationale", "reviewed_by"):
            if not isinstance(m.get(req), str) or not m.get(req).strip():
                errors.append(f"[issue_topic_map] {issue_id} -> {topic_id}: '{req}' must be a non-empty string")
        if not _valid_iso_date(m.get("reviewed_at")):
            errors.append(f"[issue_topic_map] {issue_id} -> {topic_id}: reviewed_at must be YYYY-MM-DD")
        status = m.get("status")
        if status not in VALID_STATUSES:
            errors.append(f"[issue_topic_map] {issue_id} -> {topic_id}: invalid status {status!r}")
        elif require_certified and status != "certified":
            errors.append(f"[issue_topic_map] {issue_id} -> {topic_id}: status is {status!r}, not 'certified'")

    for issue_id, n in sorted(primary_counts.items()):
        if n > 1:
            errors.append(f"[issue_topic_map] issue {issue_id} has {n} primary mappings (max 1)")

    return errors


def topic_coverage(
    issue_ids: set[str],
    taxonomy_dir: Path = TAXONOMY_DIR,
) -> dict[str, Any]:
    """Report mapped vs unmapped Issue IDs for the current curated map."""
    mappings = load_issue_topic_map(taxonomy_dir).get("mappings") or []
    mapped = {str(m["issue_id"]) for m in mappings if isinstance(m, dict) and m.get("issue_id")}
    known = {str(i) for i in issue_ids}
    mapped_known = known & mapped
    unmapped = known - mapped
    return {
        "issues_total": len(known),
        "issues_mapped": len(mapped_known),
        "issues_unmapped": len(unmapped),
        "coverage_ratio": (len(mapped_known) / len(known)) if known else None,
        "mapped_issue_ids": sorted(mapped_known),
        "unmapped_issue_ids": sorted(unmapped),
    }
