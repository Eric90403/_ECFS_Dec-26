import json

from tools.extract_positions import (build_prompt, build_extraction,
                                     load_state, save_state, select_candidates)

ISSUES = [{"issue_id": "25-110:I01", "name": "Lower 900 MHz",
           "description": "band plan"}]
CANDS = [{"id": 7, "page": 3, "text": "The swap causes harmful interference."}]


def test_build_prompt_contains_issue_and_chunk():
    prompt = build_prompt(ISSUES, CANDS)
    assert "25-110:I01" in prompt and "chunk_id=7 page=3" in prompt


def test_build_extraction_validates_quotes():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": None,
                          "arguments": [{"arg_type": "interference",
                                         "claim_span": {"quote": "The swap causes harmful interference.",
                                                        "page": 3, "chunk_id": 7},
                                         "evidence_spans": []}]}]}
    extraction, errors = build_extraction(
        obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert errors == []
    assert extraction["submission_id"] == "S1"
    assert extraction["extractor_version"] == "extract-v4"  # D63 bump
    assert extraction["valid_position_indices"] == [0]


def test_build_extraction_flags_hallucinated_quote():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": None,
                          "arguments": [{"arg_type": "interference",
                                         "claim_span": {"quote": "invented text",
                                                        "page": 3, "chunk_id": 7},
                                         "evidence_spans": []}]}]}
    _, errors = build_extraction(obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert any("not in source" in error for error in errors)


def test_build_extraction_checks_cited_chunk_and_page():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "arguments": [{"arg_type": "interference",
                                         "claim_span": {"quote": "The swap causes harmful interference.",
                                                        "page": 4, "chunk_id": 7},
                                         "evidence_spans": []}]}]}
    _, errors = build_extraction(obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert any("page does not match" in error for error in errors)


def test_repair_prompt_contains_errors_and_original_json():
    from tools.extract_positions import repair_prompt
    prompt = repair_prompt("BASE", {"positions": []}, ["bad quote"])
    assert "BASE" in prompt and "bad quote" in prompt
    assert "corrected JSON only" in prompt


def test_bare_single_position_is_wrapped():
    from tools.extract_positions import normalize_extraction_obj
    bare = {"issue_id": "25-110:I01", "stance": "support"}
    assert normalize_extraction_obj(bare) == {"positions": [bare]}
    assert normalize_extraction_obj([bare]) == {"positions": [bare]}


def test_state_roundtrip(tmp_path):
    path = tmp_path / "state.json"
    assert load_state(path) == {"done": []}
    save_state(path, {"done": ["S1"]})
    assert load_state(path) == {"done": ["S1"]}


def test_candidate_cap_covers_later_issues():
    chunks = [{"id": 1, "vector": [1, 0], "page": 1, "text": "a"},
              {"id": 2, "vector": [0, 1], "page": 1, "text": "b"}]
    issue_vectors = {"25-110:I01": [1, 0], "25-110:I02": [0, 1]}
    issues = [{"issue_id": "25-110:I01"}, {"issue_id": "25-110:I02"}]
    _, candidates = select_candidates(issues, issue_vectors, chunks, 1, 2)
    assert [chunk["id"] for chunk in candidates] == [1, 2]


def test_candidates_full_coverage_under_cap():
    # D64: short filings pass every chunk, regardless of vector rank or k
    chunks = [{"id": i, "vector": [1, 0], "page": 1, "text": str(i)}
              for i in range(1, 6)]
    issues = [{"issue_id": "25-110:I01"}]
    _, candidates = select_candidates(issues, {"25-110:I01": [1, 0]}, chunks, 1, 100)
    assert [chunk["id"] for chunk in candidates] == [1, 2, 3, 4, 5]
    # over the cap: per-issue top-k round-robin applies
    _, capped = select_candidates(issues, {"25-110:I01": [1, 0]}, chunks, 2, 2)
    assert len(capped) == 2