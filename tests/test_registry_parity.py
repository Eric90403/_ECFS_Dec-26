"""Offline tests for dockets.yaml <-> Issue-spine parity (D85)."""
from __future__ import annotations

from lib.registry import v2_enriched_dockets, v2_parity_mismatches


def test_v2_enriched_dockets_reads_registry(tmp_path):
    reg = tmp_path / "dockets.yaml"
    reg.write_text(
        "dockets:\n"
        "  25-306:\n"
        "    v2_enriched: true\n"
        "  22-459:\n"
        "    v2_enriched: false\n"
        "  16-142:\n"
        "    daily_sync: true\n"
    )
    assert v2_enriched_dockets(reg) == {"25-306"}


def test_v2_parity_mismatches_both_directions(tmp_path):
    reg = tmp_path / "dockets.yaml"
    reg.write_text(
        "dockets:\n"
        "  25-306:\n"
        "    v2_enriched: true\n"
        "  22-459:\n"
        "    v2_enriched: false\n"
    )
    mismatches = v2_parity_mismatches({"25-306", "22-459"}, reg)
    assert mismatches == ["22-459: has Issue nodes but v2_enriched!=true"]


def test_v2_parity_mismatches_allows_pending_onboarding_docket(tmp_path):
    reg = tmp_path / "dockets.yaml"
    reg.write_text(
        "dockets:\n"
        "  25-306:\n"
        "    v2_enriched: true\n"
        "  25-240:\n"
        "    v2_enriched: false\n"
    )
    assert v2_parity_mismatches(
        {"25-306", "25-240"},
        reg,
        pending_v2_enriched={"25-240"},
    ) == []
    # A pending exception only suppresses the has-Issues/false direction.
    assert v2_parity_mismatches(
        {"25-306", "25-240", "24-240"},
        reg,
        pending_v2_enriched={"25-240"},
    ) == ["24-240: has Issue nodes but v2_enriched!=true"]

    mismatches = v2_parity_mismatches({"25-306"}, reg)
    assert mismatches == []

    reg.write_text(
        "dockets:\n"
        "  25-306:\n"
        "    v2_enriched: true\n"
        "  22-459:\n"
        "    v2_enriched: true\n"
    )
    assert v2_parity_mismatches({"25-306", "22-459"}, reg) == []
    assert v2_parity_mismatches({"25-306"}, reg) == [
        "22-459: v2_enriched=true but no Issue nodes"
    ]
