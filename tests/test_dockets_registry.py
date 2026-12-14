"""Tests for dockets.yaml registry integration (D80)."""
from __future__ import annotations

from fetch import fetch_filings_docket as ffd


def test_load_registry_merges_yaml_dockets_without_duplicates(tmp_path):
    reg = tmp_path / "dockets.yaml"
    reg.write_text(
        "dockets:\n"
        "  26-263:\n"
        "    bureau: MB\n"
        "    title: 5G Broadcast Television\n"
        "    daily_sync: true\n"
        "  25-110:\n"
        "    bureau: WT\n"
        "    daily_sync: true\n"
        "  99-001:\n"
        "    bureau: GN\n"
        "    daily_sync: false\n"
    )
    enrolled = ffd.starter_docket_list(registry_path=reg)
    assert "26-263" in enrolled
    assert "99-001" not in enrolled
    assert enrolled.count("25-110") == 1


def test_enroll_docket_in_registry_is_idempotent_and_backfills_metadata(tmp_path):
    reg = tmp_path / "dockets.yaml"
    assert ffd.enroll_docket_in_registry("25-168", registry_path=reg) is True
    # Subsequent call with newly discovered bureau/title backfills missing fields once
    assert ffd.enroll_docket_in_registry(
        "25-168", bureau="MB", title="HC2 Broadcasting Holdings INC.", registry_path=reg
    ) is True
    settled = reg.read_text()
    assert "bureau: MB" in settled
    assert "HC2 Broadcasting Holdings INC." in settled
    assert ffd.enroll_docket_in_registry(
        "25-168", bureau="MB", title="HC2 Broadcasting Holdings INC.", registry_path=reg
    ) is False
    assert reg.read_text() == settled
    assert "25-168" in ffd.starter_docket_list(registry_path=reg)

    # Marking v2_enriched flips false -> true idempotently when docket is enrolled
    assert ffd.mark_docket_v2_enriched("25-168", registry_path=reg) is True
    assert "v2_enriched: true" in reg.read_text()
    assert ffd.mark_docket_v2_enriched("25-168", registry_path=reg) is False
    assert ffd.mark_docket_v2_enriched("not-enrolled", registry_path=reg) is False
