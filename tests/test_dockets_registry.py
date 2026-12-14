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


def test_enroll_docket_in_registry_is_idempotent(tmp_path):
    reg = tmp_path / "dockets.yaml"
    assert ffd.enroll_docket_in_registry("26-263", bureau="MB", title="5G Broadcast Television", registry_path=reg) is True
    first_bytes = reg.read_text()
    assert ffd.enroll_docket_in_registry("26-263", bureau="MB", registry_path=reg) is False
    assert reg.read_text() == first_bytes
    assert "26-263" in ffd.starter_docket_list(registry_path=reg)
