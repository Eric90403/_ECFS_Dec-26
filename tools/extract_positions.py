#!/usr/bin/env python3
"""Extract per-filing positions, recommendations, and arguments on the issue spine.

Resumable. Candidate chunks are selected by vector similarity (Qdrant) per
issue; the LLM extracts strict JSON; every quote is validated against the
cited candidate text. Run with the unified project venv:
    venv/bin/python tools/extract_positions.py 25-110 --limit 20
"""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import chat, parse_json, embed
from lib.extract_schema import (ARG_TYPES, EXTRACTOR_VERSION,
                                normalize_extraction_spans,
                                validate_extraction, validate_position)
from lib.windowed import merge_extractions, window_chunks
from lib.candidates import top_k, merge_candidates, cosine
from lib.manifest import load_ok_manifest_rows

S2P = ("Instruct: Given a web search query, retrieve relevant passages that "
       "answer the query.\nQuery: ")
EXTRACT_PROMPT = """You extract ARGUMENTS as verbatim quote spans from an FCC filing.
Issues (id: name — description):
{issues}

Filing excerpts (each has chunk_id and page):
{chunks}

Return ONLY JSON:
{{"positions":[{{"issue_id":"...","stance":"support|oppose|mixed|conditional|neutral|unclear","recommendation":{{"quote":"...","page":N,"chunk_id":N}},"arguments":[{{"arg_type":"...","claim_span":{{"quote":"...","page":N,"chunk_id":N}},"evidence_spans":[{{"quote":"...","page":N,"chunk_id":N}}]}}]}}]}}
Rules:
- Include EVERY issue the filing addresses — a filing this size typically
  addresses several issues, sometimes from multiple angles.
- stance is the filing's stance toward the issue.
- A position may have ZERO arguments. If the filing clearly takes a stance
  on an issue, emit the position even when no claim sentence is available
  in the excerpts; attach whatever spans you can ground, or none. Never
  drop a position to avoid an imperfect span.
- Every argument has TWO parts, both verbatim spans:
  * claim_span = the filer's sentence that STATES the argument — the
    conclusion, evaluation, warning, comparison, or urged action
    ("would jeopardize", "is insufficient", "is 50 times greater than",
    "the study shows", "we urge"). A comparative or evaluative finding
    asserted by the filer IS a claim. Raw measurement with no asserted
    significance is evidence, not a claim.
  * evidence_spans = 0..N sentences of grounds supporting the claim
    (measurements, standards, test results, citations). Optional.
- Span rules for every span: exact contiguous text from ONE excerpt,
  starting at a sentence or line start and ending at a sentence or line end.
  Do NOT paraphrase, summarize, or add reasoning of your own — no text
  outside the spans is stored. Never emit an argument without a claim_span.
- recommendation = the filer's own words for the specific action they ask
  the FCC to take, quoted verbatim under the same span rules, or null.
- arg_type one of: {arg_types}.
- assumption_challenged = the argument denies the reliability or certainty
  of a premise, projection, or assumption in the record or in another
  party's reasoning (an undercut); use it instead of interference or
  disputed_information when the claim_span targets the assumption, not the
  fact.
- recommendation = the argument itself proposes a specific action, showing,
  or procedure for the Commission (a constructive proposal); use it only
  when the claim_span names an action to take, not when it supports some
  ask.
- A filing that addresses an issue almost always contains at least one
  sentence asserting a point about it. Search ALL excerpts before returning
  no positions for an issue the filing clearly addresses.
- If you cannot find a verbatim sentence stating the argument's point, do
  not invent one — omit that argument.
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


def normalize_extraction_obj(obj):
    """Accept a bare position or list of positions from a sloppy LLM response."""
    if isinstance(obj, list):
        return {"positions": obj}
    if isinstance(obj, dict) and "positions" not in obj and any(
            key in obj for key in ("issue_id", "stance", "arguments")):
        return {"positions": [obj]}
    if not isinstance(obj, dict):
        return {"positions": [], "parse_error": "response is not a JSON object"}
    return obj


def build_extraction(obj, sid, docket, candidates, issue_ids):
    """Attach metadata + validate. Returns (extraction, errors)."""
    obj = normalize_extraction_obj(obj)
    obj = normalize_extraction_spans(obj, candidates)
    source = "\n".join(chunk["text"] for chunk in candidates)
    extraction = dict(obj)
    extraction["submission_id"] = sid
    extraction["docket"] = docket
    extraction["extractor"] = config.LLM_LABEL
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
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(path)


def _write_json_atomic(path: Path, obj) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(path)


def repair_prompt(prompt, obj, errors):
    return (prompt + "\n\nYour previous response failed validation. "
            "Return corrected JSON only.\nValidation errors:\n- " +
            "\n- ".join(errors[:40]) +
            "\nPrevious JSON:\n" + json.dumps(obj)[:30000] +
            "\nKeep EVERY valid position from your previous JSON intact "
            "(do NOT drop issues that had no errors). Fix every error above "
            "with exact contiguous spans from one excerpt, matching "
            "page/chunk_id, starting and ending at sentence or line "
            "boundaries. Every argument needs a claim_span stating the "
            "argument's point. Remove only an individual argument or span you "
            "cannot ground exactly; do not paraphrase.")


def _merge_repaired_positions(initial, repaired, sid, docket, candidates, issue_ids):
    """Preserve already-valid positions from `initial` if `repaired` lazily dropped their issue_ids."""
    rep_positions = list(repaired.get("positions") or [])
    rep_valid_issues = {
        rep_positions[i].get("issue_id")
        for i in (repaired.get("valid_position_indices") or [])
        if 0 <= i < len(rep_positions)
    }
    init_positions = initial.get("positions") or []
    preserved = []
    for idx in initial.get("valid_position_indices") or []:
        if 0 <= idx < len(init_positions):
            pos = init_positions[idx]
            iid = pos.get("issue_id")
            if iid and iid not in rep_valid_issues:
                preserved.append(pos)
                rep_valid_issues.add(iid)
    if not preserved:
        return repaired, repaired.get("validation_errors", []), 0
    merged, merged_errors = build_extraction(
        {"positions": rep_positions + preserved},
        sid,
        docket,
        candidates,
        issue_ids,
    )
    return merged, merged_errors, len(preserved)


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
    """D64: filings at or under the cap (default 100) pass ALL chunks to the
    model — vector pre-selection dropped 62% of the NTIA letter before the
    prompt ever ran. Longer filings keep round-robin top-k per issue."""
    per_issue = {}
    for issue in issues:
        issue_id = issue["issue_id"]
        per_issue[issue_id] = top_k(
            issue_vectors[issue_id], filing_chunks, k)
    if cap > 0 and len(filing_chunks) <= cap:
        return per_issue, sorted(filing_chunks, key=lambda chunk: chunk["id"])
    return per_issue, merge_candidates(per_issue, cap)


def manifest_sids(path):
    return sorted({str(row["sid"]) for row in load_ok_manifest_rows(path)})


def _parse_complete_json(response: dict):
    """Parse JSON from a chat() response, rejecting length-truncated outputs."""
    if response.get("finish_reason") == "length":
        raise ValueError("truncated completion (finish_reason='length')")
    return parse_json(response.get("content") or "")


def extract_json(prompt, max_tokens, *, system=None, reasoning_effort=None):
    """Extraction with truncation-aware budget escalation + parse fallback.

    Never accepts a finish_reason='length' response (which would silently drop
    tail positions). On length truncation, retries once at double the token
    budget (up to 131,072) at the same reasoning effort before stepping down
    reasoning effort on the fallback call. Returns (obj, fell_back).
    """
    system = system or "You extract structured regulatory positions."
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt}]
    effort = (None if not reasoning_effort or
              str(reasoning_effort).lower() in {"off", "none", "false", "0"}
              else str(reasoning_effort).lower())
    primary_thinking = effort is not None
    token_budget = max_tokens

    for attempt in range(2):
        response = chat(messages, max_tokens=token_budget,
                        thinking=primary_thinking,
                        reasoning_effort=effort)
        try:
            return _parse_complete_json(response), False
        except Exception:
            if response.get("finish_reason") == "length" and attempt == 0:
                next_budget = min(token_budget * 2, 131_072)
                if next_budget > token_budget:
                    token_budget = next_budget
                    continue
            break

    # Fallback: step down effort explicitly ("low" if primary was high/max/xhigh;
    # otherwise toggle thinking) with at least the expanded token budget.
    fallback_effort = "low" if effort in {"high", "max", "xhigh", "medium"} else None
    fallback_budget = max(token_budget, 65_536) if response.get("finish_reason") == "length" else token_budget
    response = chat(messages, max_tokens=fallback_budget,
                    thinking=(fallback_effort is not None) if fallback_effort else (not primary_thinking),
                    reasoning_effort=fallback_effort)
    return _parse_complete_json(response), True


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docket", nargs="?", default="25-110")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--cap", type=int, default=100)
    parser.add_argument("--sid", default=None)
    parser.add_argument("--sids-file", type=Path, default=None,
                        help="JSON {sids:[...]} or newline list of sids to "
                             "process (instead of the full manifest)")
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--max-tokens", type=int, default=65536)
    parser.add_argument("--reasoning-effort", default="high",
                        help="default high; allowed low/high/max; "
                             "'off'/'none' for the no-thinking path")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="alternate extractions/state dir (A/B runs); "
                             "issues/vectors still read from the docket dir")
    parser.add_argument("--shard", type=int, nargs=2, default=None,
                        metavar=("I", "N"),
                        help="process shard I of N (0-based) of the sid list; "
                             "separate state file per shard")
    parser.add_argument("--cached-vectors-only", action="store_true",
                        help="never call the embedding endpoint; require the "
                             "docket dir's cached issue_vectors.json")
    parser.add_argument("--window-chars", type=int, default=20000,
                        help="char budget per extraction window (D68)")
    parser.add_argument("--window-overlap", type=int, default=2,
                        help="chunks repeated across adjacent windows")
    parser.add_argument("--window-threshold", type=int, default=50,
                        help="window filings with more than N chunks; "
                             "0 disables windowing")
    parser.add_argument("--window-concurrency", type=int, default=6,
                        help="windows extracted in parallel within a "
                             "filing (keep total requests <= endpoint cap)")
    parser.add_argument("--workers", type=int, default=1,
                        help="concurrent filing-level worker threads pulling "
                             "from a shared queue (feeds vLLM continuous batching)")
    parser.add_argument("--max-inflight", type=int, default=0,
                        help="global cap on concurrent LLM HTTP calls across "
                             "filings and windows (0 -> max(workers, window_concurrency))")
    return parser.parse_args(argv)


def extract_chunks(sid, docket, issues, issue_vectors, filing_chunks, args,
                   *, inflight=None):
    """Extract one chunk set (whole filing or one window)."""
    issue_ids = {issue["issue_id"] for issue in issues}
    per_issue, candidates = select_candidates(
        issues, issue_vectors, filing_chunks, args.k, args.cap)
    prompt = build_prompt(issues, candidates)
    guard = inflight if inflight is not None else contextlib.nullcontext()
    try:
        with guard:
            obj, fell_back = extract_json(
                prompt, args.max_tokens,
                reasoning_effort=args.reasoning_effort)
    except Exception as exc:
        obj = {"positions": [], "parse_error": str(exc)}
        fell_back = False
    extraction, errors = build_extraction(
        obj, sid, docket, candidates, issue_ids)
    if fell_back:
        extraction["extraction_retry"] = (
            "no-thinking" if args.reasoning_effort else "thinking")
    if isinstance(obj, dict) and obj.get("parse_error"):
        errors = list(errors) + [f"parse_error: {obj['parse_error']}"]
        extraction["validation_errors"] = errors
        extraction["valid_position_indices"] = []
    if errors:
        initial_errors = list(errors)
        try:
            with guard:
                repaired_obj, repair_fell_back = extract_json(
                    repair_prompt(prompt, obj, errors), args.max_tokens,
                    system="You correct structured regulatory extractions.",
                    reasoning_effort=args.reasoning_effort)
            repaired, repaired_errors = build_extraction(
                repaired_obj, sid, docket, candidates, issue_ids)
            merged, merged_errors, preserved_count = _merge_repaired_positions(
                extraction, repaired, sid, docket, candidates, issue_ids
            )
            repair_info = {"attempted": True,
                           "initial_errors": initial_errors,
                           "repaired_errors": merged_errors,
                           "preserved_initial_valid": preserved_count,
                           "no_thinking": repair_fell_back}
            old_score = (len(extraction.get("valid_position_indices") or []), -len(errors))
            new_score = (len(merged.get("valid_position_indices") or []), -len(merged_errors))
            if new_score > old_score:
                extraction, errors = merged, merged_errors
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
    return extraction


def main(argv=None):
    from qdrant_client import QdrantClient

    args = parse_args(argv)
    out = config.ENRICH_ROOT / args.docket
    run_dir = args.out_dir or out
    extraction_dir = run_dir / "extractions"
    extraction_dir.mkdir(parents=True, exist_ok=True)
    issues = json.loads((out / "issues.json").read_text())
    issue_ids = {issue["issue_id"] for issue in issues}
    collection = config.docket_collection(args.docket)
    if args.cached_vectors_only:
        cache_path = out / "issue_vectors.json"
        if not cache_path.exists():
            raise SystemExit(
                f"missing {cache_path}; refusing to call the embedding endpoint")
        issue_vectors = json.loads(cache_path.read_text())
    else:
        issue_vectors = issue_query_vectors(issues, out / "issue_vectors.json")

    manifest = config.RAW_ROOT / "ecfs-filing-text" / args.docket / "manifest.jsonl"
    if args.sids_file:
        raw = args.sids_file.read_text()
        if args.sids_file.suffix == ".json":
            data = json.loads(raw)
            sids = sorted(data["sids"] if isinstance(data, dict) else data)
        else:
            sids = sorted(line.strip() for line in raw.splitlines()
                          if line.strip())
    else:
        sids = manifest_sids(manifest)
    if args.sid:
        sids = [sid for sid in sids if sid == args.sid]
    state_path = run_dir / (
        f".extract_state.shard{args.shard[0]}.json" if args.shard
        else ".extract_state.json")
    state = {"done": []} if args.fresh else load_state(state_path)
    done = set(state.get("done", []))
    windows_done = set(state.get("windows_done", []))

    state_lock = threading.Lock()
    progress = {"completed": 0}

    def save():
        save_state(state_path, {"done": sorted(done),
                                "windows_done": sorted(windows_done)})

    if args.sid:
        todo = sids
    else:
        todo = [sid for sid in sids if sid not in done]
    if args.limit:
        todo = todo[:args.limit]
    if args.shard:
        shard_i, shard_n = args.shard
        if shard_n < 1 or not 0 <= shard_i < shard_n:
            raise SystemExit("--shard requires 0 <= I < N")
        todo = todo[shard_i::shard_n]
    workers = max(1, int(args.workers))
    max_inflight = (int(args.max_inflight) if args.max_inflight > 0
                    else max(workers, max(1, int(args.window_concurrency))))
    inflight = threading.BoundedSemaphore(max_inflight)
    print(f"{args.docket}: {len(todo)} filings to extract "
          f"({len(done)} done) | workers={workers} max_inflight={max_inflight}"
          + (f" shard {args.shard[0]}/{args.shard[1]}" if args.shard else ""),
          flush=True)

    tls = threading.local()

    def get_client():
        c = getattr(tls, "client", None)
        if c is None:
            c = QdrantClient(url=config.QDRANT_URL, timeout=120)
            tls.client = c
        return c

    def process_one(sid):
        filing_chunks = scroll_filing_vectors(get_client(), collection, sid)
        if not filing_chunks:
            with state_lock:
                done.add(sid)
                save()
                progress["completed"] += 1
                num = progress["completed"]
            print(f"  [{num}/{len(todo)}] {sid}: no chunks, skip", flush=True)
            return
        filing_chunks.sort(key=lambda chunk: (chunk.get("page") or 0,
                                              chunk["id"]))
        windowed = (args.window_threshold > 0 and
                    len(filing_chunks) > args.window_threshold)
        if not windowed:
            extraction = extract_chunks(sid, args.docket, issues,
                                        issue_vectors, filing_chunks, args,
                                        inflight=inflight)
            _write_json_atomic(extraction_dir / f"{sid}.json", extraction)
            with state_lock:
                done.add(sid)
                save()
                progress["completed"] += 1
                num = progress["completed"]
            print(f"  [{num}/{len(todo)}] {sid}: "
                  f"{len(extraction.get('positions', []))} positions, "
                  f"{len(extraction.get('validation_errors', []))} errors",
                  flush=True)
            return

        windows = window_chunks(filing_chunks, args.window_chars,
                                args.window_overlap)
        window_dir = extraction_dir / sid
        window_dir.mkdir(parents=True, exist_ok=True)
        with state_lock:
            pending = [(index, window) for index, window in enumerate(windows)
                       if f"{sid}#{index}:{args.window_chars}:"
                       f"{args.window_overlap}" not in windows_done]
        if args.window_concurrency > 1 and len(pending) > 1:
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=args.window_concurrency) as wpool:
                futures = {
                    wpool.submit(extract_chunks, sid, args.docket, issues,
                                 issue_vectors, window, args,
                                 inflight=inflight): index
                    for index, window in pending}
                for future in concurrent.futures.as_completed(futures):
                    index = futures[future]
                    extraction = future.result()
                    extraction["window_index"] = index
                    _write_json_atomic(window_dir / f"w{index:03d}.json", extraction)
                    with state_lock:
                        windows_done.add(
                            f"{sid}#{index}:{args.window_chars}:"
                            f"{args.window_overlap}")
                        save()
        else:
            for index, window in pending:
                extraction = extract_chunks(sid, args.docket, issues,
                                            issue_vectors, window, args,
                                            inflight=inflight)
                extraction["window_index"] = index
                _write_json_atomic(window_dir / f"w{index:03d}.json", extraction)
                with state_lock:
                    windows_done.add(
                        f"{sid}#{index}:{args.window_chars}:"
                        f"{args.window_overlap}")
                    save()
        window_extractions = [
            json.loads((window_dir / f"w{index:03d}.json").read_text())
            for index in range(len(windows))
            if (window_dir / f"w{index:03d}.json").exists()]
        merged = merge_extractions(window_extractions, sid, args.docket,
                                   filing_chunks, issues)
        _write_json_atomic(extraction_dir / f"{sid}.json", merged)
        with state_lock:
            done.add(sid)
            save()
            progress["completed"] += 1
            num = progress["completed"]
        print(f"  [{num}/{len(todo)}] {sid}: "
              f"{len(merged.get('positions', []))} positions from "
              f"{len(windows)} windows, "
              f"{len(merged.get('validation_errors', []))} errors",
              flush=True)

    if workers > 1 and len(todo) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(process_one, sid) for sid in todo]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()
    else:
        for sid in todo:
            process_one(sid)
    print("EXTRACT_DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())