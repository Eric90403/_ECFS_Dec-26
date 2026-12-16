from lib.windowed import merge_extractions, window_chunks


def _chunks(n, size=100):
    return [{"id": i, "page": i, "text": chr(65 + i % 26) * size}
            for i in range(n)]


def test_window_budget_overlap_and_progress():
    chunks = _chunks(6, 100)
    windows = window_chunks(chunks, budget=350, overlap=2)
    assert [c["id"] for c in windows[0]] == [0, 1, 2]
    assert [c["id"] for c in windows[1]] == [1, 2, 3]
    assert windows[-1][-1]["id"] == 5
    assert all(windows)


def test_window_single_oversize_chunk_progresses():
    chunks = _chunks(3, 500)
    windows = window_chunks(chunks, budget=100, overlap=2)
    assert [len(w) for w in windows] == [1, 1, 1]


def test_merge_dedupes_and_flags_stance_conflict():
    issues = [{"issue_id": "I1"}, {"issue_id": "I2"}]
    claim = {"quote": "Claim one.", "page": 1, "chunk_id": 10}
    evidence = {"quote": "Evidence one.", "page": 1, "chunk_id": 11}
    w0 = {"window_index": 0, "positions": [
        {"issue_id": "I1", "stance": "support",
         "recommendation": {"quote": "Do it.", "page": 1, "chunk_id": 12},
         "arguments": [{"arg_type": "interference", "claim_span": claim,
                        "evidence_spans": [evidence]}]}]}
    w1 = {"window_index": 1, "positions": [
        {"issue_id": "I1", "stance": "support",
         "recommendation": {"quote": "Do it.", "page": 1, "chunk_id": 12},
         "arguments": [{"arg_type": "interference", "claim_span": claim,
                        "evidence_spans": [evidence]}]},
        {"issue_id": "I1", "stance": "oppose",
         "recommendation": None,
         "arguments": [{"arg_type": "other",
                        "claim_span": {"quote": "No.", "page": 2, "chunk_id": 13},
                        "evidence_spans": []}]}]}
    merged = merge_extractions([w0, w1], "S1", "25-110",
                               [{"id": 10, "page": 1, "text": "Claim one."},
                                {"id": 11, "page": 1, "text": "Evidence one."},
                                {"id": 12, "page": 1, "text": "Do it."},
                                {"id": 13, "page": 2, "text": "No."}],
                               issues)
    assert merged["windows"] == 2
    assert merged["stance_conflicts"] == ["I1"]
    assert len(merged["positions"]) == 2
    support = next(p for p in merged["positions"]
                   if p["stance"] == "support")
    assert len(support["arguments"]) == 1
    assert support["windows"] == [0, 1]
    assert all(p.get("stance_conflict") for p in merged["positions"])


def test_merge_tolerates_string_claim_span():
    w0 = {"window_index": 0, "positions": [
        {"issue_id": "I1", "stance": "support",
         "arguments": [{"arg_type": "other", "claim_span": "not a dict",
                        "evidence_spans": []}]}]}
    merged = merge_extractions([w0], "S1", "25-110",
                               [{"id": 1, "page": 1, "text": "x"}],
                               [{"issue_id": "I1"}])
    assert len(merged["positions"]) == 1
    assert merged["validation_errors"]


def test_merge_heals_unique_miscited_chunk():
    w0 = {"window_index": 0, "positions": [
        {"issue_id": "I1", "stance": "support",
         "arguments": [{"arg_type": "other",
                        "claim_span": {"quote": "Real claim text.",
                                       "page": 2, "chunk_id": 99},
                        "evidence_spans": []}]}]}
    chunks = [{"id": 1, "page": 1, "text": "Other text."},
              {"id": 2, "page": 2, "text": "Real claim text."}]
    merged = merge_extractions([w0], "S1", "25-110", chunks,
                               [{"issue_id": "I1"}])
    claim = merged["positions"][0]["arguments"][0]["claim_span"]
    assert claim["chunk_id"] == 2 and claim["page"] == 2
    assert merged["validation_errors"] == []
    assert merged["valid_position_indices"] == [0]


def test_merge_prunes_invalid_argument_without_poisoning_valid_windows():
    w0 = {"window_index": 0, "positions": [
        {"issue_id": "I1", "stance": "oppose",
         "arguments": [{"arg_type": "legal_challenge",
                        "claim_span": {"quote": "Valid claim sentence.", "page": 1, "chunk_id": 1},
                        "evidence_spans": []}]}]}
    w1 = {"window_index": 1, "positions": [
        {"issue_id": "I1", "stance": "oppose",
         "arguments": [{"arg_type": "economic_impact",
                        "claim_span": {"quote": "Hallucinated quote not in filing.", "page": 2, "chunk_id": 2},
                        "evidence_spans": []}]}]}
    chunks = [{"id": 1, "page": 1, "text": "Valid claim sentence."},
              {"id": 2, "page": 2, "text": "This is a mid-sentence fragment inside text."}]
    merged = merge_extractions([w0, w1], "S1", "25-331", chunks, [{"issue_id": "I1"}])
    assert merged["validation_errors"] == []
    assert merged["valid_position_indices"] == [0]
    assert len(merged["positions"][0]["arguments"]) == 1
    assert merged["positions"][0]["arguments"][0]["claim_span"]["quote"] == "Valid claim sentence."
    assert merged["positions"][0]["merge_pruned"]["arguments"] == 1
