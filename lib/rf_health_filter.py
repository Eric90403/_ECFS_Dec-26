"""Reusable pre-conversion exclusions for serial RF-health document dumpers.

The versioned YAML collection lives at ``rf_health_nuts.yaml`` in the repo and
is keyed by normalized filer names plus observed raw spelling variants. This
module intentionally stays separate from entity aliases: exclusion is a
retention policy, not an identity merge.
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from lib import config
from lib.normalize import normalize_name


def _variant_key(name: str | None) -> str:
    return " ".join((name or "").strip().casefold().split())


def _norm_key(name: str | None) -> str:
    return normalize_name(name or "")


@dataclass
class ExclusionCluster:
    id: str
    canonical_name: str
    raw_variants: list[str] = field(default_factory=list)
    normalized_keys: list[str] = field(default_factory=list)
    contains_norms: list[str] = field(default_factory=list)
    status: str = "confirmed"
    evidence: str = ""

    def matches_name(self, name: str | None) -> bool:
        if not (name or "").strip():
            return False
        raw = _variant_key(name)
        if raw in {_variant_key(v) for v in self.raw_variants}:
            return True
        norm = _norm_key(name)
        if not norm:
            return False
        if norm in {_norm_key(k) for k in self.normalized_keys}:
            return True
        if norm in {_norm_key(v) for v in self.raw_variants}:
            return True
        tokens = norm.split()
        for phrase in self.contains_norms:
            ptokens = _norm_key(phrase).split()
            if not ptokens or len(ptokens) > len(tokens):
                continue
            for i in range(len(tokens) - len(ptokens) + 1):
                if tokens[i:i + len(ptokens)] == ptokens:
                    return True
        return False


@dataclass
class ExclusionCollection:
    path: Path
    version: int = 1
    clusters: list[ExclusionCluster] = field(default_factory=list)

    @property
    def active_clusters(self) -> list[ExclusionCluster]:
        return [c for c in self.clusters if c.status == "confirmed"]

    def match_name(self, name: str | None) -> ExclusionCluster | None:
        for cluster in self.active_clusters:
            if cluster.matches_name(name):
                return cluster
        return None

    def match_names(self, names: list[str]) -> ExclusionCluster | None:
        for name in names:
            cluster = self.match_name(name)
            if cluster is not None:
                return cluster
        return None


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "clusters": []}
    data = yaml.safe_load(path.read_text()) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    return data


def load_filter(path: Path | str | None = None) -> ExclusionCollection:
    path = Path(path) if path else config.RF_HEALTH_EXCLUSIONS_PATH
    data = _load_yaml(path)
    clusters = []
    for raw in data.get("clusters") or []:
        if not isinstance(raw, dict) or not raw.get("canonical_name"):
            continue
        raw_variants = [str(v) for v in (raw.get("raw_variants") or []) if str(v).strip()]
        normalized_keys = [str(k) for k in (raw.get("normalized_keys") or []) if str(k).strip()]
        contains_norms = [str(k) for k in (raw.get("contains_norms") or []) if str(k).strip()]
        if raw.get("canonical_name"):
            canonical = str(raw["canonical_name"])
            if canonical not in raw_variants:
                raw_variants.append(canonical)
            norm = _norm_key(canonical)
            if norm and norm not in normalized_keys:
                normalized_keys.append(norm)
        clusters.append(ExclusionCluster(
            id=str(raw.get("id") or "cluster-" + (normalized_keys[0] if normalized_keys else "unknown").lower().replace(" ", "-")),
            canonical_name=str(raw["canonical_name"]),
            raw_variants=raw_variants,
            normalized_keys=normalized_keys,
            contains_norms=contains_norms,
            status=str(raw.get("status") or "confirmed"),
            evidence=str(raw.get("evidence") or ""),
        ))
    return ExclusionCollection(path=path,
                               version=int(data.get("version") or 1),
                               clusters=clusters)


def record_filer_names(record: dict) -> list[str]:
    names = []
    for filer in record.get("filers") or []:
        if isinstance(filer, dict):
            name = (filer.get("name") or "").strip()
            if name:
                names.append(name)
    return names


def match_record(record: dict, collection: ExclusionCollection) -> ExclusionCluster | None:
    return collection.match_names(record_filer_names(record))


def write_excluded_audit(path: Path, rows: list[dict]) -> int:
    """Atomically merge exclusion audit rows, keeping one latest row per sid."""
    existing: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = str(row.get("sid") or "")
            if sid:
                existing[sid] = row
    for row in rows:
        sid = str(row.get("sid") or "")
        if sid:
            existing[sid] = row
    ordered = [existing[k] for k in sorted(existing)]
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text("".join(json.dumps(row) + "\n" for row in ordered))
    tmp.replace(path)
    return len(ordered)


def iter_raw_standard_records(docket: str, raw_root: Path | str | None = None):
    """Yield unique standard party filing records from raw docket JSONL.

    Files are walked newest-first and sids are de-duplicated so daily full
    snapshots do not double-count a filing.
    """
    from lib.normalize import is_commission_document

    root = Path(raw_root) if raw_root else config.RAW_ROOT
    docket_dir = root / "ecfs-filings" / docket
    seen: set[str] = set()
    for path in sorted(docket_dir.glob("*.jsonl"), reverse=True):
        for line in path.open(encoding="utf-8", errors="replace"):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = str(record.get("id_submission") or "")
            if not sid or sid in seen:
                continue
            seen.add(sid)
            if record.get("express_comment") == 1:
                continue
            if is_commission_document(record):
                continue
            yield sid, record


def excluded_sids_for_docket(
    docket: str,
    collection: ExclusionCollection | None = None,
    *,
    raw_root: Path | str | None = None,
) -> list[str]:
    collection = collection or load_filter()
    out = []
    for sid, record in iter_raw_standard_records(docket, raw_root=raw_root):
        names = record_filer_names(record)
        if collection.match_names(names):
            out.append(sid)
    return out
