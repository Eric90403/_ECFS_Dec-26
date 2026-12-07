#!/usr/bin/env python3
"""Index a docket's chunks.jsonl into a per-docket Qdrant collection.

Embeddings come from the local stella server (1024-dim, Cosine). Payload keeps
filing/page/citation provenance and the chunk text; Neo4j never stores it.
Sub-2-word structural noise stays in chunks.jsonl but is not indexed.

Normal runs are crash-resumable via a per-collection state file. For a rebuild
after chunker changes, --reuse-vectors scrolls the existing collection first,
embeds only previously unseen texts, then recreates the collection and upserts
the complete new chunk set. Vector caches default under DATA_ROOT/chunks.

Run with the embed venv (has qdrant-client):
    /mnt/data/embed/venv/bin/python tools/index_chunks_qdrant.py --docket 25-110
    /mnt/data/embed/venv/bin/python tools/index_chunks_qdrant.py --docket 25-110 --reuse-vectors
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

QDRANT_URL = config.QDRANT_URL
EMBED_URL = config.EMBED_URL
EMBED_MODEL = config.EMBED_MODEL
DIM = 1024
CHUNKS_ROOT = config.DATA_ROOT / "chunks"
BATCH = 16

KEYWORD_FIELDS = ["doc_id", "docket", "filer", "type", "class", "salvage",
                  "date_received"]
INT_FIELDS = ["page", "chunk_i", "para_no", "n_footnotes"]
PAYLOAD_FIELDS = ["doc_id", "docket", "filer", "type", "date_received",
                  "class", "para_no", "chunk_i", "page", "breadcrumbs",
                  "self_cite", "salvage", "n_footnotes", "text"]


def load_chunks(docket: str):
    cpath = CHUNKS_ROOT / docket / "chunks.jsonl"
    mpath = CHUNKS_ROOT / docket / "chunks_meta.jsonl"
    chunks = [json.loads(line) for line in cpath.open(encoding="utf-8")]
    meta = {}
    if mpath.exists():
        for line in mpath.open(encoding="utf-8"):
            row = json.loads(line)
            meta[row["sid"]] = row
    return chunks, meta


def prepare_chunks(chunks: list[dict], meta: dict, min_words: int = 2,
                   limit: int = 0) -> list[dict]:
    prepared = []
    for chunk in chunks:
        if len(chunk["text"].split()) < min_words:
            continue
        row = dict(chunk)
        row["n_footnotes"] = int(meta.get(chunk["doc_id"], {}).get("n_footnotes", 0) or 0)
        prepared.append(row)
        if limit and len(prepared) >= limit:
            break
    return prepared


def embed(texts: list[str], attempts: int = 6) -> list[list[float]]:
    """Embed with retry/backoff and useful HTTP error bodies."""
    if not texts:
        return []
    body = json.dumps({"model": EMBED_MODEL, "input": texts}).encode()
    last = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(
                EMBED_URL, data=body, headers={"Content-Type": "application/json"})
            response = json.load(urllib.request.urlopen(req, timeout=600))
            return [d["embedding"] for d in
                    sorted(response["data"], key=lambda x: x["index"])]
        except urllib.error.HTTPError as exc:
            last = exc
            detail = exc.read().decode(errors="replace")[:200]
            wait = 10 * (attempt + 1)
            print(f"  embed attempt {attempt + 1}/{attempts} failed: HTTP "
                  f"{exc.code} {detail} — retry in {wait}s", flush=True)
            time.sleep(wait)
        except Exception as exc:
            last = exc
            wait = 10 * (attempt + 1)
            print(f"  embed attempt {attempt + 1}/{attempts} failed: "
                  f"{str(exc)[:80]} — retry in {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"embed failed after {attempts} attempts: {last}")


def state_path(docket: str, collection: str) -> Path:
    return CHUNKS_ROOT / docket / f".index_state_{collection}.json"


def load_state(path: Path, collection: str, total: int) -> int:
    """Return the last completed batch's final index, or -1 when unusable."""
    if not path.exists():
        return -1
    try:
        state = json.loads(path.read_text())
        if state.get("collection") == collection and state.get("total") == total:
            return int(state.get("last_i", -1))
    except Exception:
        pass
    return -1


def resolve_start(fresh: bool, last_i: int) -> int:
    """Convert saved state to a non-negative slice start (fresh start is 0)."""
    return 0 if fresh or last_i < 0 else last_i + 1


def save_state(path: Path, collection: str, total: int, last_i: int):
    path.write_text(json.dumps({"collection": collection, "total": total,
                                "last_i": last_i, "ts": time.time()}))


def scroll_vectors_by_text(client, collection: str) -> dict[str, list[float]]:
    """Read an existing collection into a text -> vector reuse map."""
    vectors = {}
    offset = None
    while True:
        points, offset = client.scroll(
            collection, limit=1000, offset=offset,
            with_payload=True, with_vectors=True)
        for point in points:
            text = (point.payload or {}).get("text")
            if text and point.vector is not None:
                vectors[text] = point.vector
        if offset is None:
            return vectors


def load_vector_cache(path: Path) -> dict[str, list[float]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_vector_cache(path: Path, vectors: dict[str, list[float]]):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(vectors, separators=(",", ":")))
    tmp.replace(path)


def build_reuse_vectors(client, collection: str, texts: list[str],
                        cache_path: Path, batch: int) -> dict[str, list[float]]:
    """Reuse old-collection vectors, embedding only genuinely new unique text."""
    wanted = set(texts)
    new_cache = cache_path.with_name(cache_path.stem + "_new.json")
    if cache_path.exists():
        reused = {t: v for t, v in load_vector_cache(cache_path).items()
                  if t in wanted}
    else:
        reused = {}
        if client.collection_exists(collection):
            old = scroll_vectors_by_text(client, collection)
            reused = {t: v for t, v in old.items() if t in wanted}
            print(f"scrolled {len(old)} old vectors; {len(reused)} reusable", flush=True)
        save_vector_cache(cache_path, reused)
    new_vectors = {t: v for t, v in load_vector_cache(new_cache).items()
                   if t in wanted}
    needed = sorted(wanted - set(reused) - set(new_vectors))
    print(f"reusable texts: {len(reused)} | cached new: {len(new_vectors)} | "
          f"to embed: {len(needed)}", flush=True)
    started = time.time()
    for offset in range(0, len(needed), batch):
        part = needed[offset:offset + batch]
        for text, vector in zip(part, embed(part)):
            new_vectors[text] = vector
        save_vector_cache(new_cache, new_vectors)
        print(f"  embedded {min(offset + batch, len(needed))}/{len(needed)} "
              f"({time.time() - started:.0f}s)", flush=True)
    return {**reused, **new_vectors}


def ensure_collection(client, collection: str):
    from qdrant_client import models
    if not client.collection_exists(collection):
        client.create_collection(
            collection_name=collection,
            vectors_config=models.VectorParams(size=DIM,
                                               distance=models.Distance.COSINE))
        print(f"created collection {collection} (dim={DIM} Cosine)")
    else:
        print(f"collection {collection} exists")
    for field in KEYWORD_FIELDS:
        try:
            client.create_payload_index(collection, field,
                                        models.PayloadSchemaType.KEYWORD)
        except Exception:
            pass
    for field in INT_FIELDS:
        try:
            client.create_payload_index(collection, field,
                                        models.PayloadSchemaType.INTEGER)
        except Exception:
            pass


def recreate_collection(client, collection: str):
    if client.collection_exists(collection):
        client.delete_collection(collection)
        print(f"deleted old {collection}")
    ensure_collection(client, collection)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docket", default="25-110")
    parser.add_argument("--collection", default=None,
                        help="default fcc_<docket>_trx; e.g. fcc_25_110_trx")
    parser.add_argument("--min-words", type=int, default=2)
    parser.add_argument("--limit", type=int, default=0, help="index first N (test)")
    parser.add_argument("--batch", type=int, default=BATCH)
    parser.add_argument("--fresh", action="store_true",
                        help="ignore resume state, re-index from 0")
    parser.add_argument("--reuse-vectors", action="store_true",
                        help="rebuild collection, reusing vectors for unchanged text")
    parser.add_argument("--reuse-cache", type=Path, default=None,
                        help="vector cache path (default: chunks/<docket>/.reuse_<collection>.json)")
    return parser.parse_args(argv)


def main(argv=None):
    from qdrant_client import QdrantClient, models

    args = parse_args(argv)
    collection = args.collection or config.docket_collection(args.docket)
    chunks, meta = load_chunks(args.docket)
    to_index = prepare_chunks(chunks, meta, args.min_words, args.limit)
    total = len(to_index)
    filtered = len(chunks) - len(prepare_chunks(chunks, meta, args.min_words, 0))
    print(f"collection={collection} docket={args.docket} | {total} chunks to index "
          f"(from {len(chunks)}; filtered {filtered} sub-{args.min_words}-word)")
    if not total:
        print("nothing to index")
        return 0

    client = QdrantClient(url=QDRANT_URL)
    if args.reuse_vectors:
        cache = args.reuse_cache or (
            CHUNKS_ROOT / args.docket / f".reuse_{collection}.json")
        vectors = build_reuse_vectors(
            client, collection, [p["text"] for p in to_index], cache, args.batch)
        recreate_collection(client, collection)
        start = 0
    else:
        vectors = None
        ensure_collection(client, collection)
        saved = load_state(state_path(args.docket, collection), collection, total)
        start = resolve_start(args.fresh, saved)
        if start:
            print(f"resuming from position {start} (state file)")
        elif saved >= 0 and not args.fresh:
            print("state points to completed index — starting fresh")
        elif state_path(args.docket, collection).exists() and not args.fresh:
            print("state file mismatch (collection/total changed) — starting fresh")

    sp = state_path(args.docket, collection)
    started = time.time()
    done = start
    for i in range(start, total, args.batch):
        batch = to_index[i:i + args.batch]
        batch_vectors = ([vectors[p["text"]] for p in batch] if vectors is not None
                         else embed([p["text"] for p in batch]))
        points = [models.PointStruct(
            id=p["id"], vector=vector,
            payload={key: p.get(key) for key in PAYLOAD_FIELDS})
            for p, vector in zip(batch, batch_vectors)]
        client.upsert(collection_name=collection, points=points)
        done += len(batch)
        elapsed = time.time() - started
        rate = (done - start) / elapsed if elapsed else 0
        eta = (total - done) / rate / 60 if rate else 0
        print(f"  {done}/{total} ({100 * done / total:.1f}%) | {rate:.2f} ch/s | "
              f"ETA {eta:.0f} min", flush=True)
        save_state(sp, collection, total, i + len(batch) - 1)

    elapsed = time.time() - started
    info = client.get_collection(collection)
    print(f"DONE {done} points in {elapsed / 60:.1f} min | collection now has "
          f"{info.points_count} points")
    sp.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())