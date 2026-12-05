"""Candidate chunk selection for extraction (pure, no I/O)."""
from __future__ import annotations

import math


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


def top_k(query_vector, chunks, k):
    """chunks: [{id, vector, page, text}] -> top-k by cosine, descending."""
    if k <= 0:
        return []
    return sorted(chunks, key=lambda chunk: cosine(query_vector, chunk["vector"]),
                  reverse=True)[:k]


def merge_candidates(per_issue, cap):
    """Round-robin dedupe across issues so early issues cannot consume the cap."""
    if cap <= 0:
        return []
    seen = {}
    merged = []
    positions = {issue_id: 0 for issue_id in per_issue}
    while len(merged) < cap:
        added = False
        for issue_id, chunks in per_issue.items():
            index = positions[issue_id]
            if index >= len(chunks):
                continue
            chunk = chunks[index]
            positions[issue_id] += 1
            if chunk["id"] in seen:
                continue
            seen[chunk["id"]] = chunk
            merged.append(chunk)
            added = True
            if len(merged) >= cap:
                break
        if not added:
            break
    return merged