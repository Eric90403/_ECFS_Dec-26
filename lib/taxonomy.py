"""Taxonomy loader, structural validator, and W6 FR->FCC crosswalk (read-only).

Validates all YAML files in `taxonomy/` against North Star Axis 1 governance rules:
  - Required fields on every term: id, preferred_label, synonyms, scope_note,
    does_not_include, status.
  - Allowed statuses: draft | needs_revision | certified.
  - Shallow hierarchy: max depth <= 3 (Level 1 -> Level 2 -> Level 3).
  - Valid parent references (no dangling parents, no cycles).
  - Valid numeric MHz bounds on spectrum bands (min_mhz >= 0, max_mhz > min_mhz).

CLI:
  venv/bin/python -m lib.taxonomy validate
  venv/bin/python -m lib.taxonomy status
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import yaml

TAXONOMY_DIR = Path(__file__).resolve().parent.parent / "taxonomy"
VALID_STATUSES = {"draft", "needs_revision", "certified"}
REQUIRED_TERM_FIELDS = (
    "id",
    "preferred_label",
    "synonyms",
    "scope_note",
    "does_not_include",
    "status",
)
MAX_DEPTH = 3
TERM_KINDS = {"macro_range", "band", "sub_band", "block"}


def load_yaml_file(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected top-level YAML mapping")
    return data


def load_all_facets(taxonomy_dir: Path = TAXONOMY_DIR) -> dict[str, dict[str, Any]]:
    """Load all term-based taxonomy facets (`*.yaml` containing a `terms` list)."""
    facets: dict[str, dict[str, Any]] = {}
    for path in sorted(taxonomy_dir.glob("*.yaml")):
        data = load_yaml_file(path)
        if "terms" not in data:
            continue  # non-term artifacts (lineage edges, issue-topic map) validated separately
        facet = data.get("facet") or path.stem
        facets[facet] = data
    return facets


def _term_depth(term_id: str, parents: dict[str, str | None]) -> int:
    depth = 1
    seen = {term_id}
    cur = parents.get(term_id)
    while cur is not None:
        if cur in seen:
            raise ValueError(f"cycle detected involving {term_id}")
        seen.add(cur)
        depth += 1
        cur = parents.get(cur)
    return depth


def term_levels(terms: list[dict[str, Any]]) -> dict[str, int]:
    """Return {term_id: hierarchy depth} for a facet's terms."""
    parents = {
        str(t["id"]): t.get("parent")
        for t in terms
        if isinstance(t, dict) and t.get("id")
    }
    return {tid: _term_depth(tid, parents) for tid in parents}


def band_ranges(term: dict[str, Any]) -> list[tuple[float, float | None]]:
    """Return effective MHz intervals for a spectrum_bands term (sub_ranges if set, else [min_mhz, max_mhz])."""
    subs = term.get("sub_ranges")
    if subs:
        return [(float(r[0]), float(r[1])) for r in subs]
    lo = float(term["min_mhz"])
    hi = float(term["max_mhz"]) if term.get("max_mhz") is not None else None
    return [(lo, hi)]


def _intervals_overlap(a_lo: float, a_hi: float | None, b_lo: float, b_hi: float | None) -> bool:
    """True if two half-open intervals [a_lo, a_hi) and [b_lo, b_hi) overlap strictly."""
    if a_hi is not None and a_hi <= b_lo:
        return False
    if b_hi is not None and b_hi <= a_lo:
        return False
    return True


def band_overlaps_slice(term: dict[str, Any], slice_lo: float, slice_hi: float | None) -> bool:
    """True if a spectrum_bands term overlaps a § 2.106 allocation slice [slice_lo, slice_hi)."""
    return any(_intervals_overlap(lo, hi, slice_lo, slice_hi) for lo, hi in band_ranges(term))


def validate_taxonomy(taxonomy_dir: Path = TAXONOMY_DIR) -> list[str]:
    """Return list of validation errors (empty list == PASS)."""
    errors: list[str] = []
    facets = load_all_facets(taxonomy_dir)
    if not facets:
        return [f"No *.yaml files found in {taxonomy_dir}"]

    for facet, data in facets.items():
        cert = data.get("certification_status")
        if cert not in VALID_STATUSES:
            errors.append(f"[{facet}] invalid certification_status: {cert!r}")

        terms = data.get("terms")
        if not isinstance(terms, list) or not terms:
            errors.append(f"[{facet}] missing or empty 'terms' list")
            continue

        ids: set[str] = set()
        parents: dict[str, str | None] = {}
        valid_band_terms: list[dict[str, Any]] = []
        terms_by_id: dict[str, dict[str, Any]] = {}
        for idx, t in enumerate(terms):
            if not isinstance(t, dict):
                errors.append(f"[{facet}] term #{idx} is not a mapping")
                continue
            tid = t.get("id")
            if not tid or not isinstance(tid, str):
                errors.append(f"[{facet}] term #{idx} missing string 'id'")
                continue
            if tid in ids:
                errors.append(f"[{facet}] duplicate term id: {tid}")
            ids.add(tid)
            parents[tid] = t.get("parent")
            terms_by_id[tid] = t

            for req in REQUIRED_TERM_FIELDS:
                if req not in t:
                    errors.append(f"[{facet}:{tid}] missing required field '{req}'")
                elif req in ("preferred_label", "scope_note", "does_not_include"):
                    if not isinstance(t[req], str) or not t[req].strip():
                        errors.append(f"[{facet}:{tid}] '{req}' must be a non-empty string")
                elif req == "synonyms":
                    if not isinstance(t[req], list) or not t[req]:
                        errors.append(f"[{facet}:{tid}] 'synonyms' must be a non-empty list")
                elif req == "status":
                    if t[req] not in VALID_STATUSES:
                        errors.append(f"[{facet}:{tid}] invalid status {t[req]!r}")

            if facet == "spectrum_bands":
                lo = t.get("min_mhz")
                hi = t.get("max_mhz")
                bad_mhz = False
                if not isinstance(lo, (int, float)) or lo < 0:
                    errors.append(f"[{facet}:{tid}] invalid min_mhz: {lo!r}")
                    bad_mhz = True
                if hi is not None and (not isinstance(hi, (int, float)) or (not bad_mhz and hi <= lo)):
                    errors.append(f"[{facet}:{tid}] invalid max_mhz {hi!r} (must be > min_mhz {lo!r})")
                    bad_mhz = True
                subs = t.get("sub_ranges")
                if subs is not None:
                    if not isinstance(subs, list) or not subs:
                        errors.append(f"[{facet}:{tid}] sub_ranges must be a non-empty list of [lo, hi] pairs")
                        bad_mhz = True
                    else:
                        for sr in subs:
                            if (
                                not isinstance(sr, list)
                                or len(sr) != 2
                                or not all(isinstance(x, (int, float)) for x in sr)
                                or sr[0] < 0
                                or sr[1] <= sr[0]
                            ):
                                errors.append(f"[{facet}:{tid}] invalid sub_range entry: {sr!r}")
                                bad_mhz = True
                            elif not bad_mhz:
                                if sr[0] < lo or (hi is not None and sr[1] > hi):
                                    errors.append(
                                        f"[{facet}:{tid}] sub_range {sr!r} outside [{lo}, {hi}]"
                                    )
                                    bad_mhz = True
                if not bad_mhz and t.get("parent") is not None:
                    valid_band_terms.append(t)
                if "term_kind" in t and t.get("term_kind") not in TERM_KINDS:
                    errors.append(
                        f"[{facet}:{tid}] invalid term_kind {t.get('term_kind')!r}; "
                        f"expected one of {sorted(TERM_KINDS)}"
                    )
                if t.get("term_kind") == "block" and not (
                    isinstance(t.get("block_label"), str) and t.get("block_label").strip()
                ):
                    errors.append(f"[{facet}:{tid}] term_kind 'block' requires non-empty block_label")
                for list_field in ("allocations_2_106_slices", "us_table_footnotes"):
                    if list_field in t:
                        val = t.get(list_field)
                        if (
                            not isinstance(val, list)
                            or not val
                            or not all(isinstance(x, str) and x.strip() for x in val)
                        ):
                            errors.append(
                                f"[{facet}:{tid}] '{list_field}' must be a non-empty list of strings"
                            )

        # Validate parent links and depth <= MAX_DEPTH
        depths: dict[str, int] = {}
        for tid, pid in parents.items():
            if pid is not None and pid not in ids:
                errors.append(f"[{facet}:{tid}] dangling parent reference: {pid!r}")
                continue
            try:
                depth = _term_depth(tid, parents)
                depths[tid] = depth
                if depth > MAX_DEPTH:
                    errors.append(f"[{facet}:{tid}] hierarchy depth {depth} exceeds max {MAX_DEPTH}")
            except ValueError as exc:
                errors.append(f"[{facet}:{tid}] {exc}")

        # Validate zero pairwise overlap among Level-2 spectrum bands
        valid_bands_l2 = [t for t in valid_band_terms if depths.get(t["id"]) == 2]
        if facet == "spectrum_bands" and valid_bands_l2:
            for i in range(len(valid_bands_l2)):
                a = valid_bands_l2[i]
                for j in range(i + 1, len(valid_bands_l2)):
                    b = valid_bands_l2[j]
                    for alo, ahi in band_ranges(a):
                        for blo, bhi in band_ranges(b):
                            if _intervals_overlap(alo, ahi, blo, bhi):
                                errors.append(
                                    f"[spectrum_bands] Level-2 overlap between "
                                    f"{a['id']} [{alo}-{ahi}] and {b['id']} [{blo}-{bhi}]"
                                )

        if facet == "spectrum_bands":
            # Child sub-bands/blocks must be contained in their parent band ranges.
            for t in valid_band_terms:
                depth = depths.get(t["id"], 0)
                if depth < 2:
                    continue
                p = terms_by_id.get(str(t.get("parent")))
                if not p or any(field not in p for field in ("min_mhz", "max_mhz")):
                    continue
                try:
                    parent_ranges = band_ranges(p)
                except (TypeError, ValueError):
                    continue
                for clo, chi in band_ranges(t):
                    if not any(
                        plo <= clo and (phi is None or (chi is not None and chi <= phi))
                        for plo, phi in parent_ranges
                    ):
                        errors.append(
                            f"[spectrum_bands] {t['id']} range [{clo}-{chi}] not contained "
                            f"in parent {p['id']} ranges {parent_ranges}"
                        )
            # Sibling sub-bands/blocks must not overlap one another.
            children_by_parent: dict[str, list[dict[str, Any]]] = {}
            for t in valid_band_terms:
                if depths.get(t["id"], 0) >= 2:
                    children_by_parent.setdefault(str(t.get("parent")), []).append(t)
            for parent_id, children in children_by_parent.items():
                for i in range(len(children)):
                    a = children[i]
                    for j in range(i + 1, len(children)):
                        b = children[j]
                        for alo, ahi in band_ranges(a):
                            for blo, bhi in band_ranges(b):
                                if _intervals_overlap(alo, ahi, blo, bhi):
                                    errors.append(
                                        f"[spectrum_bands] sibling overlap under {parent_id} between "
                                        f"{a['id']} [{alo}-{ahi}] and {b['id']} [{blo}-{bhi}]"
                                    )

        # Validate crosswalk rules if present
        if "crosswalk_rules" in data:
            for r in data["crosswalk_rules"]:
                if r.get("target") not in ids:
                    errors.append(f"[{facet}] crosswalk rule {r.get('rule_id')} targets unknown id {r.get('target')!r}")

    return errors


class FRDocTypeCrosswalk:
    """Deterministic W6 crosswalk from FR (doc_type, action, title) -> FCC doc_type."""

    def __init__(self, taxonomy_dir: Path = TAXONOMY_DIR):
        data = load_yaml_file(taxonomy_dir / "fr_doc_types.yaml")
        self.terms_by_id = {t["id"]: t for t in data["terms"]}
        self.rules = []
        for r in data["crosswalk_rules"]:
            self.rules.append({
                "rule_id": r["rule_id"],
                "target": r["target"],
                "doc_types": set(r.get("doc_type") or []),
                "action_re": re.compile(r["action_regex"], re.I) if r.get("action_regex") else None,
                "title_re": re.compile(r["title_regex"], re.I) if r.get("title_regex") else None,
            })

    def classify(
        self,
        doc_type: str | None,
        action: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        dt = (doc_type or "").strip()
        act = (action or "").strip()
        ttl = (title or "").strip()
        for r in self.rules:
            if r["doc_types"] and dt not in r["doc_types"]:
                continue
            if r["action_re"] and not r["action_re"].search(act):
                continue
            if r["title_re"] and not r["title_re"].search(ttl):
                continue
            term = self.terms_by_id[r["target"]]
            return {
                "term_id": term["id"],
                "fcc_doc_type": term["fcc_code"],
                "preferred_label": term["preferred_label"],
                "rule_id": r["rule_id"],
            }
        return {
            "term_id": "unmapped",
            "fcc_doc_type": "Other",
            "preferred_label": "Unmapped Document Type",
            "rule_id": None,
        }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cmd", choices=["validate", "status"], default="validate", nargs="?")
    args = ap.parse_args()

    errors = validate_taxonomy()
    if args.cmd == "validate":
        if errors:
            print("TAXONOMY VALIDATION FAILED:")
            for e in errors:
                print(f"  - {e}")
            sys.exit(1)
        facets = load_all_facets()
        total = sum(len(d["terms"]) for d in facets.values())
        print(f"TAXONOMY VALIDATION PASSED ({len(facets)} facets, {total} terms, max depth <= {MAX_DEPTH})")
        return

    facets = load_all_facets()
    for facet, data in facets.items():
        terms = data["terms"]
        counts = {s: sum(1 for t in terms if t["status"] == s) for s in ("certified", "needs_revision", "draft")}
        print(f"{facet:24s} | file={data['certification_status']:14s} | total={len(terms):2d} | {counts}")
    if errors:
        print(f"\nWARNING: {len(errors)} validation error(s) present (run 'validate' for details)")


if __name__ == "__main__":
    main()
