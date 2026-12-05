from lib.candidates import cosine, top_k, merge_candidates


def test_cosine():
    assert abs(cosine([1, 0], [1, 0]) - 1.0) < 1e-9
    assert abs(cosine([1, 0], [0, 1])) < 1e-9
    assert cosine([], [1]) == 0.0


def test_top_k_orders_by_similarity():
    chunks = [{"id": 1, "vector": [1, 0]}, {"id": 2, "vector": [0.9, 0.1]},
              {"id": 3, "vector": [0, 1]}]
    assert [chunk["id"] for chunk in top_k([1, 0], chunks, 2)] == [1, 2]
    assert top_k([1, 0], chunks, 0) == []


def test_merge_dedupes_and_caps():
    per_issue = {"A": [{"id": 1}, {"id": 2}], "B": [{"id": 2}, {"id": 3}]}
    assert [chunk["id"] for chunk in merge_candidates(per_issue, 10)] == [1, 2, 3]
    assert len(merge_candidates(per_issue, 2)) == 2