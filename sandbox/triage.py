"""Triage how a NOI/NPRM's individual requests for comment coagulate around
the higher-order issue spine.

Pipeline:
  1. parse numbered body paragraphs (filter subsection headings)
  2. extract requests for comment/questions per paragraph window (LLM)
  3. embed requests + issue-spine definitions, map top-k with a paragraph prior
  4. aggregate: per-issue counts, multi-issue, orphans, co-occurrence, types
  5. write triage.json (HTML is built separately)

No Neo4j writes; this is an analysis sandbox.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.llm import chat, embed, parse_json  # noqa: E402
from sandbox import extract  # noqa: E402

NOI = Path("/mnt/data/_ECFS_/enrichment/25-110/noi.txt")
ISSUES = Path("/mnt/data/_ECFS_/enrichment/25-110/issues.json")
OUT = Path("/mnt/data/_ECFS_/sandbox/triage-25-110")


# --------------------------------------------------------------------------- #
# paragraphs
# --------------------------------------------------------------------------- #
def parse_paragraphs(text: str):
    lines = text.splitlines()
    cands, cur_no, cur = [], None, []
    for line in lines:
        m = re.match(r"^\s*(\d{1,3})\.\s+(.*)$", line)
        if m and 1 <= int(m.group(1)) <= 500:
            if cur_no is not None:
                cands.append((cur_no, " ".join(" ".join(cur).split())))
            cur_no = int(m.group(1))
            cur = [m.group(2)]
        elif cur_no is not None:
            cur.append(line)
    if cur_no is not None:
        cands.append((cur_no, " ".join(" ".join(cur).split())))
    # drop subsection headings (short) and keep the longest duplicate
    best = {}
    for n, s in cands:
        if len(s.split()) < 15:
            continue
        if n not in best or len(s) > len(best[n]):
            best[n] = s
    return [{"para": n, "text": best[n]} for n in sorted(best)]


def make_windows(paras, target_words=2000):
    out, cur, wc = [], [], 0
    for p in paras:
        cur.append(p)
        wc += len(p["text"].split())
        if wc >= target_words:
            out.append(cur)
            cur, wc = [], 0
    if cur:
        out.append(cur)
    return out


# --------------------------------------------------------------------------- #
# request extraction
# --------------------------------------------------------------------------- #
ASK_CUE = re.compile(
    r"\b(seek|seeks|seeking|invite|invites|inviting|ask|asks|request|requests)\b"
    r"[^.]{0,90}\b(comment|comments|information|input|view|views|data)\b",
    re.I)


def has_ask_cue(text: str) -> bool:
    return bool(ASK_CUE.search(text or "")) or "?" in (text or "")
EXTRACT_SYSTEM = """You extract requests for comment and questions from FCC
notices. Return only JSON. Ground every request in an exact verbatim quote from
one numbered paragraph. Do not invent requests."""

EXTRACT_USER = """Below are numbered paragraphs from an FCC Notice of Inquiry
(NOI). Extract every distinct request for comment, question, or invitation for
input.

Include:
- "We seek comment on ...", "We seek information on ...", "We invite comment ...",
  "We ask commenters ...", "The Commission seeks comment ..."
- every question ending in "?"
- requests for data, studies, examples, or information
- proposed policy/rule questions ("whether we should ...")
- tentative conclusions and proposed rules/actions (use modality propose_rule or
  propose_action; put the proposal in text)

Exclude:
- citations, headings, footnotes, and procedural boilerplate
- rhetorical questions in purely background text with no request

Return JSON:
{{"requests":[
  {{"para": 16,
    "quote": "exact contiguous verbatim text from that paragraph",
    "text": "concise normalized ask",
    "modality": "seek_comment|seek_information|invite_comment|ask|request_data|propose_rule|propose_action|other",
    "question_type": "definition|scope|technical|economic|security|public_safety|legal|procedural|implementation|other",
    "topics": ["short topic terms"],
    "explicit": true}}
]}}

Rules:
- The quote must be exact contiguous text from the paragraph.
- One request per distinct ask. If a sentence asks several things, split it.
- Target 8-20 requests per 2,000 words. Be thorough.
- Do not map requests to issue numbers; just extract them.

Paragraphs:
{blocks}
"""


def extract_requests(paras, *, reuse=False, out_dir=OUT, workers=4,
                     budget=15000, max_tokens=40000):
    wins = make_windows(paras)
    out_dir = Path(out_dir)
    (out_dir / "requests").mkdir(parents=True, exist_ok=True)

    def one(i, win):
        path = out_dir / "requests" / f"window_{i:02d}.json"
        if reuse and path.exists():
            return i, json.loads(path.read_text())
        blocks = "\n\n".join(f"[para={p['para']}]\n{p['text']}" for p in win)
        obj, response = extract._call_json(
            EXTRACT_SYSTEM, EXTRACT_USER.format(blocks=blocks),
            max_tokens=max_tokens, temperature=0.0, thinking=True,
            thinking_token_budget=budget, timeout=3600,
            required=("requests",))
        reqs = obj.get("requests") or []
        path.write_text(json.dumps(reqs, indent=2, ensure_ascii=False))
        (path.parent / f"window_{i:02d}_meta.json").write_text(json.dumps({
            "usage": response.get("usage") or {},
            "content_chars": len(response.get("content") or ""),
            "reasoning_chars": len(response.get("reasoning") or ""),
            "requests": len(reqs),
        }, indent=2))
        return i, reqs

    results = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, i, w): i for i, w in enumerate(wins, 1)}
        for fut in as_completed(futures):
            i = futures[fut]
            _, reqs = fut.result()
            results[i] = reqs
            print(f"[extract] window {i:02d}: {len(reqs)} requests")
    merged = []
    for i in sorted(results):
        merged.extend(results[i])
    return merged


def sweep_requests(paras, requests, *, reuse=False, out_dir=OUT, workers=4,
                   budget=15000, max_tokens=40000):
    covered = {r.get("para") for r in requests}
    missed = [p for p in paras if p["para"] not in covered and has_ask_cue(p["text"])]
    if not missed:
        print("[sweep] no uncovered ask-cue paragraphs")
        return []
    print(f"[sweep] {len(missed)} uncovered ask-cue paragraphs")
    wins = make_windows(missed)
    out_dir = Path(out_dir)
    (out_dir / "sweep").mkdir(parents=True, exist_ok=True)

    def one(i, win):
        path = out_dir / "sweep" / f"sweep_{i:02d}.json"
        if reuse and path.exists():
            return i, json.loads(path.read_text())
        blocks = "\n\n".join(f"[para={p['para']}]\n{p['text']}" for p in win)
        prefix = ("These paragraphs were missed in the first extraction pass. "
                  "Extract every distinct request for comment, question, proposed "
                  "rule, or invitation for input, including asks inside regulatory "
                  "impact / small-entity / procedural sections.\n\n")
        obj, response = extract._call_json(
            EXTRACT_SYSTEM, prefix + EXTRACT_USER.format(blocks=blocks),
            max_tokens=max_tokens, temperature=0.0, thinking=True,
            thinking_token_budget=budget, timeout=3600,
            required=("requests",))
        reqs = obj.get("requests") or []
        path.write_text(json.dumps(reqs, indent=2, ensure_ascii=False))
        return i, reqs

    results = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, i, w): i for i, w in enumerate(wins, 1)}
        for fut in as_completed(futures):
            i = futures[fut]
            _, reqs = fut.result()
            results[i] = reqs
            print(f"[sweep] window {i:02d}: {len(reqs)} requests")
    out = []
    for i in sorted(results):
        out.extend(results[i])
    return out


def clean_requests(reqs, paras):
    para_text = {p["para"]: p["text"] for p in paras}
    norm = lambda s: re.sub(r"\s+", " ", (s or "")).strip()
    seen = set()
    out = []
    for r in reqs:
        quote = norm(r.get("quote"))
        text = norm(r.get("text"))
        if not quote or not text:
            continue
        # locate/correct the paragraph by quote
        para = r.get("para")
        found = None
        for n, t in para_text.items():
            if quote and norm(quote)[:80] in t:
                found = n
                break
        para = found if found is not None else para
        key = (para, quote[:200].lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "para": para,
            "quote": quote,
            "text": text,
            "modality": (r.get("modality") or "other").strip(),
            "question_type": (r.get("question_type") or "other").strip(),
            "topics": [str(t).strip() for t in (r.get("topics") or []) if str(t).strip()],
            "explicit": bool(r.get("explicit", True)),
            "quote_valid": found is not None,
        })
    for i, r in enumerate(out, 1):
        r["id"] = f"R{i:03d}"
    return out


# --------------------------------------------------------------------------- #
# mapping
# --------------------------------------------------------------------------- #
def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def map_issues(requests, issues, *, top_k=3, threshold=0.55):
    para_to_issues = {}
    for issue in issues:
        start = issue.get("para_start", issue.get("noi_para"))
        end = issue.get("para_end", issue.get("noi_para"))
        for p in range(int(start), int(end) + 1):
            para_to_issues.setdefault(p, []).append(issue)
    req_texts = [
        f"{r['text']}. Topics: {', '.join(r['topics'])}. Quote: {r['quote']}"
        for r in requests]
    issue_texts = [
        f"{i['name']}. {i.get('description','')}. Quote: {i.get('quote','')}"
        for i in issues]
    req_vecs = embed(req_texts)
    issue_vecs = dict(zip([i["issue_id"] for i in issues], embed(issue_texts)))

    for r, rv in zip(requests, req_vecs):
        exact = para_to_issues.get(r["para"], [])
        pool = exact if exact else issues
        scored = sorted(
            ((issue, cosine(rv, issue_vecs[issue["issue_id"]]))
             for issue in pool),
            key=lambda x: -x[1])
        top = scored if exact else scored[:top_k]
        r["candidates"] = [
            {"issue_id": i["issue_id"], "cos": round(c, 4), "score": round(c, 4)}
            for i, c in top]
        r["primary_issue"] = top[0][0]["issue_id"]
        r["primary_score"] = round(top[0][1], 4)
        r["anchor"] = "paragraph" if exact else "embedding"
        second = top[1][1] if len(top) > 1 else 0.0
        if exact:
            # The issue spine already anchors this paragraph. Embeddings only
            # decide among issues sharing the paragraph (e.g. I08/I09 at ¶34).
            r["multi_issue"] = len(exact) > 1 and (top[0][1] - second) <= 0.05
            r["orphan"] = False
        else:
            r["multi_issue"] = (second >= threshold
                                and (top[0][1] - second) <= 0.05)
            r["orphan"] = top[0][1] < threshold
    return requests


# --------------------------------------------------------------------------- #
# aggregation
# --------------------------------------------------------------------------- #
def summarize(requests, issues):
    issue_by_id = {i["issue_id"]: i for i in issues}
    primary = {i["issue_id"]: 0 for i in issues}
    total = {i["issue_id"]: 0 for i in issues}
    types = {i["issue_id"]: {} for i in issues}
    examples = {i["issue_id"]: [] for i in issues}
    pairs = {}
    para_counts = {}

    for r in requests:
        primary[r["primary_issue"]] += 1
        total[r["primary_issue"]] += 1
        types[r["primary_issue"]][r["question_type"]] = (
            types[r["primary_issue"]].get(r["question_type"], 0) + 1)
        if len(examples[r["primary_issue"]]) < 4:
            examples[r["primary_issue"]].append(r["id"])
        para_counts[r["para"]] = para_counts.get(r["para"], 0) + 1

        # Secondary issues only for genuinely multi-issue requests.
        linked = []
        if r["multi_issue"]:
            for c in r["candidates"][1:]:
                if c["score"] >= r["primary_score"] - 0.05:
                    linked.append(c["issue_id"])
        for iid in linked:
            total[iid] += 1
            types[iid][r["question_type"]] = (
                types[iid].get(r["question_type"], 0) + 1)
        for a in range(len(linked)):
            for b in range(a + 1, len(linked)):
                key = tuple(sorted((linked[a], linked[b])))
                pairs[key] = pairs.get(key, 0) + 1

    issue_rows = []
    for issue in issues:
        iid = issue["issue_id"]
        issue_rows.append({
            "issue_id": iid,
            "name": issue["name"],
            "category": issue.get("category"),
            "noi_para": issue.get("noi_para"),
            "para_start": issue.get("para_start", issue.get("noi_para")),
            "para_end": issue.get("para_end", issue.get("noi_para")),
            "primary": primary[iid],
            "total": total[iid],
            "types": types[iid],
            "examples": examples[iid],
        })
    issue_rows.sort(key=lambda x: -x["total"])

    orphan = [r for r in requests if r["orphan"]]
    multi = [r for r in requests if r["multi_issue"]]
    overloaded = sorted(para_counts.items(), key=lambda x: -x[1])[:12]
    edges = [{"a": a, "b": b, "weight": w} for (a, b), w in
             sorted(pairs.items(), key=lambda x: -x[1])]
    return {
        "n_requests": len(requests),
        "n_issues": len(issues),
        "n_issues_with_requests": sum(1 for r in issue_rows if r["total"] > 0),
        "n_multi": len(multi),
        "n_orphan": len(orphan),
        "n_quote_invalid": sum(1 for r in requests if not r["quote_valid"]),
        "avg_per_issue": round(len(requests) / max(1, len(issues)), 2),
        "issues": issue_rows,
        "edges": edges,
        "overloaded_paragraphs": [{"para": p, "count": c} for p, c in overloaded],
        "modalities": _counts(requests, "modality"),
        "question_types": _counts(requests, "question_type"),
        "anchors": _counts(requests, "anchor"),
        "orphan_ids": [r["id"] for r in orphan],
        "multi_ids": [r["id"] for r in multi],
        "issue_by_id": issue_by_id,
    }


def _counts(rows, key):
    out = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0) + 1
    return dict(sorted(out.items(), key=lambda x: -x[1]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default=str(NOI))
    ap.add_argument("--issues", default=str(ISSUES))
    ap.add_argument("--out-dir", default=str(OUT))
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--budget", type=int, default=15000)
    ap.add_argument("--max-tokens", type=int, default=40000)
    ap.add_argument("--threshold", type=float, default=0.38)
    ap.add_argument("--sweep", action="store_true",
                    help="second pass over ask-cue paragraphs missed by the first")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    text = Path(args.text).read_text(errors="replace")
    paras = parse_paragraphs(text)
    issues = json.loads(Path(args.issues).read_text())
    print(f"[triage] {len(paras)} paragraphs, {len(issues)} issues")

    t0 = time.time()
    raw = extract_requests(paras, reuse=args.reuse, out_dir=out_dir,
                           workers=args.workers, budget=args.budget,
                           max_tokens=args.max_tokens)
    if args.sweep:
        extra = sweep_requests(paras, raw, reuse=args.reuse, out_dir=out_dir,
                               workers=args.workers, budget=args.budget,
                               max_tokens=args.max_tokens)
        raw = raw + extra
    requests = clean_requests(raw, paras)
    print(f"[extract] {len(requests)} clean requests in {time.time()-t0:.0f}s")

    print("[map] embedding requests + issues …")
    requests = map_issues(requests, issues, threshold=args.threshold)
    summary = summarize(requests, issues)
    (out_dir / "triage.json").write_text(json.dumps({
        "meta": {"text": args.text, "issues": args.issues,
                 "threshold": args.threshold},
        "requests": requests,
        "summary": summary,
    }, indent=2, ensure_ascii=False))

    s = summary
    print("\n=== triage ===")
    print(f"requests {s['n_requests']} · issues with requests "
          f"{s['n_issues_with_requests']}/{s['n_issues']} · multi-issue "
          f"{s['n_multi']} · orphans {s['n_orphan']} · invalid quotes "
          f"{s['n_quote_invalid']} · avg/issue {s['avg_per_issue']}")
    print("\nTop issues by total requests:")
    for r in s["issues"][:12]:
        print(f"  {r['issue_id']:12} pri={r['primary']:2} tot={r['total']:2} "
              f"{r['name'][:60]}")
    print("\nOrphans:")
    for r in requests:
        if r["orphan"]:
            print(f"  {r['id']} ¶{r['para']} score={r['primary_score']:.2f} "
                  f"{r['text'][:90]}")
    print(f"\nwrote {out_dir/'triage.json'}")


if __name__ == "__main__":
    main()