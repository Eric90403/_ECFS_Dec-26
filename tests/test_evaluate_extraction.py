from tools.evaluate_extraction import (
    load_gold_rows, multiset_counts, prf, recommendation_matches, evaluate)


def test_multiset_counts_and_prf():
    predicted = [{"issue_id": "I1", "stance": "support"},
                 {"issue_id": "I2", "stance": "oppose"}]
    gold = [{"issue_id": "I1", "stance": "support"},
            {"issue_id": "I2", "stance": "support"}]
    tp, fp, fn = multiset_counts(predicted, gold)
    assert (tp, fp, fn) == (1, 1, 1)
    assert prf(tp, fp, fn)["f1"] == 0.5


def test_recommendation_match_uses_canonical_aliases():
    predicted = [{"issue_id": "I1", "stance": "support",
                  "recommendation": "Reject this swap."}]
    gold = [{"issue_id": "I1", "stance": "support",
             "recommendation": "Reject the swap."}]
    aliases = {"reject this swap.": "rec:1", "reject the swap.": "rec:1"}
    assert recommendation_matches(predicted, gold, aliases) == (1, 1)


def test_evaluate_reports_quote_validity_and_filing_errors():
    extractions = {"S1": {
        "positions": [{"issue_id": "I1", "stance": "support",
                       "recommendation": "R",
                       "arguments": [{"claim_span": {"quote": "exact words",
                                                    "page": 2, "chunk_id": 9},
                                      "evidence_spans": []}]}],
        "valid_position_indices": [0],
        "validation_errors": [],
    }}
    gold_rows = {"S1": {
        "review_status": "reviewed",
        "gold_positions": [{"issue_id": "I1", "stance": "support",
                            "recommendation": "R"}],
        "source_chunks": {"9": {"page": 2, "text": "These are exact words."}},
    }}
    report = evaluate(extractions, gold_rows, [])
    metrics = report["metrics"]
    assert metrics["precision"] == 1.0 and metrics["recall"] == 1.0
    assert metrics["recommendation_match_rate"] == 1.0
    assert metrics["argument_quote_validity"] == 1.0
    assert metrics["filing_zero_error_rate"] == 1.0


def test_evaluate_counts_flagged_positions_honestly():
    # gold is prefilled with ALL model positions; the eval must not hide
    # positions behind valid_position_indices
    extractions = {"S1": {
        "positions": [{"issue_id": "I1", "stance": "support"},
                      {"issue_id": "I2", "stance": "oppose"}],
        "valid_position_indices": [1],
        "validation_errors": ["x"]}}
    gold_rows = {"S1": {"gold_positions": [
        {"issue_id": "I1", "stance": "support"}]}}
    metrics = evaluate(extractions, gold_rows, [])["metrics"]
    assert metrics["precision"] == 0.5 and metrics["recall"] == 1.0


def test_evaluate_with_missing_gold_reports_zero_recall():
    extractions = {"S1": {"positions": [{"issue_id": "I1", "stance": "support"}],
                          "valid_position_indices": [0],
                          "validation_errors": []}}
    report = evaluate(extractions, {"S1": {"gold_positions": []}}, [])
    assert report["metrics"]["false_positive"] == 1
    assert report["metrics"]["recall"] == 0.0

def test_load_gold_rows_only_reviewed(tmp_path):
    (tmp_path / "a.gold.json").write_text(
        '{"submission_id": "A", "review_status": "reviewed"}')
    (tmp_path / "b.gold.json").write_text(
        '{"submission_id": "B", "review_status": "prefill_unreviewed"}')
    (tmp_path / "c.gold.json").write_text(
        '{"submission_id": "C", "review_status": "draft_agent_review"}')
    rows, skipped = load_gold_rows(tmp_path)
    assert list(rows) == ["A"]
    assert skipped == {"prefill_unreviewed": 1, "draft_agent_review": 1}


def test_metrics_separate_detection_stance_and_argument_type():
    extractions = {"S1": {
        "positions": [{"issue_id": "I1", "stance": "support",
                       "arguments": [{"arg_type": "interference"}]}],
        "valid_position_indices": [0], "validation_errors": []}}
    gold = {"S1": {"review_status": "reviewed", "gold_positions": [
        {"issue_id": "I1", "stance": "oppose",
         "arguments": [{"arg_type": "interference"}]}]}}
    metrics = evaluate(extractions, gold, [])["metrics"]
    assert metrics["detection"]["f1"] == 1.0       # issue found
    assert metrics["stance"]["f1"] == 0.0          # wrong stance
    assert metrics["argument_type"]["f1"] == 1.0   # type still right


def test_cross_chunk_span_counts_as_valid_and_bounded():
    extractions = {"S1": {
        "positions": [{"issue_id": "I1", "stance": "support",
                       "arguments": [{"claim_span": {
                           "quote": "The swap would be worse for the public.",
                           "page": 1, "chunk_id": 1,
                           "chunk_ids": [1, 2], "page_end": 2},
                           "evidence_spans": []}]}],
        "valid_position_indices": [0], "validation_errors": []}}
    gold_rows = {"S1": {
        "review_status": "reviewed",
        "gold_positions": [{"issue_id": "I1", "stance": "support"}],
        "source_chunks": {
            "1": {"page": 1, "text": "Intro. The swap would be"},
            "2": {"page": 2, "text": "worse for the public."}}}}
    metrics = evaluate(extractions, gold_rows, [])["metrics"]
    assert metrics["argument_quote_validity"] == 1.0
    assert metrics["argument_span_boundary_rate"] == 1.0
