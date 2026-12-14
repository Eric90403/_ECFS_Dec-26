from load import load_enrichment as loader


def test_stable_ids_are_deterministic_and_distinct():
    assert loader.position_id("S1", "25-110:I01", 0) == \
        loader.position_id("S1", "25-110:I01", 0)
    assert loader.position_id("S1", "25-110:I01", 0) != \
        loader.position_id("S1", "25-110:I01", 1)
    assert loader.argument_id("pos:x", 0) != loader.argument_id("pos:x", 1)


def test_loadable_positions_skips_invalid_indices():
    extractions = {
        "S1": {"positions": [{"issue_id": "I1"}, {"issue_id": "I2"}],
               "valid_position_indices": [1]},
        "S2": {"positions": [{"issue_id": "I1"}], "validation_errors": []},
        "S3": {"positions": [{"issue_id": "I1"}],
               "validation_errors": ["positions[0]: bad quote"]},
    }
    positions = loader.loadable_positions(extractions)
    assert [(position["submission_id"], position["_index"])
            for position in positions] == [("S1", 1), ("S2", 0)]
    assert positions[0]["_key"] == "S1|I2|1"


def test_aggregate_candidates_keeps_best_and_counts():
    extractions = {"S1": {"candidates": [
        {"issue_id": "I1", "chunk_id": 1, "score": 0.4},
        {"issue_id": "I1", "chunk_id": 2, "score": 0.8},
        {"issue_id": "I2", "chunk_id": 3, "score": 0.5},
    ]}, "S2": {"candidates": [
        {"issue_id": "I1", "chunk_id": 4, "score": 0.6},
    ]}}
    rows = loader.aggregate_candidates(extractions)
    assert len(rows) == 3
    first = next(row for row in rows if row["sid"] == "S1" and row["issue_id"] == "I1")
    assert first["chunk_id"] == 2 and first["score"] == 0.8
    assert first["candidate_count"] == 2


def test_load_functions_use_merge_for_idempotent_writes(monkeypatch):
    writes = []
    monkeypatch.setattr(loader, "run_write",
                        lambda query, **params: writes.append((query, params)) or [])
    issues = [{"issue_id": "I1", "name": "N", "category": "other",
               "noi_para": 1, "description": "D", "quote": "Q",
               "docket": "25-110", "source": "noi_question"}]
    loader.load_issues(issues)
    loader.load_issues(issues)
    assert len(writes) == 2
    assert all("MERGE (i:Issue {issue_id:$issue_id})" in query
               for query, _ in writes)
    assert writes[0][1]["issue_id"] == writes[1][1]["issue_id"]
    assert "i.source_doc=$source_doc" in writes[0][0]
    assert "i.anchor_ref=$anchor_ref" in writes[0][0]
    assert writes[0][1]["source_doc"] is None
    assert writes[0][1]["anchor_ref"] is None