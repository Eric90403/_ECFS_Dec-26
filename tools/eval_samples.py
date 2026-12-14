#!/usr/bin/env python3
"""Dense retrieval + bge rerank eval samples for a docket's Qdrant collection.

Writes a JSON report with query, provenance, and snippets for owner review.
Run with the embed venv (qdrant-client):
    /mnt/data/embed/venv/bin/python tools/eval_samples.py --docket 25-110
"""
from __future__ import annotations

import argparse
import os
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import embed

S2P = ("Instruct: Given a web search query, retrieve relevant passages that "
       "answer the query.\nQuery: ")
QUERIES = [
    "Who has conducted experiments on BPS positioning?",
    "out-of-band emissions interference radio astronomy",
    "NextNav Lower 900 MHz proposal",
    "GPS backup complementary PNT resilient timing",
    "direct-to-device satellite interference NTIA",
    "Kassas positioning experiments",
]


def rerank(query: str, documents: list[str], top_n: int) -> list[dict]:
    if os.environ.get("ECFS_NO_VECTOR_CALLS"):
        raise RuntimeError("rerank calls disabled (ECFS_NO_VECTOR_CALLS=1)")
    body = json.dumps({"model": config.RERANK_MODEL, "query": query,
                       "documents": documents, "top_n": top_n}).encode()
    request = urllib.request.Request(
        config.RERANK_URL, data=body,
        headers={"Content-Type": "application/json"})
    response = json.load(urllib.request.urlopen(request, timeout=300))
    return response["results"]


def format_hits(query: str, hits, reranked: list[dict]) -> dict:
    rows = []
    for rank, item in enumerate(reranked, 1):
        hit = hits[item["index"]]
        payload = hit.payload or {}
        score = item.get("relevance_score", item.get("score", 0.0))
        rows.append({
            "rank": rank,
            "rerank_score": score,
            "dense_score": getattr(hit, "score", 0.0),
            "filer": payload.get("filer"),
            "type": payload.get("type"),
            "date_received": payload.get("date_received"),
            "doc_id": payload.get("doc_id"),
            "page": payload.get("page"),
            "class": payload.get("class"),
            "salvage": payload.get("salvage"),
            "snippet": " ".join((payload.get("text") or "").split())[:300],
        })
    return {"query": query, "results": rows}


def run_queries(client, collection: str, queries: list[str],
                top_k: int = 30, top_n: int = 5) -> list[dict]:
    report = []
    for query in queries:
        vector = embed([S2P + query])[0]
        hits = client.query_points(
            collection, query=vector, limit=top_k, with_payload=True).points
        if not hits:
            report.append({"query": query, "results": []})
            continue
        reranked = rerank(query, [hit.payload["text"] for hit in hits], min(top_n, len(hits)))
        report.append(format_hits(query, hits, reranked))
    return report


def resolve_queries(explicit: list[str] | None, issues_path: Path,
                    max_queries: int = 6) -> list[str]:
    """Use explicit --query overrides, else evenly spaced docket issues, else QUERIES."""
    if explicit:
        return list(explicit)
    if issues_path.exists():
        issues = json.loads(issues_path.read_text())
        if isinstance(issues, list) and issues:
            if len(issues) <= max_queries:
                chosen = issues
            else:
                chosen = [
                    issues[int(i * len(issues) / max_queries)]
                    for i in range(max_queries)
                ]
            built = []
            for item in chosen:
                name = (item.get("name") or "").strip()
                desc = (item.get("description") or "").strip()[:120]
                q = f"{name} — {desc}".strip(" —") if desc else name
                if q:
                    built.append(q)
            if built:
                return built
    return list(QUERIES)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docket", default="25-110")
    parser.add_argument("--collection", default=None)
    parser.add_argument("--output", type=Path, default=None,
                        help="JSON report (default: DATA_ROOT/enrichment/<docket>/eval_samples.json)")
    parser.add_argument("--top-k", type=int, default=30)
    parser.add_argument("--top-n", type=int, default=5)
    parser.add_argument("--query", action="append", default=None,
                        help="override probe query (repeatable)")
    return parser.parse_args(argv)


def main(argv=None):
    from qdrant_client import QdrantClient

    args = parse_args(argv)
    collection = args.collection or config.docket_collection(args.docket)
    output = args.output or (
        config.ENRICH_ROOT / args.docket / "eval_samples.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    client = QdrantClient(url=config.QDRANT_URL, timeout=120)
    queries = resolve_queries(args.query, config.ENRICH_ROOT / args.docket / "issues.json")
    results = run_queries(client, collection, queries, args.top_k, args.top_n)
    report = {
        "docket": args.docket,
        "collection": collection,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "queries": results,
    }
    output.write_text(json.dumps(report, indent=1))
    for result in results:
        print("=" * 100)
        print(f"QUERY: {result['query']}")
        for row in result["results"]:
            print(f"\n#{row['rank']} rerank={row['rerank_score']:.3f} "
                  f"dense={row['dense_score']:.3f}")
            print(f"   filer={row['filer']} | type={row['type']} | "
                  f"date={row['date_received']} | doc={row['doc_id']} | "
                  f"page={row['page']} | class={row['class']} | "
                  f"salvage={row['salvage']}")
            print(f"   {row['snippet']}...")
    print(f"wrote {output}")
    print("EVAL_SAMPLES_DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())