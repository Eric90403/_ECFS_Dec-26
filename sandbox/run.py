"""CLI for the freewheel graph sandbox.

Example:
  venv/bin/python -m sandbox.run --sid 1042817716000

Writes (default):
  /mnt/data/_ECFS_/sandbox/<sid>/freewheel.json
  /mnt/data/_ECFS_/sandbox/<sid>/normalized.json
  /mnt/data/_ECFS_/sandbox/<sid>/graph.json
  /home/eric/Desktop/ecfs-freewheel-<sid>.html
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sandbox import extract, graph, html  # noqa: E402

GOLD = Path("/mnt/data/_ECFS_/gold/25-110-paragraph")
OUT_ROOT = Path("/mnt/data/_ECFS_/sandbox")
DESKTOP = Path("/home/eric/Desktop")


def gold_stats(sid: str) -> dict:
    path = GOLD / f"{sid}.gold.json"
    if not path.exists():
        return {"positions": 0, "arguments": 0, "issues": 0,
                "evidence_spans": 0, "stance_conflicts": 0}
    d = json.loads(path.read_text())
    positions = d.get("gold_positions") or []
    args = 0
    ev = 0
    for p in positions:
        for a in p.get("arguments") or []:
            args += 1
            ev += len(a.get("evidence_spans") or [])
        rec = p.get("recommendation")
        if isinstance(rec, dict):
            ev += 1
    return {
        "positions": len(positions),
        "arguments": args,
        "issues": len({p["issue_id"] for p in positions}),
        "evidence_spans": ev,
        "stance_conflicts": sum(1 for p in positions if p.get("stance_conflict")),
        "filer": d.get("filer"),
        "type": d.get("type"),
        "date": d.get("date_received"),
        "docket": d.get("docket"),
    }


def filing_meta(sid: str, chunks: list[dict], freewheel: dict | None = None) -> dict:
    g = gold_stats(sid)
    doc = (freewheel or {}).get("document") or {}
    title = doc.get("title") or f"{g.get('filer') or 'Filing'} — {g.get('type') or 'document'} ({g.get('docket') or sid})"
    return {
        "sid": sid,
        "title": title,
        "summary": doc.get("summary") or "",
        "filer": g.get("filer") or "",
        "type": g.get("type") or "",
        "date": g.get("date") or doc.get("date") or "",
        "dockets": g.get("docket") or "",
        "n_chunks": len(chunks),
        "words": sum(len(c.get("text", "").split()) for c in chunks),
    }


def _save_meta(path: Path, response: dict, elapsed: float, thinking: bool,
               budget, max_tokens):
    meta = {
        "elapsed_seconds": round(elapsed, 1),
        "thinking": thinking,
        "thinking_token_budget": budget,
        "max_tokens": max_tokens,
        "usage": response.get("usage") or {},
        "content_chars": len(response.get("content") or ""),
        "reasoning_chars": len(response.get("reasoning") or ""),
    }
    path.write_text(json.dumps(meta, indent=2))


def _print_usage(response: dict):
    usage = response.get("usage") or {}
    details = usage.get("completion_tokens_details") or {}
    print(f"[usage] prompt={usage.get('prompt_tokens')} "
          f"completion={usage.get('completion_tokens')} "
          f"reasoning={details.get('reasoning_tokens')} "
          f"content_chars={len(response.get('content') or '')} "
          f"reasoning_chars={len(response.get('reasoning') or '')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sid", default="1042817716000")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--html", default=None)
    ap.add_argument("--reuse", action="store_true",
                    help="reuse existing freewheel/normalized JSON if present")
    ap.add_argument("--skip-normalize", action="store_true",
                    help="skip the labeling agent; use raw freewheel graph")
    ap.add_argument("--temperature", type=float, default=0.2)
    ap.add_argument("--thinking", action="store_true",
                    help="enable the model's reasoning channel")
    ap.add_argument("--thinking-budget", type=int, default=100000,
                    help="thinking_token_budget when --thinking is set")
    ap.add_argument("--max-tokens", type=int, default=None,
                    help="total output cap (default: 150k thinking, 60k not)")
    args = ap.parse_args()

    budget = args.thinking_budget if args.thinking else None
    max_tokens = args.max_tokens or (150000 if args.thinking else 60000)

    sid = args.sid
    out_dir = Path(args.out_dir) if args.out_dir else OUT_ROOT / sid
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = Path(args.html) if args.html else DESKTOP / f"ecfs-freewheel-{sid}.html"

    chunks = extract.load_chunks(sid)
    dictionary = extract.load_dictionary()
    meta = filing_meta(sid, chunks)
    gold = gold_stats(sid)

    fw_path = out_dir / "freewheel.json"
    norm_path = out_dir / "normalized.json"

    if args.reuse and fw_path.exists():
        print(f"[freewheel] reuse {fw_path}")
        freewheel = json.loads(fw_path.read_text())
    else:
        print(f"[freewheel] extracting {sid}: {len(chunks)} chunks, "
              f"{meta['words']} words …")
        t0 = time.time()
        freewheel, response = extract.freewheel_extract(
            chunks, meta, dictionary, temperature=args.temperature,
            thinking=args.thinking, thinking_token_budget=budget,
            max_tokens=max_tokens, timeout=3600)
        fw_path.write_text(json.dumps(freewheel, indent=2, ensure_ascii=False))
        (out_dir / "freewheel_raw.txt").write_text(response.get("content", ""))
        _save_meta(out_dir / "freewheel_meta.json", response, time.time() - t0,
                   args.thinking, budget, max_tokens)
        print(f"[freewheel] {len(freewheel['entities'])} entities, "
              f"{len(freewheel['relations'])} relations in {time.time()-t0:.1f}s")
        _print_usage(response)

    meta = filing_meta(sid, chunks, freewheel)

    if args.skip_normalize:
        normalized = extract.coerce_normalized({}, freewheel)
        print("[normalize] skipped")
    elif args.reuse and norm_path.exists():
        print(f"[normalize] reuse {norm_path}")
        normalized = json.loads(norm_path.read_text())
    else:
        print("[normalize] running graph classifier/labeling agent …")
        t0 = time.time()
        normalized, response = extract.normalize_graph(
            freewheel, dictionary, thinking=args.thinking,
            thinking_token_budget=budget, max_tokens=max_tokens, timeout=3600)
        norm_path.write_text(json.dumps(normalized, indent=2, ensure_ascii=False))
        (out_dir / "normalized_raw.txt").write_text(response.get("content", ""))
        _save_meta(out_dir / "normalized_meta.json", response,
                   time.time() - t0, args.thinking, budget, max_tokens)
        print(f"[normalize] {len(normalized['canonical_entities'])} canonical "
              f"entities, {len(normalized['canonical_relations'])} relations, "
              f"{len(normalized['new_types'])} new types in {time.time()-t0:.1f}s")
        _print_usage(response)

    g = graph.build_graph(normalized, freewheel, dictionary, meta, gold)
    (out_dir / "graph.json").write_text(json.dumps(g, indent=2, ensure_ascii=False))
    html.render_html(g, html_path)

    s = g["stats"]
    print("\n=== sandbox result ===")
    print(f"entities        {s['n_nodes']}")
    print(f"relations       {s['n_edges']}")
    print(f"claims          {s['n_claims']}  (assumptions {s['n_assumptions']}, "
          f"recommendations {s['n_recommendations']})")
    print(f"topics          {s['n_topics']}")
    print(f"types           {s['n_types']}  (new {s['n_new_types']}: "
          f"{', '.join(s['new_types']) or '—'})")
    print(f"merged mentions {s['n_merged']}")
    print(f"evidence quotes {s['n_evidence']}")
    print(f"\nJSON: {out_dir}")
    print(f"HTML: {html_path}")


if __name__ == "__main__":
    main()
