"""Sectioned (map-reduce) extraction for documents larger than a single
freewheel call should handle.

Map: split the text into paragraph windows, extract each window independently.
Reduce: prefix IDs, merge, run the labeling agent on the merged graph, attach
section membership, derive dynamic lenses, render the same HTML dashboard.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sandbox import extract, graph, html  # noqa: E402


def read_text(path: Path) -> str:
    return path.read_text(errors="replace")


def paragraphs(text: str):
    """(page, paragraph) tuples. Page comes from form feeds."""
    out = []
    for page, block in enumerate(text.split("\f"), 1):
        for chunk in re.split(r"\n\s*\n", block):
            s = " ".join(chunk.split())
            if s:
                out.append((page, s))
    return out


def make_chunks(paras):
    return [{"id": i + 1, "page": p, "class": "body", "text": s}
            for i, (p, s) in enumerate(paras)]


def windows(chunks, target_words=2000, overlap=1):
    out, cur, wc = [], [], 0
    for i, c in enumerate(chunks):
        cur.append(i)
        wc += len(c["text"].split())
        if wc >= target_words:
            out.append(cur)
            cur = cur[-overlap:] if overlap else []
            wc = sum(len(chunks[j]["text"].split()) for j in cur)
    if cur:
        out.append(cur)
    return out


def section_def(i, win, chunks):
    pages = [chunks[j]["page"] for j in win]
    words = sum(len(chunks[j]["text"].split()) for j in win)
    return {
        "id": f"s{i:02d}",
        "label": f"Section {i} · pp. {min(pages)}–{max(pages)}",
        "pages": [min(pages), max(pages)],
        "words": words,
        "count": 0,
    }


def prefix_graph(g, i):
    p = f"s{i:02d}-"
    for e in g.get("entities", []):
        e["id"] = p + str(e["id"])
        e["section"] = f"s{i:02d}"
        for key in ("about_ids", "challenges_ids", "topic_ids"):
            e[key] = [p + str(x) for x in (e.get(key) or [])]
        if e.get("asserted_by_id"):
            e["asserted_by_id"] = p + str(e["asserted_by_id"])
    for r in g.get("relations", []):
        r["id"] = p + str(r.get("id"))
        r["source"] = p + str(r.get("source"))
        r["target"] = p + str(r.get("target"))
        r["section"] = f"s{i:02d}"
    return g


def merge_sections(section_graphs):
    entities, relations = [], []
    for g in section_graphs:
        entities.extend(g.get("entities", []))
        relations.extend(g.get("relations", []))
    return {
        "document": {"title": "", "document_type": "", "date": "", "summary": "",
                     "filer_ids": [], "author_ids": [], "recipient_ids": [],
                     "proceeding_ids": []},
        "entities": entities,
        "relations": relations,
    }


def attach_sections(normalized, section_defs):
    counts = {s["id"]: 0 for s in section_defs}
    for e in normalized["canonical_entities"]:
        secs = sorted({m.split("-")[0] for m in (e.get("member_ids") or [])
                       if re.match(r"^s\d+-", m)})
        e["sections"] = secs
        for s in secs:
            if s in counts:
                counts[s] += 1
    for s in section_defs:
        s["count"] = counts.get(s["id"], 0)
    return normalized


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")[:40]


def derive_lenses(nodes, dictionary, max_topics=16, max_entities=6):
    lenses = list(dictionary.get("lenses") or [])
    seen = {l["id"] for l in lenses}
    seen_terms = {tuple(sorted(t.lower() for t in l["terms"])) for l in lenses}

    def add(lid, label, terms):
        terms = [t for t in dict.fromkeys(terms) if t]
        key = tuple(sorted(t.lower() for t in terms))
        if not terms or lid in seen or key in seen_terms:
            return
        seen.add(lid)
        seen_terms.add(key)
        lenses.append({"id": lid, "label": label, "terms": terms})

    topics = sorted([n for n in nodes if n.get("type") == "Topic"],
                    key=lambda n: -n.get("degree", 0))
    for n in topics[:max_topics]:
        add("topic:" + slug(n["name"]), n["name"],
            [n["name"]] + list(n.get("aliases") or []))

    for typ in ("Technology", "Standard", "Metric", "Organization",
                "SpectrumBand", "Method"):
        group = sorted([n for n in nodes if n.get("type") == typ],
                       key=lambda n: -n.get("degree", 0))
        for n in group[:max_entities]:
            add("entity:" + slug(n["name"]), n["name"],
                [n["name"]] + list(n.get("aliases") or []))
    return lenses


def extract_one(i, win, chunks, meta, dictionary, args, out_dir):
    sec_path = out_dir / "sections" / f"section_{i:02d}.json"
    if args.reuse and sec_path.exists():
        return i, json.loads(sec_path.read_text())
    sec = section_def(i, win, chunks)
    sec_meta = dict(meta)
    sec_meta.update({
        "section": f"{sec['label']} ({sec['words']} words)",
        "target_entities": args.section_entities,
        "target_relations": args.section_relations,
    })
    sec_chunks = [chunks[j] for j in win]
    t0 = time.time()
    g, response = extract.freewheel_extract(
        sec_chunks, sec_meta, dictionary,
        temperature=args.temperature, thinking=True,
        thinking_token_budget=args.section_budget,
        max_tokens=args.section_max_tokens, timeout=3600)
    g = prefix_graph(g, i)
    sec_path.parent.mkdir(parents=True, exist_ok=True)
    sec_path.write_text(json.dumps(g, indent=2, ensure_ascii=False))
    (sec_path.parent / f"section_{i:02d}_raw.txt").write_text(
        response.get("content", ""))
    (sec_path.parent / f"section_{i:02d}_meta.json").write_text(json.dumps({
        "elapsed_seconds": round(time.time() - t0, 1),
        "usage": response.get("usage") or {},
        "content_chars": len(response.get("content") or ""),
        "reasoning_chars": len(response.get("reasoning") or ""),
        "entities": len(g.get("entities", [])),
        "relations": len(g.get("relations", [])),
    }, indent=2))
    return i, g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default="/mnt/data/_ECFS_/enrichment/25-110/noi.txt")
    ap.add_argument("--out-dir", default="/mnt/data/_ECFS_/sandbox/noi-25-110")
    ap.add_argument("--html", default="/home/eric/Desktop/ecfs-freewheel-noi-25-110.html")
    ap.add_argument("--target-words", type=int, default=2000)
    ap.add_argument("--overlap", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--temperature", type=float, default=0.2)
    ap.add_argument("--section-budget", type=int, default=30000)
    ap.add_argument("--section-max-tokens", type=int, default=40000)
    ap.add_argument("--norm-budget", type=int, default=60000)
    ap.add_argument("--norm-max-tokens", type=int, default=150000)
    ap.add_argument("--section-entities", default="15-35")
    ap.add_argument("--section-relations", default="20-50")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--skip-normalize", action="store_true")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    text = read_text(Path(args.text))
    paras = paragraphs(text)
    chunks = make_chunks(paras)
    wins = windows(chunks, target_words=args.target_words, overlap=args.overlap)
    section_defs = [section_def(i, w, chunks) for i, w in enumerate(wins, 1)]

    meta = {
        "sid": "FCC-25-20A1",
        "title": "Notice of Inquiry — Promoting PNT Technologies and Solutions (FCC 25-20)",
        "summary": "FCC Notice of Inquiry in WT Docket 25-110 on complementary "
                   "positioning, navigation, and timing technologies.",
        "filer": "Federal Communications Commission",
        "type": "NOI",
        "date": "2025-03-27",
        "dockets": "25-110",
        "n_chunks": len(chunks),
        "words": sum(len(c["text"].split()) for c in chunks),
    }
    print(f"[large] {len(chunks)} paragraphs, {meta['words']} words, "
          f"{len(wins)} sections of ~{args.target_words} words")
    for s in section_defs:
        print(f"  {s['id']}: {s['label']} · {s['words']} words")

    dictionary = extract.load_dictionary()
    results = {}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(extract_one, i, win, chunks, meta, dictionary,
                               args, out_dir): i
                   for i, win in enumerate(wins, 1)}
        for fut in as_completed(futures):
            i = futures[fut]
            _, g = fut.result()
            results[i] = g
            print(f"[section {i:02d}] {len(g.get('entities', []))} entities, "
                  f"{len(g.get('relations', []))} relations "
                  f"({time.time()-t0:.0f}s elapsed)")
    section_graphs = [results[i] for i in sorted(results)]
    merged = merge_sections(section_graphs)
    (out_dir / "merged_freewheel.json").write_text(
        json.dumps(merged, indent=2, ensure_ascii=False))
    print(f"[merge] {len(merged['entities'])} entities, "
          f"{len(merged['relations'])} relations")

    norm_path = out_dir / "normalized.json"
    if args.skip_normalize:
        normalized = extract.coerce_normalized({}, merged)
        print("[normalize] skipped; deterministic canonicalization")
    elif args.reuse and norm_path.exists():
        normalized = json.loads(norm_path.read_text())
        print(f"[normalize] reuse {norm_path}")
    else:
        print("[normalize] running labeling agent on merged graph …")
        try:
            normalized, response = extract.normalize_graph(
                merged, dictionary, thinking=True,
                thinking_token_budget=args.norm_budget,
                max_tokens=args.norm_max_tokens, timeout=3600)
            (out_dir / "normalized_raw.txt").write_text(response.get("content", ""))
            (out_dir / "normalized_meta.json").write_text(json.dumps({
                "usage": response.get("usage") or {},
                "content_chars": len(response.get("content") or ""),
                "reasoning_chars": len(response.get("reasoning") or ""),
            }, indent=2))
            print(f"[normalize] {len(normalized['canonical_entities'])} canonical "
                  f"entities, {len(normalized['canonical_relations'])} relations, "
                  f"{len(normalized['new_types'])} new types")
        except Exception as exc:  # noqa: BLE001
            print(f"[normalize] LLM normalizer failed ({exc}); falling back")
            normalized = extract.coerce_normalized({}, merged)
        norm_path.write_text(json.dumps(normalized, indent=2, ensure_ascii=False))

    normalized = attach_sections(normalized, section_defs)
    # Attach filer/proceeding anchors by canonical name.
    name_to_id = {(e.get("name") or "").lower(): e["id"]
                  for e in normalized["canonical_entities"]}
    fcc = name_to_id.get("federal communications commission")
    docket = next((e["id"] for e in normalized["canonical_entities"]
                   if "25-110" in (e.get("name") or "")), None)
    normalized["document"] = {
        "title": meta["title"], "document_type": "NOI", "date": meta["date"],
        "summary": meta["summary"],
        "filer_ids": [fcc] if fcc else [],
        "author_ids": [], "recipient_ids": [],
        "proceeding_ids": [docket] if docket else [],
    }

    g = graph.build_graph(normalized, merged, dictionary, meta, {})
    g["sections"] = section_defs
    g["lenses"] = derive_lenses(g["nodes"], dictionary)
    g["meta"]["strategy"] = (f"sectioned map-reduce: {len(wins)} windows of "
                             f"~{args.target_words} words")
    (out_dir / "graph.json").write_text(json.dumps(g, indent=2, ensure_ascii=False))
    html.render_html(g, args.html)

    s = g["stats"]
    print("\n=== NOI result ===")
    print(f"entities {s['n_nodes']} · relations {s['n_edges']} · "
          f"claims {s['n_claims']} · assumptions {s['n_assumptions']} · "
          f"topics {s['n_topics']} · types {s['n_types']} · "
          f"lenses {len(g['lenses'])}")
    print(f"JSON {out_dir}")
    print(f"HTML {args.html}")


if __name__ == "__main__":
    main()
