"""Tests for per-docket resumable pipeline state and gate approvals (D80)."""
from __future__ import annotations

import pytest

from lib.pipeline_state import STAGES, PipelineState


def test_state_transitions_gate_approvals_and_pending_er_tracking(tmp_path):
    p = tmp_path / "pipeline_state.json"
    st = PipelineState.load("26-263", path=p)
    assert st.stage_status("preflight") == "pending"

    st.mark_running("preflight")
    st.mark_completed("preflight", metrics={"neo4j": "ok"})
    assert st.stage_status("preflight") == "completed"

    st.set_pending_entity_candidates(
        filer_rows=3,
        lawfirm_rows=1,
        files=["/tmp/filers.csv", "/tmp/lawfirms.csv"],
    )
    assert st.pending_entity_candidates["total"] == 4

    st.mark_waiting_gate(
        "issue_spine",
        gate="issue_spine",
        review_files=["/tmp/issues.json"],
        summary="12 issues extracted",
    )
    assert st.is_gate_approved("issue_spine") is False
    assert st.stage_status("issue_spine") == "waiting_gate"

    st.approve_gate("issue_spine", approved_by="owner", note="looks good")
    assert st.is_gate_approved("issue_spine") is True

    with pytest.raises(ValueError, match="unknown gate"):
        st.approve_gate("nonexistent_gate")

    reloaded = PipelineState.load("26-263", path=p)
    assert reloaded.stage_status("preflight") == "completed"
    assert reloaded.is_gate_approved("issue_spine") is True
    assert reloaded.pending_entity_candidates["filer_rows"] == 3
    assert STAGES[0] == "preflight" and STAGES[-1] == "load_and_verify"
