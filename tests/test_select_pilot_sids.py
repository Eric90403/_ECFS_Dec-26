"""Tests for deterministic stratified pilot sampling (D80)."""
from __future__ import annotations

from tools import select_pilot_sids as sampler


def test_select_pilot_stratifies_types_multi_attach_salvage_and_dedupes_retries():
    rows = [
        {"sid": "PET1", "n": "1", "type": "PET RM", "filer_raw": "XGN", "status": "ok"},
        # Duplicate ok row for C1 attachment 1 must NOT make C1 look multi-attachment
        {"sid": "C1", "n": "1", "type": "COMMENT", "filer_raw": "Solo", "status": "ok"},
        {"sid": "C1", "n": "1", "type": "COMMENT", "filer_raw": "Solo", "status": "ok"},
        {"sid": "C2", "n": "1", "type": "COMMENT", "filer_raw": "Sinclair", "status": "ok", "salvage": "ocr"},
        {"sid": "R1", "n": "1", "type": "REPLY COMM", "filer_raw": "NAB", "status": "ok"},
        {"sid": "EX1", "n": "1", "type": "NOTICE", "filer_raw": "XGN", "status": "ok"},
        {"sid": "EX1", "n": "2", "type": "NOTICE", "filer_raw": "XGN", "status": "ok"},
        {"sid": "C3", "n": "1", "type": "COMMENT", "filer_raw": "Small", "status": "ok"},
        {"sid": "C4", "n": "1", "type": "COMMENT", "filer_raw": "Small2", "status": "ok"},
    ]
    picked = sampler.select_sids(rows, size=4)
    assert len(picked) == 4
    # Must include the petition, the genuine multi-attachment EX1 (not retried C1), and OCR C2
    assert {"PET1", "EX1", "C2"}.issubset(set(picked))
    assert "C1" not in picked
    assert picked == sampler.select_sids(rows, size=4)


def test_select_pilot_returns_all_when_corpus_smaller_than_size():
    rows = [
        {"sid": f"S{i}", "n": "1", "type": "COMMENT", "filer_raw": f"F{i}", "status": "ok"}
        for i in range(4)
    ]
    assert sampler.select_sids(rows, size=15) == ["S0", "S1", "S2", "S3"]
