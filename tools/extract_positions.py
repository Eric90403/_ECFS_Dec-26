#!/usr/bin/env python3
"""Extract per-filing positions, recommendations, and arguments on the issue spine.

Resumable. Candidate chunks are selected by vector similarity (Qdrant) per
issue; the LLM extracts strict JSON; every quote is validated against the
 cited candidate text. Run with the embed venv (qdrant-client):
    /mnt/data/embed/venv/bin/python tools/extract_positions.py 25-110 --limit 20
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import chat, parse_json, embed
from lib.extract_schema import (ARG_TYPES, EXTRACTOR_VERSION,
                                validate_extraction, validate_position)
from lib.candidates import top_k, merge_candidates, cosine

S2P = ("Instruct: Given a web search query, retrieve relevant passages that "
       "answer the query.\nQuery: ")
EXTRACT_PROMPT = """You are extracting structured positions from an FCC filing.
Issues (id: name — description):
{issues}

Filing excerpts (each has chunk_id and page):
{chunks}

Return ONLY JSON:
{{"positions":[{{"issue_id":"...","stance":"support|oppose|mixed|conditional|neutral|unclear","recommendation":"... or null","arguments":[{{"arg_type":"...","claim":"...","quote":"...","page":N,"chunk_id":N}}],"quotes":[{{"quote":"...","page":N,"chunk_id":N}}],"confidence":0.0}}]}}
Rules:
- Only include issues the filing actually addresses.
- stance is the filing's stance toward the issue.
- recommendation = the specific action the filing asks the FCC to take, or null.
- arguments: claim = the reason; quote = verbatim text from the excerpts;
  page/chunk_id must match the excerpt.
- arg_type one of: {arg_types}.
- confidence 0..1.
- Quotes must be exact contiguous text from ONE excerpt: do not omit or add
  words, do not combine columns, and do not paraphrase. If a long quote is not
  exact, use a shorter exact phrase. Every argument needs an exact quote.
"""


def build_prompt(issues, candidates):
    issue_block = "\n".join(
        f"- {issue['issue_id']}: {issue['name']} — {issue.get('description', '')}"
        for issue in issues)
    chunk_block = "\n\n".join(
        f"[chunk_id={chunk['id']} page={chunk['page']}]\n{chunk['text']}"
        for chunk in candidates)
    return EXTRACT_PROMPT.format(issues=issue_block, chunks=chunk_block,
                                 arg_types=", ".join(ARG_TYPES))


def build_extraction(obj, sid, docket, candidates, issue_ids):
    """Attach metadata + validate. Returns (extraction, errors)."""
    source = "\n".join(chunk["text"] for chunk in candidates)
    extraction = dict(obj)
    extraction["submission_id"] = sid
    extraction["docket"] = docket
    extraction["extractor"] = config.LLM_MODEL
    extraction["extractor_version"] = EXTRACTOR_VERSION
    extraction["extracted_at"] = time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    errors = validate_extraction(extraction, issue_ids, source, candidates)
    extraction["validation_errors"] = errors
    extraction["valid_position_indices"] = [
        index for index, position in enumerate(extraction.get("positions", []))
        if not validate_position(position, issue_ids, source, candidates)]
    return extraction, errors


def load_state(path):
    if not path.exists():
        return {"done": []}
    try:
        return json.loads(path.read_text())
    except Exception:
        return {"done": []}


def save_state(path, state):
    path.write_text(json.dumps(state))


def repair_prompt(prompt, obj, errors):
    return (prompt + "\n\nYour previous response failed validation. "
            "Return corrected JSON only.\nValidation errors:\n- " +
            "\n- ".join(errors[:40]) +
            "\nPrevious JSON:\n" + json.dumps(obj)[:30000] +
            "\nFix every error by using exact contiguous quotes from one "
            "excerpt and matching page/chunk_id. Remove any argument or quote "
            "you cannot ground exactly; do not paraphrase.")


def scroll_filing_vectors(client, collection, sid):
    """Return [{id, vector, page, text}] for one filing from Qdrant."""
    from qdrant_client.models import Filter, FieldCondition, MatchValue
    query_filter = Filter(must=[
        FieldCondition(key="doc_id", match=MatchValue(value=sid))])
    output = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection, scroll_filter=query_filter, limit=256, offset=offset,
            with_payload=True, with_vectors=True)
        for point in points:
            output.append({"id": point.id, "vector": point.vector,
                           "page": point.payload.get("page"),
                           "text": point.payload.get("text", "")})
        if offset is None:
            return output


def issue_query_vectors(issues, cache_path):
    if cache_path.exists():
        return json.loads(cache_path.read_text())
    vectors = {}
    texts = [S2P + issue["name"] + " " + issue.get("description", "")
             for issue in issues]
    for issue, vector in zip(issues, embed(texts)):
        vectors[issue["issue_id"]] = vector
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(vectors))
    return vectors


def select_candidates(issues, issue_vectors, filing_chunks, k, cap):
    per_issue = {}
    for issue in issues:
        issue_id = issue["issue_id"]
        per_issue[issue_id] = top_k(
            issue_vectors[issue_id], filing_chunks, k)
    return per_issue, merge_candidates(per_issue, cap)


def manifest_sids(path):
    sids = set()
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        if row.get("status") == "ok":
            sids.add(row["sid"])
    return sorted(sids)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docket", nargs="?", default="25-110")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--cap", type=int, default=40)
    parser.add_argument("--sid", default=None)
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--max-tokens", type=int, default=16384)
    return parser.parse_args(argv)


def main(argv=None):
    from qdrant_client import QdrantClient

    args = parse_args(argv)
    out = config.ENRICH_ROOT / args.docket
    extraction_dir = out / "extractions"
    extraction_dir.mkdir(parents=True, exist_ok=True)
    issues = json.loads((out / "issues.json").read_text())
    issue_ids = {issue["issue_id"] for issue in issues}
    collection = config.docket_collection(args.docket)
    issue_vectors = issue_query_vectors(issues, out / "issue_vectors.json")

    manifest = config.RAW_ROOT / "ecfs-filing-text" / args.docket / "manifest.jsonl"
    sids = manifest_sids(manifest)
    if args.sid:
        sids = [sid for sid in sids if sid == args.sid]
    state_path = out / ".extract_state.json"
    state = {"done": []} if args.fresh else load_state(state_path)
    done = set(state.get("done", []))
    if args.sid:
        todo = sids
    else:
        todo = [sid for sid in sids if sid not in done]
    if args.limit:
        todo = todo[:args.limit]
    print(f"{args.docket}: {len(todo)} filings to extract "
          f"({len(done)} done)", flush=True)

    client = QdrantClient(url=config.QDRANT_URL, timeout=120)
    for number, sid in enumerate(todo, 1):
        filing_chunks = scroll_filing_vectors(client, collection, sid)
        if not filing_chunks:
            print(f"  [{number}/{len(todo)}] {sid}: no chunks, skip", flush=True)
            done.add(sid)
            save_state(state_path, {"done": sorted(done)})
            continue
        per_issue, candidates = select_candidates(
            issues, issue_vectors, filing_chunks, args.k, args.cap)
        prompt = build_prompt(issues, candidates)
        response = chat([
            {"role": "system",
             "content": "You extract structured regulatory positions."},
            {"role": "user", "content": prompt}],
            max_tokens=args.max_tokens, thinking=True)
        try:
            obj = parse_json(response["content"])
        except Exception as exc:
            obj = {"positions": [], "parse_error": str(exc)}
        extraction, errors = build_extraction(
            obj, sid, args.docket, candidates, issue_ids)
        if errors:
            initial_errors = list(errors)
            try:
                repaired_response = chat([
                    {"role": "system",
                     "content": "You correct structured regulatory extractions."},
                    {"role": "user",
                     "content": repair_prompt(prompt, obj, errors)}],
                    max_tokens=args.max_tokens, thinking=True)
                repaired_obj = parse_json(repaired_response["content"])
                repaired, repaired_errors = build_extraction(
                    repaired_obj, sid, args.docket, candidates, issue_ids)
                repair_info = {"attempted": True,
                               "initial_errors": initial_errors,
                               "repaired_errors": repaired_errors}
                if len(repaired_errors) < len(errors):
                    extraction, errors = repaired, repaired_errors
                extraction["repair"] = repair_info
            except Exception as exc:
                extraction["repair"] = {"attempted": True,
                                        "initial_errors": initial_errors,
                                        "error": str(exc)}
        extraction["candidates"] = [
            {"issue_id": issue_id, "chunk_id": chunk["id"],
             "score": round(float(cosine(issue_vectors[issue_id],
                                          chunk["vector"])), 4)}
            for issue_id, chunks in per_issue.items() for chunk in chunks]
        (extraction_dir / f"{sid}.json").write_text(json.dumps(extraction, indent=1))
        done.add(sid)
        save_state(state_path, {"done": sorted(done)})
        print(f"  [{number}/{len(todo)}] {sid}: "
              f"{len(extraction.get('positions', []))} positions, "
              f"{len(errors)} errors", flush=True)
    print("EXTRACT_DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())