#!/usr/bin/env python3
"""V2 ECFS — index a docket's chunks.jsonl into a per-docket Qdrant collection.

Adapted from the proven vector-doc-pipeline index_to_qdrant.py for the V2
ECFS text-enrichment schema (D52). Embeddings come from the stella server
(HTTP, dunzhang/stella_en_1.5B_v5, 1024-dim L2-normalised -> Cosine).

Payload schema (one point per chunk):
    doc_id        KEYWORD   submission id (the filing)
    docket        KEYWORD
    filer         KEYWORD   raw filer name
    type          KEYWORD   submission-type description (COMMENT, NOTICE, ...)
    date_received KEYWORD
    class         KEYWORD   prose | numbered
    para_no       INTEGER   numbered class only
    chunk_i       INTEGER   chunk position within the filing
    page          INTEGER   1-based page (form-feed split)
    breadcrumbs   TEXT      page/section trail for display
    self_cite     TEXT      filing self-citation string
    salvage       KEYWORD   ocr | docx-pandoc | null  (down-weight at query)
    n_footnotes   INTEGER   footnotes extracted for this filing (join meta)
    text          (chunk body — returned on search)

Noise filter: chunks with fewer than --min-words (default 2) words are skipped
(the 1-word running-header/label atoms — 'Noted', 'Appendices'). The chunk
record stays complete in chunks.jsonl; only the index drops them.

Crash-resume: a state file records the last completed batch position; a
re-run resumes from there (upsert is idempotent by chunk id regardless).

Pitfalls honored (local-vector-db skill): qdrant-client not REST (REST upsert
is a silent no-op); no .search(); collection PUT via client.create_collection.

Run with the embed venv (has qdrant-client):
    /mnt/data/embed/venv/bin/python tools/index_chunks_qdrant.py --docket 25-110
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from qdrant_client import QdrantClient, models

QDRANT_URL = "http://localhost:6333"
EMBED_URL = "http://localhost:8003/v1/embeddings"
EMBED_MODEL = "dunzhang/stella_en_1.5B_v5"
DIM = 1024
CHUNKS_ROOT = Path("/mnt/data/_ECFS_/chunks")
BATCH = 16

# payload fields we create indexes on (Qdrant must index before filtering)
KEYWORD_FIELDS = ["doc_id", "docket", "filer", "type", "class", "salvage",
                  "date_received"]
INT_FIELDS = ["page", "chunk_i", "para_no", "n_footnotes"]


def load_chunks(docket: str):
    cpath = CHUNKS_ROOT / docket / "chunks.jsonl"
    mpath = CHUNKS_ROOT / docket / "chunks_meta.jsonl"
    chunks = [json.loads(l) for l in open(cpath, encoding="utf-8")]
    meta = {}
    if mpath.exists():
        for line in open(mpath, encoding="utf-8"):
            m = json.loads(line)
            meta[m["sid"]] = m
    return chunks, meta


def embed(texts: list[str], attempts: int = 6) -> list[list[float]]:
    """Embed with retry+backoff. stella is CPU-bound and can briefly 4xx/5xx
    while it restarts or recovers from load; a 3.6 h job must not die on a
    transient blip (checkpointing lets a hard failure resume anyway)."""
    body = json.dumps({"model": EMBED_MODEL, "input": texts}).encode()
    last = None
    for a in range(attempts):
        try:
            req = urllib.request.Request(EMBED_URL, data=body,
                                         headers={"Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=600))
            return [d["embedding"] for d in sorted(r["data"], key=lambda x: x["index"])]
        except urllib.error.HTTPError as e:
            last = e
            detail = e.read().decode(errors="replace")[:200]
            wait = 10 * (a + 1)
            print(f"  embed attempt {a+1}/{attempts} failed: HTTP {e.code} "
                  f"{detail} — retry in {wait}s", flush=True)
            time.sleep(wait)
        except Exception as e:  # URLError, JSON, timeout
            last = e
            wait = 10 * (a + 1)
            print(f"  embed attempt {a+1}/{attempts} failed: {str(e)[:80]} "
                  f"— retry in {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"embed failed after {attempts} attempts: {last}")


def state_path(docket: str, collection: str) -> Path:
    return CHUNKS_ROOT / docket / f".index_state_{collection}.json"


def load_state(p: Path, collection: str, total: int) -> int:
    """Return resume position (-1 = start fresh) or -1."""
    if not p.exists():
        return -1
    try:
        s = json.loads(p.read_text())
        if s.get("collection") == collection and s.get("total") == total:
            return int(s.get("last_i", -1))
    except Exception:
        pass
    return -1


def save_state(p: Path, collection: str, total: int, last_i: int):
    p.write_text(json.dumps({"collection": collection, "total": total,
                             "last_i": last_i, "ts": time.time()}))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--docket", default="25-110")
    ap.add_argument("--collection", default=None,
                    help="default fcc_<docket>; e.g. fcc_25_110")
    ap.add_argument("--min-words", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0, help="index first N (test)")
    ap.add_argument("--batch", type=int, default=BATCH)
    ap.add_argument("--fresh", action="store_true",
                    help="ignore resume state, re-index from 0")
    a = ap.parse_args()

    collection = a.collection or ("fcc_" + a.docket.replace("-", "_").replace(".", "_"))
    chunks, meta = load_chunks(a.docket)

    # noise filter + n_footnotes join
    to_index = []
    for c in chunks:
        if len(c["text"].split()) < a.min_words:
            continue
        m = meta.get(c["doc_id"], {})
        p = dict(c)
        p["n_footnotes"] = int(m.get("n_footnotes", 0) or 0)
        to_index.append(p)
    if a.limit:
        to_index = to_index[: a.limit]
    total = len(to_index)
    print(f"collection={collection} docket={a.docket} | {total} chunks to index "
          f"(from {len(chunks)}; filtered {len(chunks)-sum(1 for c in chunks if len(c['text'].split())>=a.min_words)} sub-{a.min_words}-word)")

    client = QdrantClient(url=QDRANT_URL)
    if not client.collection_exists(collection):
        client.create_collection(
            collection_name=collection,
            vectors_config=models.VectorParams(size=DIM, distance=models.Distance.COSINE))
        print(f"created collection {collection} (dim={DIM} Cosine)")
    else:
        print(f"collection {collection} exists")

    # payload indexes (idempotent)
    for f in KEYWORD_FIELDS:
        try:
            client.create_payload_index(collection, f,
                                        models.PayloadSchemaType.KEYWORD)
        except Exception:
            pass  # already exists
    for f in INT_FIELDS:
        try:
            client.create_payload_index(collection, f,
                                        models.PayloadSchemaType.INTEGER)
        except Exception:
            pass

    sp = state_path(a.docket, collection)
    start = 0 if a.fresh else load_state(sp, collection, total)
    if start > 0:
        print(f"resuming from position {start} (state file)")
        start += 1
    elif start < 0:
        # load_state -> -1 means no state file, or a collection/total mismatch.
        # Without this branch, start=-1 leaks into range() and the first batch
        # to_index[-1:15] is EMPTY -> stella 400 {"error":"Empty input"}.
        if sp.exists():
            print("state file mismatch (collection/total changed) — starting fresh")
        start = 0

    t0 = time.time()
    done = start
    for i in range(start, total, a.batch):
        batch = to_index[i: i + a.batch]
        vecs = embed([p["text"] for p in batch])
        pts = [models.PointStruct(id=p["id"], vector=v,
                                  payload={k: p.get(k) for k in
                                           ["doc_id", "docket", "filer", "type",
                                            "date_received", "class", "para_no",
                                            "chunk_i", "page", "breadcrumbs",
                                            "self_cite", "salvage",
                                            "n_footnotes", "text"]})
               for p, v in zip(batch, vecs)]
        client.upsert(collection_name=collection, points=pts)
        done += len(batch)
        el = time.time() - t0
        rate = (done - start) / el if el else 0
        eta = (total - done) / rate / 60 if rate else 0
        print(f"  {done}/{total} ({100*done/total:.1f}%) | {rate:.2f} ch/s | "
              f"ETA {eta:.0f} min", flush=True)
        save_state(sp, collection, total, i + len(batch) - 1)

    el = time.time() - t0
    info = client.get_collection(collection)
    print(f"DONE {done} points in {el/60:.1f} min | collection now has "
          f"{info.points_count} points")
    sp.unlink(missing_ok=True)  # clear resume state on clean completion


if __name__ == "__main__":
    main()