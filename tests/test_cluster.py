from lib.cluster import greedy_clusters, medoid


def test_clusters_near_duplicates():
    ids = ["a", "b", "c"]
    vectors = [[1, 0], [0.99, 0.01], [0, 1]]
    clusters = greedy_clusters(ids, vectors, threshold=0.92)
    assert sorted(sorted(cluster) for cluster in clusters) == [["a", "b"], ["c"]]


def test_medoid_picks_central():
    ids = ["a", "b"]
    vectors = [[1, 0], [0.9, 0.1]]
    assert medoid(ids, vectors) in ids