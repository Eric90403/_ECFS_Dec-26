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
                          "recommendation": "Reject.",
                          "arguments": [{"arg_type": "interference",
                                         "claim": "c",
                                         "quote": "harmful interference",
                                         "page": 3, "chunk_id": 7}],
                          "quotes": [{"quote": "harmful interference",
                                      "page": 3, "chunk_id": 7}],
                          "confidence": 0.8}]}
    extraction, errors = build_extraction(
        obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert errors == []
    assert extraction["submission_id"] == "S1"
    assert extraction["extractor_version"] == "extract-v1"


def test_build_extraction_flags_hallucinated_quote():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": None,
                          "arguments": [{"arg_type": "interference",
                                         "claim": "c", "quote": "invented text",
                                         "page": 3, "chunk_id": 7}],
                          "confidence": 0.8}]}
    _, errors = build_extraction(obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert any("not in source" in error for error in errors)


def test_build_extraction_checks_cited_chunk_and_page():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "arguments": [{"arg_type": "interference",
                                         "claim": "c",
                                         "quote": "harmful interference",
                                         "page": 4, "chunk_id": 7}],
                          "confidence": 0.8}]}
    _, errors = build_extraction(obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert any("page does not match" in error for error in errors)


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