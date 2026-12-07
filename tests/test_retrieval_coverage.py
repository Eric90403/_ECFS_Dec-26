from tools.measure_retrieval_coverage import gold_spans, measure


def test_gold_spans_yields_claim_evidence_recommendation():
    position = {
        "recommendation": {"quote": "Do it.", "page": 2, "chunk_id": 9},
        "arguments": [{"claim_span": {"quote": "Claim.", "page": 1,
                                      "chunk_id": 3},
                       "evidence_spans": [{"quote": "Evidence.", "page": 1,
                                           "chunk_id": 4}]}],
    }
    assert [kind for kind, _ in gold_spans(position)] == [
        "claim", "evidence", "recommendation"]


def test_measure_checks_gold_chunks_against_issue_candidates():
    gold_rows = {"S1": {"gold_positions": [{
        "issue_id": "I1",
        "arguments": [{"claim_span": {"quote": "Claim.", "page": 1,
                                      "chunk_id": 3},
                       "evidence_spans": [{"quote": "Evidence.", "page": 1,
                                           "chunk_id": 4}]}],
    }]}}
    extractions = {"S1": {"candidates": [
        {"issue_id": "I1", "chunk_id": 3},
        {"issue_id": "I2", "chunk_id": 4},
    ]}}
    totals, per_issue = measure(gold_rows, extractions)
    assert totals["claim_covered"] == 1
    assert totals["evidence_missing"] == 1
    assert per_issue["I1"]["evidence_total"] == 1


def test_measure_handles_position_without_spans():
    gold_rows = {"S1": {"gold_positions": [{"issue_id": "I2"}]}}
    totals, per_issue = measure(gold_rows, {"S1": {"candidates": []}})
    assert per_issue["I2"]["positions_without_spans"] == 1
    assert totals["claim_total"] == 0
