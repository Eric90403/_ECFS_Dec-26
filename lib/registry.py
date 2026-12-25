"""Registry helpers for dockets.yaml (`D85`)."""
from __future__ import annotations

from pathlib import Path

import yaml

from lib import config

DEFAULT_REGISTRY_PATH = config.CODE_ROOT / "dockets.yaml"


def load_registry(registry_path: Path | None = None) -> dict:
    rp = Path(registry_path) if registry_path is not None else DEFAULT_REGISTRY_PATH
    if not rp.exists():
        return {"dockets": {}}
    data = yaml.safe_load(rp.read_text()) or {}
    return data if isinstance(data, dict) else {"dockets": {}}


def v2_enriched_dockets(registry_path: Path | None = None) -> set[str]:
    data = load_registry(registry_path)
    return {
        str(docket)
        for docket, meta in (data.get("dockets") or {}).items()
        if isinstance(meta, dict) and meta.get("v2_enriched") is True
    }


def v2_parity_mismatches(
    issue_dockets: set[str],
    registry_path: Path | None = None,
    *,
    pending_v2_enriched: set[str] | list[str] | None = None,
) -> list[str]:
    marked = v2_enriched_dockets(registry_path)
    pending = {str(d) for d in (pending_v2_enriched or ())}
    mismatches = [
        f"{d}: v2_enriched=true but no Issue nodes"
        for d in sorted(marked - issue_dockets)
    ]
    mismatches.extend(
        f"{d}: has Issue nodes but v2_enriched!=true"
        for d in sorted(issue_dockets - marked - pending)
    )
    return mismatches
