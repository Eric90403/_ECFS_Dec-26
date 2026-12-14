from tools.canonicalize_recommendations import (
    extraction_positions, exact_dedup, recommendation_entries,
    build_recommendations, semantic_recommendation_clusters, rec_id)


def _position(sid, issue, rec, claim="because", index=0):
    return {"submission_id": sid, "issue_id": issue, "stance": "support",
            "recommendation": rec,
            "arguments": [{"arg_type": "other", "claim": claim,
                           "quote": claim, "page": 1, "chunk_id": 1}],
            "confidence": 0.8, "_index": index}


def test_position_index_and_keys():
    positions = extraction_positions({
        "S2": {"positions": [_position("ignored", "I1", "R")]},
        "S1": {"positions": [_position("ignored", "I1", "R")]},
    })
    assert [position["submission_id"] for position in positions] == ["S1", "S2"]
    assert [position["_key"] for position in positions] == [
        "S1|I1|0", "S2|I1|0"]


def test_extraction_positions_skips_invalid_when_requested():
    extractions = {"S1": {"positions": [{"issue_id": "I1"}, {"issue_id": "I2"}],
                          "valid_position_indices": [1]},
                   "S2": {"positions": [{"issue_id": "I1"}],
                          "validation_errors": ["bad"]}}
    assert [(position["submission_id"], position["_index"])
            for position in extraction_positions(extractions)] == [("S1", 1)]
    assert len(extraction_positions(extractions, valid_only=False)) == 3
    positions = [
        dict(_position("S1", "I1", "Reject the swap."), _key="S1|I1|0"),
        dict(_position("S2", "I1", "reject  the swap.", index=0),
             _key="S2|I1|0"),
        dict(_position("S3", "I1", "Approve the swap."), _key="S3|I1|0"),
    ]
    mapping = exact_dedup(positions)
    assert mapping["S2|I1|0"] == mapping["S1|I1|0"]
    assert mapping["S3|I1|0"] != mapping["S1|I1|0"]
    assert set(mapping.values()) == {"S1|I1|0", "S3|I1|0"}


def test_semantic_cluster_uses_issue_local_medoid():
    entries = [
        dict(_position("S1", "I1", "Reject the swap."), rec_key="r1",
             rec_text="Reject the swap."),
        dict(_position("S2", "I1", "Reject this swap."), rec_key="r2",
             rec_text="Reject this swap."),
        dict(_position("S3", "I2", "Reject the swap."), rec_key="r3",
             rec_text="Reject the swap."),
    ]
    vectors = {"r1": [1.0, 0.0], "r2": [0.99, 0.01], "r3": [1.0, 0.0]}
    mapping = semantic_recommendation_clusters(entries, vectors, threshold=0.92)
    assert mapping["r1"] == mapping["r2"]
    assert mapping["r3"] == "r3"


def test_build_recommendations_maps_all_keys_and_counts():
    positions = [
        dict(_position("S1", "I1", "Reject the swap.", claim="interference"),
             _key="S1|I1|0"),
        dict(_position("S2", "I1", "Reject this swap.", claim="other"),
             _key="S2|I1|0"),
        dict(_position("S2", "I2", "Study BPS.", claim="more study"),
             _key="S2|I2|0"),
    ]
    entries = recommendation_entries(positions)
    assert len(entries) == 3
    vectors = {"S1|r:I1|0": [1.0, 0.0], "S2|r:I1|0": [0.99, 0.01],
               "S2|r:I2|0": [0.0, 1.0]}
    result = build_recommendations(positions, vectors, threshold=0.92)
    assert len(result["canonical_recommendations"]) == 2
    assert result["rec_key_to_canonical_rec_id"]["S1|r:I1|0"] == \
        result["rec_key_to_canonical_rec_id"]["S2|r:I1|0"]
    assert set(result["exact_positions"].values()) == {
        "S1|I1|0", "S2|I1|0", "S2|I2|0"}
    assert rec_id("I1", "Reject the swap.") == rec_id("I1", " reject  the swap. ")


def test_parse_args_accepts_out_dir():
    from tools.canonicalize_recommendations import parse_args
    args = parse_args(["26-263", "--out-dir", "/tmp/run1"])
    assert args.docket == "26-263" and str(args.out_dir) == "/tmp/run1"
