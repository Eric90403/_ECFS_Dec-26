from tools.prepare_gold import build_worksheet, prefill_positions, filing_source_chunks


def test_prefill_includes_all_positions_with_error_hints():
    extraction = {"positions": [{"issue_id": "I1"}, {"issue_id": "I2"}],
                  "valid_position_indices": [1]}
    positions = prefill_positions(extraction)
    assert [p["issue_id"] for p in positions] == ["I1", "I2"]
    assert positions[1]["source_position_index"] == 1
    chunks = {"7": {"page": 3, "text": "source"}}
    hinted = prefill_positions(
        {"positions": [{"issue_id": "I1", "stance": "support",
                        "arguments": [{"arg_type": "other", "claim_span": {
                            "quote": "invented", "page": 3, "chunk_id": 7}}]}]},
        chunks, {"I1"})
    assert "prefill_errors" in hinted[0]


def test_prefill_keeps_errored_positions():
    extraction = {"positions": [{"issue_id": "I1"}],
                  "validation_errors": ["bad"]}
    assert len(prefill_positions(extraction)) == 1


def test_worksheet_preserves_model_prefill_and_source():
    extraction = {"docket": "25-110", "positions": [{"issue_id": "I1"}],
                  "validation_errors": []}
    worksheet = build_worksheet(
        "S1", extraction, {"filer_raw": "Filer", "type": "COMMENT"},
        {"7": {"page": 3, "text": "source"}})
    assert worksheet["review_status"] == "prefill_unreviewed"
    assert worksheet["gold_positions"][0]["source_position_index"] == 0
    assert worksheet["source_chunks"]["7"]["page"] == 3


def test_prefill_snaps_fragment_across_chunks():
    chunks = {"1": {"page": 1, "text": "Intro. The swap would be"},
              "2": {"page": 2, "text": "worse for the public."}}
    extraction = {"positions": [{
        "issue_id": "I1", "stance": "oppose",
        "arguments": [{"arg_type": "other",
                       "claim_span": {"quote": "worse for the public.",
                                      "page": 2, "chunk_id": 2},
                       "evidence_spans": []}]}]}
    position = prefill_positions(extraction, chunks, {"I1"})[0]
    claim = position["arguments"][0]["claim_span"]
    assert claim["quote"] == "The swap would be worse for the public."
    assert claim["chunk_ids"] == [1, 2]
    assert "prefill_errors" not in position