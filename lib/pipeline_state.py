"""Per-docket resumable pipeline state, human-gate store & deferred ER tracker (D80)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lib import config

STAGES = (
    "preflight",
    "v1_ingest",
    "entity_hygiene",
    "fetch_and_salvage",
    "chunk_and_index",
    "issue_spine",
    "pilot_extract",
    "full_extract",
    "load_and_verify",
)
GATES = ("entity_merges", "issue_spine", "pilot_eval")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PipelineState:
    def __init__(self, docket: str, path: Path, data: dict[str, Any]):
        self.docket = docket
        self.path = path
        self.data = data

    @classmethod
    def default_path(cls, docket: str) -> Path:
        return config.ENRICH_ROOT / docket / "pipeline_state.json"

    @classmethod
    def load(cls, docket: str, path: Path | None = None) -> "PipelineState":
        p = path or cls.default_path(docket)
        if p.exists():
            data = json.loads(p.read_text())
        else:
            data = {
                "docket": docket,
                "created_at": _now(),
                "updated_at": _now(),
                "stages": {s: {"status": "pending"} for s in STAGES},
                "gates": {g: {"approved": False} for g in GATES},
                "pending_entity_candidates": {
                    "filer_rows": 0,
                    "lawfirm_rows": 0,
                    "total": 0,
                    "files": [],
                },
            }
        return cls(docket, p, data)

    def save(self) -> None:
        self.data["updated_at"] = _now()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        tmp.replace(self.path)

    def stage_status(self, stage: str) -> str:
        return (
            self.data.setdefault("stages", {})
            .setdefault(stage, {"status": "pending"})
            .get("status", "pending")
        )

    def mark_running(self, stage: str) -> None:
        self.data.setdefault("stages", {})[stage] = {
            "status": "running",
            "started_at": _now(),
        }
        self.save()

    def mark_completed(self, stage: str, *, metrics: dict[str, Any] | None = None) -> None:
        entry = self.data.setdefault("stages", {}).setdefault(stage, {})
        entry.update(status="completed", completed_at=_now())
        entry.pop("error", None)
        entry.pop("gate", None)
        if metrics is not None:
            entry["metrics"] = metrics
        self.save()

    def mark_failed(self, stage: str, error: str) -> None:
        entry = self.data.setdefault("stages", {}).setdefault(stage, {})
        entry.update(status="failed", failed_at=_now(), error=error[:500])
        self.save()

    def mark_waiting_gate(
        self,
        stage: str,
        *,
        gate: str,
        review_files: list[str],
        summary: str,
    ) -> None:
        self.data.setdefault("stages", {})[stage] = {
            "status": "waiting_gate",
            "gate": gate,
            "review_files": review_files,
            "summary": summary,
            "paused_at": _now(),
        }
        self.save()

    def is_gate_approved(self, gate: str) -> bool:
        return bool((self.data.get("gates") or {}).get(gate, {}).get("approved"))

    def approve_gate(self, gate: str, *, approved_by: str = "owner", note: str = "") -> None:
        if gate not in GATES:
            raise ValueError(f"unknown gate {gate!r}; expected one of {GATES}")
        self.data.setdefault("gates", {})[gate] = {
            "approved": True,
            "approved_by": approved_by,
            "note": note,
            "approved_at": _now(),
        }
        self.save()

    @property
    def pending_entity_candidates(self) -> dict[str, Any]:
        return self.data.get("pending_entity_candidates") or {
            "filer_rows": 0,
            "lawfirm_rows": 0,
            "total": 0,
            "files": [],
        }

    def set_pending_entity_candidates(
        self,
        *,
        filer_rows: int,
        lawfirm_rows: int,
        files: list[str],
    ) -> None:
        self.data["pending_entity_candidates"] = {
            "filer_rows": int(filer_rows),
            "lawfirm_rows": int(lawfirm_rows),
            "total": int(filer_rows) + int(lawfirm_rows),
            "files": list(files),
            "updated_at": _now(),
        }
        self.save()
