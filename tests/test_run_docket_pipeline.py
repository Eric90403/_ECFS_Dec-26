"""Tests for end-to-end docket pipeline orchestration and incremental mode (D80)."""
from __future__ import annotations

import json
import pytest

from lib.pipeline_state import PipelineState
from tools import run_docket_pipeline as rdp


def test_pipeline_pauses_at_unapproved_gates_and_resumes_cleanly(tmp_path, monkeypatch):
    calls = []
    state_path = tmp_path / "pipeline_state.json"

    def fake_stage(name):
        def _fn(ctx):
            calls.append(name)
            if name == "issue_spine" and not ctx.state.is_gate_approved("issue_spine"):
                ctx.state.mark_waiting_gate(
                    "issue_spine",
                    gate="issue_spine",
                    review_files=[str(tmp_path / "issues.json")],
                    summary="10 issues extracted",
                )
                return rdp.StageResult(paused_gate="issue_spine")
            if name == "pilot_extract" and not ctx.skip_pilot and not ctx.state.is_gate_approved("pilot_eval"):
                ctx.state.mark_waiting_gate(
                    "pilot_extract",
                    gate="pilot_eval",
                    review_files=[str(tmp_path / "eval_samples.json")],
                    summary="10 pilot filings extracted",
                )
                return rdp.StageResult(paused_gate="pilot_eval")
            return rdp.StageResult(metrics={"ok": True})

        return _fn

    monkeypatch.setattr(rdp, "STAGE_HANDLERS", {s: fake_stage(s) for s in rdp.STAGES})

    # Pass 1 -> pauses at issue_spine
    rc1 = rdp.main(["26-263", "--state-path", str(state_path)])
    assert rc1 == rdp.EXIT_WAITING_GATE
    assert calls == [
        "preflight", "v1_ingest", "entity_hygiene",
        "fetch_and_salvage", "chunk_and_index", "issue_spine",
    ]

    # Pass 2 -> approve issue_spine, pauses at pilot_eval
    calls.clear()
    rc2 = rdp.main(["26-263", "--state-path", str(state_path), "--approve", "issue_spine"])
    assert rc2 == rdp.EXIT_WAITING_GATE
    assert calls == ["issue_spine", "pilot_extract"]

    # Pass 3 -> approve pilot_eval, finishes remaining stages
    calls.clear()
    rc3 = rdp.main(["26-263", "--state-path", str(state_path), "--approve", "pilot_eval"])
    assert rc3 == 0
    assert calls == ["pilot_extract", "full_extract", "load_and_verify"]


def test_incremental_mode_reruns_delta_stages_and_skips_onboarding_gates(tmp_path, monkeypatch):
    state_path = tmp_path / "pipeline_state.json"
    st = PipelineState.load("26-263", path=state_path)
    for s in rdp.STAGES:
        st.mark_completed(s, metrics={"ok": True})

    # Fails loudly if issue_spine was never approved
    rc_unapproved = rdp.main(["26-263", "--state-path", str(state_path), "--incremental"])
    assert rc_unapproved == 1

    st.approve_gate("issue_spine")
    calls = []
    monkeypatch.setattr(
        rdp,
        "STAGE_HANDLERS",
        {s: (lambda name=s: lambda ctx: calls.append(name) or rdp.StageResult(metrics={"ok": True}))() for s in rdp.STAGES},
    )
    rc = rdp.main(["26-263", "--state-path", str(state_path), "--incremental"])
    assert rc == 0
    assert calls == [
        "preflight",
        "v1_ingest",
        "entity_hygiene",
        "fetch_and_salvage",
        "chunk_and_index",
        "full_extract",
        "load_and_verify",
    ]


def test_extraction_quality_guard_tracks_filing_and_position_rates(tmp_path):
    ext_dir = tmp_path / "extractions"
    ext_dir.mkdir()
    # 10 filings, 2 positions each = 20 positions; 3 filings have 1 invalid position each -> 3/20 = 15% pos error rate
    for i in range(10):
        if i < 3:
            errs = ["positions[1]: bad quote"]
            valid_idx = [0]
        else:
            errs = []
            valid_idx = [0, 1]
        (ext_dir / f"S{i}.json").write_text(json.dumps({
            "positions": [{"issue_id": "26-263:I01"}, {"issue_id": "26-263:I02"}],
            "valid_position_indices": valid_idx,
            "validation_errors": errs,
        }))
    stats = rdp.audit_extractions(ext_dir)
    assert stats["total_filings"] == 10
    assert stats["filings_with_errors"] == 3
    assert stats["filing_error_rate"] == 0.3
    assert stats["total_positions"] == 20
    assert stats["valid_positions"] == 17
    assert stats["pos_error_rate"] == pytest.approx(0.15)

    # Passes at 0.15 threshold, fails at 0.10 threshold unless allow_high_errors=True
    rdp.check_extraction_quality(stats, max_pos_error_rate=0.15, allow_high_errors=False)
    with pytest.raises(RuntimeError, match="position error rate"):
        rdp.check_extraction_quality(stats, max_pos_error_rate=0.10, allow_high_errors=False)
    rdp.check_extraction_quality(stats, max_pos_error_rate=0.10, allow_high_errors=True)


def test_stage_load_and_verify_marks_v2_registry_only_after_validation_and_api(
        tmp_path, monkeypatch):
    events = []
    state = PipelineState.load("25-240", path=tmp_path / "state.json")
    ctx = rdp.PipelineContext(
        docket="25-240", state=state, enroll=True, skip_backup=True,
    )
    monkeypatch.setattr(
        rdp, "_run_cmd",
        lambda cmd, dry_run=False: events.append(("cmd", " ".join(map(str, cmd)))),
    )
    monkeypatch.setattr(
        rdp, "mark_docket_v2_enriched",
        lambda docket: events.append(("mark", docket)),
    )

    def fake_api(ctx):
        events.append(("api", ctx.docket))
        return {"dossier_ok": True}

    monkeypatch.setattr(rdp, "_verify_live_api", fake_api)

    result = rdp.stage_load_and_verify(ctx)
    assert result.metrics["dossier_ok"] is True
    validate_idx = next(
        i for i, (kind, cmd) in enumerate(events)
        if kind == "cmd" and "tools/validate_graph.py" in cmd
    )
    validate_cmd = events[validate_idx][1]
    assert "--pending-v2-enriched 25-240" in validate_cmd
    api_idx = events.index(("api", "25-240"))
    mark_idx = events.index(("mark", "25-240"))
    assert validate_idx < api_idx < mark_idx


def test_stage_load_and_verify_does_not_mark_v2_when_api_verification_fails(
        tmp_path, monkeypatch):
    events = []
    state = PipelineState.load("25-240", path=tmp_path / "state.json")
    ctx = rdp.PipelineContext(
        docket="25-240", state=state, enroll=True, skip_backup=True,
    )
    monkeypatch.setattr(
        rdp, "_run_cmd",
        lambda cmd, dry_run=False: events.append(("cmd", " ".join(map(str, cmd)))),
    )
    monkeypatch.setattr(
        rdp, "mark_docket_v2_enriched",
        lambda docket: events.append(("mark", docket)),
    )

    def failing_api(ctx):
        raise RuntimeError("api unavailable")

    monkeypatch.setattr(rdp, "_verify_live_api", failing_api)
    with pytest.raises(RuntimeError, match="api unavailable"):
        rdp.stage_load_and_verify(ctx)
    assert not [e for e in events if e[0] == "mark"]


def test_auto_flag_runs_new_docket_end_to_end_without_human_pauses(tmp_path, monkeypatch):
    calls = []
    seen_skip_pilot = []
    state_path = tmp_path / "pipeline_state.json"

    def fake_stage(name):
        def _fn(ctx):
            calls.append(name)
            if name == "issue_spine" and not ctx.state.is_gate_approved("issue_spine"):
                return rdp.StageResult(paused_gate="issue_spine")
            if name == "pilot_extract":
                seen_skip_pilot.append(ctx.skip_pilot)
                if not ctx.skip_pilot and not ctx.state.is_gate_approved("pilot_eval"):
                    return rdp.StageResult(paused_gate="pilot_eval")
            return rdp.StageResult(metrics={"ok": True})

        return _fn

    monkeypatch.setattr(rdp, "STAGE_HANDLERS", {s: fake_stage(s) for s in rdp.STAGES})

    rc = rdp.main(["22-459", "--state-path", str(state_path), "--auto"])
    assert rc == 0
    assert calls == list(rdp.STAGES)
    assert seen_skip_pilot == [True]

    reloaded = PipelineState.load("22-459", path=state_path)
    assert reloaded.is_gate_approved("issue_spine") is True
    assert reloaded.data["gates"]["issue_spine"]["approved_by"] == "auto"

    # Subsequent --incremental delta run succeeds immediately without extra flags
    calls.clear()
    rc_inc = rdp.main(["22-459", "--state-path", str(state_path), "--incremental"])
    assert rc_inc == 0


def test_stage_issue_spine_blocks_auto_when_truncated_until_owner_approves(tmp_path, monkeypatch):
    monkeypatch.setattr(rdp.config, "ENRICH_ROOT", tmp_path / "enrichment")
    enrich = tmp_path / "enrichment" / "25-306"
    anchors = enrich / "anchors"
    anchors.mkdir(parents=True)
    nprm_txt = anchors / "01_nprm.txt"
    nprm_txt.write_text("1. Sample NPRM text.")
    manifest_path = anchors / "anchor_manifest.json"
    manifest_path.write_text(json.dumps({
        "docket": "25-306",
        "mode": "fcc_rulemaking",
        "documents": [{"role": "nprm", "label": "FCC-25-69", "text_path": str(nprm_txt)}],
    }))
    (enrich / "issues.json").write_text(json.dumps([
        {"issue_id": "25-306:I01", "name": "Issue 1", "category": "licensing"},
    ]))
    (enrich / "issues_meta.json").write_text(json.dumps({
        "docket": "25-306",
        "strategy": "single_pass",
        "source_chars": 870896,
        "processed_chars": 180000,
        "coverage_ratio": 0.2067,
        "truncated": True,
        "chunks_total": 1,
        "chunks_succeeded": 1,
    }))
    monkeypatch.setattr(rdp.anchor_docs, "materialize_anchors", lambda docket, overrides=None: manifest_path)

    state = PipelineState.load("25-306", path=enrich / "pipeline_state.json")
    state.approve_gate("issue_spine", approved_by="auto", note="--auto unattended run")
    ctx = rdp.PipelineContext(docket="25-306", state=state)

    # Auto-approval must be revoked and stage must pause at issue_spine gate
    res = rdp.stage_issue_spine(ctx)
    assert res.paused_gate == "issue_spine"
    assert state.is_gate_approved("issue_spine") is False
    assert "INCOMPLETE ANCHOR COVERAGE" in state.data["stages"]["issue_spine"]["summary"]

    # Explicit owner approval allows proceeding
    state.approve_gate("issue_spine", approved_by="owner", note="reviewed")
    res2 = rdp.stage_issue_spine(ctx)
    assert res2.paused_gate is None
    assert res2.metrics["truncated"] is True
    assert res2.metrics["coverage_ratio"] == 0.2067


def test_stage_issue_spine_blocks_auto_on_adversarial_petitions(tmp_path, monkeypatch):
    monkeypatch.setattr(rdp.config, "ENRICH_ROOT", tmp_path / "enrichment")
    enrich = tmp_path / "enrichment" / "25-331"
    anchors = enrich / "anchors"
    anchors.mkdir(parents=True)
    pn_txt = anchors / "01_public_notice.txt"
    pn_txt.write_text("Public Notice establishing pleading cycle.")
    manifest_path = anchors / "anchor_manifest.json"
    manifest_path.write_text(json.dumps({
        "docket": "25-331",
        "mode": "petition_public_notice",
        "has_adversarial_petitions": True,
        "documents": [
            {"role": "public_notice", "label": "DA-25-1000", "text_path": str(pn_txt)},
            {"role": "petition", "label": "Petition (DIRECTV)", "adversarial": True, "text_path": str(pn_txt)},
        ],
    }))
    (enrich / "issues.json").write_text(json.dumps([
        {"issue_id": "25-331:I01", "name": "Approve merger", "category": "licensing"},
    ]))
    (enrich / "issues_meta.json").write_text(json.dumps({
        "docket": "25-331",
        "strategy": "map_reduce",
        "source_chars": 100000,
        "processed_chars": 100000,
        "coverage_ratio": 1.0,
        "truncated": False,
        "chunks_total": 2,
        "chunks_succeeded": 2,
    }))
    monkeypatch.setattr(rdp.anchor_docs, "materialize_anchors", lambda docket, overrides=None: manifest_path)

    state = PipelineState.load("25-331", path=enrich / "pipeline_state.json")
    state.approve_gate("issue_spine", approved_by="auto", note="--auto unattended run")
    ctx = rdp.PipelineContext(docket="25-331", state=state)

    res = rdp.stage_issue_spine(ctx)
    assert res.paused_gate == "issue_spine"
    assert state.is_gate_approved("issue_spine") is False
    assert "ISSUE SPINE REVIEW REQUIRED" in state.data["stages"]["issue_spine"]["summary"]
    assert "adversarial petition" in state.data["stages"]["issue_spine"]["summary"]

    state.approve_gate("issue_spine", approved_by="owner", note="polarity verified")
    res2 = rdp.stage_issue_spine(ctx)
    assert res2.paused_gate is None


def test_audit_extractions_catches_window_parse_errors(tmp_path):
    import pytest
    ext_dir = tmp_path / "extractions"
    win_dir = ext_dir / "S1"
    win_dir.mkdir(parents=True)
    (ext_dir / "S1.json").write_text(json.dumps({
        "positions": [{"issue_id": "25-110:I01", "stance": "support", "arguments": []}],
        "valid_position_indices": [0],
        "validation_errors": [],
    }))
    (win_dir / "w000.json").write_text(json.dumps({"positions": [], "validation_errors": []}))
    (win_dir / "w001.json").write_text(json.dumps({
        "positions": [],
        "parse_error": "truncated completion (finish_reason='length')",
        "validation_errors": ["parse_error: truncated completion"],
    }))
    stats = rdp.audit_extractions(ext_dir)
    assert stats["parse_errors"] == 0
    assert stats["window_parse_errors"] == 1
    with pytest.raises(RuntimeError, match="window\\(s\\) hit unrecovered parse_error"):
        rdp.check_extraction_quality(stats)

