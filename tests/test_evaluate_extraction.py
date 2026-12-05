from tools.evaluate_extraction import (multiset_counts, prf,
                                       recommendation_matches, evaluate)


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
                       "arguments": [{"quote": "exact words", "page": 2,
                                      "chunk_id": 9}]}],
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


def test_evaluate_with_missing_gold_reports_zero_recall():
    extractions = {"S1": {"positions": [{"issue_id": "I1", "stance": "support"}],
                          "valid_position_indices": [0],
                          "validation_errors": []}}
    report = evaluate(extractions, {"S1": {"gold_positions": []}}, [])
    assert report["metrics"]["false_positive"] == 1
    assert report["metrics"]["recall"] == 0.0