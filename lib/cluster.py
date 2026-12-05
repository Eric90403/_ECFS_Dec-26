"""Greedy cosine clustering for canonicalization (pure, no I/O)."""
from __future__ import annotations

from lib.candidates import cosine


def greedy_clusters(ids, vectors, threshold=0.92):
    """ids[i] <-> vectors[i]. Returns list of clusters (lists of ids)."""
    if len(ids) != len(vectors):
        raise ValueError("ids and vectors must have equal lengths")
    clusters = []
    for identifier, vector in zip(ids, vectors):
        best = None
        best_similarity = -1.0
        for index, cluster in enumerate(clusters):
            similarity = cosine(vector, cluster["centroid"])
            if similarity > best_similarity:
                best, best_similarity = index, similarity
        if best is not None and best_similarity >= threshold:
            cluster = clusters[best]
            cluster["members"].append(identifier)
            count = len(cluster["members"])
            cluster["centroid"] = [
                (cluster["centroid"][dimension] * (count - 1) + vector[dimension]) / count
                for dimension in range(len(vector))]
        else:
            clusters.append({"members": [identifier], "centroid": list(vector)})
    return [cluster["members"] for cluster in clusters]


def medoid(ids, vectors):
    """Return the id with highest mean cosine to the others."""
    if len(ids) != len(vectors) or not ids:
        raise ValueError("ids and vectors must be non-empty and equal length")
    if len(ids) == 1:
        return ids[0]
    best, best_score = ids[0], -1.0
    for identifier, vector in zip(ids, vectors):
        score = sum(cosine(vector, other) for other in vectors) / len(vectors)
        if score > best_score:
            best, best_score = identifier, score
    return best