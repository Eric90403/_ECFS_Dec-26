from tools.prepare_gold import build_worksheet, prefill_positions, filing_source_chunks


def test_prefill_uses_only_valid_positions():
    extraction = {"positions": [{"issue_id": "I1"}, {"issue_id": "I2"}],
                  "valid_position_indices": [1]}
    assert [p["issue_id"] for p in prefill_positions(extraction)] == ["I2"]
    assert prefill_positions(extraction)[0]["source_position_index"] == 1


def test_prefill_skips_file_with_unrepaired_errors():
    extraction = {"positions": [{"issue_id": "I1"}],
                  "validation_errors": ["bad"]}
    assert prefill_positions(extraction) == []


def test_worksheet_preserves_model_prefill_and_source():
    extraction = {"docket": "25-110", "positions": [{"issue_id": "I1"}],
                  "validation_errors": []}
    worksheet = build_worksheet(
        "S1", extraction, {"filer_raw": "Filer", "type": "COMMENT"},
        {"7": {"page": 3, "text": "source"}})
    assert worksheet["review_status"] == "prefill_unreviewed"
    assert worksheet["gold_positions"][0]["source_position_index"] == 0
    assert worksheet["source_chunks"]["7"]["page"] == 3