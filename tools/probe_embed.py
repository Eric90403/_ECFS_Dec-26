#!/usr/bin/env python3
"""Probe the local embedding endpoint with real chunks from a docket.

Useful for reproducing an indexer embedding failure without touching Qdrant.
Run with the embed venv:
    /mnt/data/embed/venv/bin/python tools/probe_embed.py --docket 25-110
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config


def load_probe_texts(path: Path, count: int = 16, min_words: int = 2) -> list[str]:
    texts = []
    if not path.exists():
        return texts
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        if len(row.get("text", "").split()) >= min_words:
            texts.append(row["text"])
            if len(texts) >= count:
                break
    return texts


def probe(texts: list[str], timeout: int = 120) -> dict:
    body = json.dumps({"model": config.EMBED_MODEL, "input": texts}).encode()
    request = urllib.request.Request(
        config.EMBED_URL, data=body,
        headers={"Content-Type": "application/json"})
    started = time.time()
    try:
        response = json.load(urllib.request.urlopen(request, timeout=timeout))
        return {"ok": True, "vectors": len(response.get("data", [])),
                "seconds": round(time.time() - started, 3)}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code,
                "error": exc.read().decode(errors="replace")[:500]}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docket", default="25-110")
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--min-words", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=120)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    path = config.DATA_ROOT / "chunks" / args.docket / "chunks.jsonl"
    texts = load_probe_texts(path, args.count, args.min_words)
    body_bytes = len(json.dumps({"model": config.EMBED_MODEL, "input": texts}).encode())
    print(f"endpoint: {config.EMBED_URL}")
    print(f"model: {config.EMBED_MODEL}")
    print(f"texts: {len(texts)} | body bytes: {body_bytes} | "
          f"chars: {sum(len(text) for text in texts)}")
    result = probe(texts, args.timeout)
    print("RESULT:", json.dumps(result, indent=1))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())