from lib.candidates import top_k
from tools.extract_retrieval import (combine_issue_results,
                                     issue_extraction_path,
                                     select_issue_chunks)


def test_select_issue_chunks_orders_by_filing():
    chunks = [{"id": i, "vector": [1.0, 0.0], "page": i, "text": "x"}
              for i in range(5)]
    chunks[4]["vector"] = [0.0, 1.0]
    hits = select_issue_chunks([1.0, 0.0], chunks, 2)
    assert len(hits) == 2
    assert [c["id"] for c in hits] == sorted(c["id"] for c in hits)


def test_combine_issue_results_flattens_positions():
    results = [
        {"issue_id": "I1", "positions": [{"issue_id": "I1"}],
         "validation_errors": [], "candidates": [], "extracted_at": "a"},
        {"issue_id": "I2", "positions": [{"issue_id": "I2"},
                                          {"issue_id": "I2"}],
         "validation_errors": ["e"], "candidates": [], "extracted_at": "b"},
    ]
    merged = combine_issue_results(results, "S1", "25-110")
    assert [p["issue_id"] for p in merged["positions"]] == ["I1", "I2", "I2"]
    assert merged["valid_position_indices"] == [0, 1, 2]
    assert merged["validation_errors"] == ["I2: e"]
    assert merged["extractor_version"].endswith("-rag")


def test_issue_extraction_path_safe(tmp_path):
    p = issue_extraction_path(tmp_path, "S1", "25-110:I01")
    assert p.name == "25-110_I01.json"


def test_combine_falls_back_to_retrieved_chunk_ids():
    results = [{"issue_id": "I1", "positions": [],
                "validation_errors": [], "retrieved_chunk_ids": [3, 4],
                "extracted_at": "x"}]
    merged = combine_issue_results(results, "S1", "25-110")
    assert {(c["issue_id"], c["chunk_id"]) for c in merged["candidates"]} == {
        ("I1", 3), ("I1", 4)}
