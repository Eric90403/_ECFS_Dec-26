"""Run the freewheel enrichment loop over the 25 25-110 filings.

Writes per-filing:
  /mnt/data/_ECFS_/gold_v3/enrichment/<sid>/freewheel.json
  .../normalized.json
  .../freewheel_raw.txt
  .../meta.json

Freewheel extraction is thinking-on; canonicalization is deterministic
(alias reconciliation) so the loop is 25 calls, not 50.
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))

from sandbox import extract  # noqa: E402

GOLD = Path("/mnt/data/_ECFS_/gold/25-110-paragraph")
OUT = Path("/mnt/data/_ECFS_/gold_v3/enrichment")
DICTIONARY = extract.load_dictionary()


def chunks_for(doc):
    chunks = []
    for cid, c in (doc.get("source_chunks") or {}).items():
        chunks.append({
            "id": int(cid) if str(cid).isdigit() else cid,
            "page": c.get("page"),
            "class": "body",
            "text": c.get("text", ""),
        })
    chunks.sort(key=lambda c: c["id"] if isinstance(c["id"], int) else 10**9)
    return chunks


def targets(words):
    if words < 1500:
        return "15-30", "20-45"
    if words < 5000:
        return "30-55", "40-90"
    if words < 12000:
        return "45-75", "60-120"
    return "60-100", "90-160"


def one(path, *, reuse, budget, max_tokens):
    sid = path.name.split(".")[0]
    doc = json.loads(path.read_text())
    out_dir = OUT / sid
    out_dir.mkdir(parents=True, exist_ok=True)
    fp = out_dir / "freewheel.json"
    np = out_dir / "normalized.json"
    if reuse and fp.exists() and np.exists():
        fw = json.loads(fp.read_text())
        norm = json.loads(np.read_text())
        return sid, doc, fw, norm, {"reused": True}
    chunks = chunks_for(doc)
    words = sum(len(c["text"].split()) for c in chunks)
    te, tr = targets(words)
    meta = {
        "filer": doc.get("filer", ""), "type": doc.get("type", ""),
        "date": doc.get("date_received", ""), "dockets": doc.get("docket", "25-110"),
        "section": f"full filing ({len(chunks)} chunks, {words} words)",
        "target_entities": te, "target_relations": tr,
    }
    t0 = time.time()
    fw, response = extract.freewheel_extract(
        chunks, meta, DICTIONARY, temperature=0.2, thinking=True,
        thinking_token_budget=budget, max_tokens=max_tokens, timeout=3600)
    fp.write_text(json.dumps(fw, indent=2, ensure_ascii=False))
    (out_dir / "freewheel_raw.txt").write_text(response.get("content", ""))
    norm = extract.coerce_normalized({}, fw)
    np.write_text(json.dumps(norm, indent=2, ensure_ascii=False))
    usage = response.get("usage") or {}
    det = usage.get("completion_tokens_details") or {}
    info = {
        "elapsed_seconds": round(time.time() - t0, 1),
        "usage": usage,
        "reasoning_tokens": det.get("reasoning_tokens"),
        "chunks": len(chunks), "words": words,
        "targets": [te, tr],
        "entities": len(fw.get("entities") or []),
        "relations": len(fw.get("relations") or []),
        "canonical_entities": len(norm.get("canonical_entities") or []),
        "canonical_relations": len(norm.get("canonical_relations") or []),
        "normalizer": "deterministic",
    }
    (out_dir / "meta.json").write_text(json.dumps(info, indent=2))
    return sid, doc, fw, norm, info


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--budget", type=int, default=40000)
    ap.add_argument("--max-tokens", type=int, default=100000)
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--sids", default="")
    args = ap.parse_args()
    paths = sorted(GOLD.glob("*.gold.json"))
    if args.sids:
        want = set(args.sids.split(","))
        paths = [p for p in paths if p.name.split(".")[0] in want]
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"[enrich] {len(paths)} filings, workers={args.workers}")
    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(one, p, reuse=args.reuse, budget=args.budget,
                               max_tokens=args.max_tokens): p for p in paths}
        for fut in as_completed(futures):
            p = futures[fut]
            sid = p.name.split(".")[0]
            try:
                sid, doc, fw, norm, info = fut.result()
                results.append((sid, info))
                print(f"[{sid}] {len(fw.get('entities') or [])} entities / "
                      f"{len(fw.get('relations') or [])} relations "
                      f"({info.get('elapsed_seconds','reused')}s, "
                      f"reason={info.get('reasoning_tokens')})")
            except Exception as exc:  # noqa: BLE001
                print(f"[{sid}] FAILED {type(exc).__name__}: {exc}")
    print(f"[enrich] done: {len(results)}/{len(paths)}")
    (OUT / "loop_summary.json").write_text(json.dumps(
        [{"sid": sid, **info} for sid, info in sorted(results)], indent=2))


if __name__ == "__main__":
    main()