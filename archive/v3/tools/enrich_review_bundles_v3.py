"""Link freewheel enrichment into the v3 filing bundles and build review files.

For each filing:
  - load v3 bundle + enrichment normalized graph
  - build enrichment claims (or keep the Wi-Fi exemplar's)
  - link claims to gold positions/arguments (embedding + asserted_by rule)
  - normalize CHALLENGES direction by asserted_by
  - map claims to candidate NOI requests under their issues
  - append claim responses to the bundle
  - write a per-filing review file with selected + candidate requests

Writes:
  /mnt/data/_ECFS_/gold_v3/filings/<sid>.filing.json  (updated)
  /mnt/data/_ECFS_/gold_v3/review/<sid>.md
  /mnt/data/_ECFS_/fcc_doc_graph_triage/RESPONSE_LINK_REVIEW.md
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))

from lib.llm import embed  # noqa: E402

DATA = Path("/mnt/data/_ECFS_")
V3 = DATA / "gold_v3"
DOC = json.loads((V3 / "document/noi-25-110.document.json").read_text())
WIFI_GRAPH = DATA / "sandbox/1042817716000-thinking/graph.json"
WIFI_SID = "1042817716000"

ISSUE_BY_ID = {i["issue_id"]: i for i in DOC["issues"]}
REQ_BY_ISSUE = defaultdict(list)
for r in DOC["requests"]:
    REQ_BY_ISSUE[r["primary_issue"]].append(r)


def cos(a, b):
    d = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return d / (na * nb) if na and nb else 0.0


def embed_batch(texts, batch=32):
    out = []
    for i in range(0, len(texts), batch):
        out.extend(embed(texts[i:i + batch]))
    return out


ISSUE_TEXT = {
    iid: f"{i['name']}. {i.get('description','')}"
    for iid, i in ISSUE_BY_ID.items()
}
REQ_TEXT = {
    r["request_id"]: f"{r['text']}. Topics: {', '.join(r.get('topics') or [])}"
    for r in DOC["requests"]
}
ISSUE_VEC = dict(zip(ISSUE_TEXT, embed_batch(list(ISSUE_TEXT.values()))))
REQ_VEC = dict(zip(REQ_TEXT, embed_batch(list(REQ_TEXT.values()))))


def claimish(e):
    return (e.get("type") in ("Claim", "Assumption", "Recommendation")
            or bool(e.get("claim_kind")))


def claims_from_normalized(norm):
    by = {e["id"]: e for e in norm["canonical_entities"]}
    out = []
    for e in norm["canonical_entities"]:
        if not claimish(e):
            continue
        asserted = (by.get(e.get("asserted_by_id")) or {}).get("name")
        about = [(by.get(x) or {}).get("name") for x in (e.get("about_ids") or [])]
        challenges = [(by.get(x) or {}).get("name") for x in (e.get("challenges_ids") or [])]
        out.append({
            "claim_id": e["id"], "text": e.get("name", ""),
            "kind": e.get("claim_kind") or e.get("type", "Claim"),
            "asserted_by": asserted,
            "about": [x for x in about if x],
            "challenges": [x for x in challenges if x],
            "evidence": e.get("evidence") or [],
            "issues": [], "responses": [], "links": [],
        })
    return out, by


def position_text(p):
    parts = []
    if p.get("recommendation"):
        parts.append(p["recommendation"].get("quote", ""))
    for a in p.get("arguments") or []:
        cs = a.get("claim_span") or {}
        if cs.get("quote"):
            parts.append(cs["quote"])
    return " ".join(parts)[:2500]


def claim_text(c):
    return (f"{c.get('text','')}. About: {', '.join(c.get('about') or [])}. "
            f"Quote: {(c.get('evidence') or [{}])[0].get('quote','')}")[:2000]


def filer_like(b):
    d = b["document"]
    return {x.lower() for x in [d.get("filer"), d.get("author")] if x}


def relation_for(claim, position, filer_like_set):
    a = (claim.get("asserted_by") or "").lower()
    if not a:
        return "related"
    if a in filer_like_set:
        return "supports"
    if position.get("stance") in ("oppose", "mixed"):
        return "challenges"
    return "related"


def challenge_direction(source, target, filer_like_set):
    sa = (source or "").lower()
    ta = (target or "").lower()
    if sa in filer_like_set and ta not in filer_like_set:
        return "source_to_target"
    if ta in filer_like_set and sa not in filer_like_set:
        return "target_to_source"
    return "unclear"


def map_claims(b, claims, claim_vecs):
    positions = b["positions"]
    pos_texts = [position_text(p) for p in positions]
    pos_vecs = embed_batch(pos_texts) if pos_texts else []
    filer_set = filer_like(b)
    links = []
    for c, cv in zip(claims, claim_vecs):
        scored = sorted(((cos(cv, pv), p) for p, pv in zip(positions, pos_vecs)),
                        key=lambda x: -x[0])[:3]
        for score, p in scored:
            if score < 0.50:
                continue
            arg_id = None
            # best argument inside the position
            best_arg, best_arg_score = None, 0.0
            for a in p.get("arguments") or []:
                q = (a.get("claim_span") or {}).get("quote", "")
                if not q:
                    continue
                # cheap lexical overlap avoids extra embedding calls
                aw = set(re.findall(r"[a-z0-9]+", q.lower()))
                cw = set(re.findall(r"[a-z0-9]+", c.get("text", "").lower()))
                j = len(aw & cw) / max(1, len(aw | cw))
                if j > best_arg_score:
                    best_arg, best_arg_score = a["argument_id"], j
            if best_arg and best_arg_score >= 0.20:
                arg_id = best_arg
            links.append({
                "claim_id": c["claim_id"], "position_id": p["position_id"],
                "argument_id": arg_id, "issue_id": p.get("issue_id"),
                "relation": relation_for(c, p, filer_set),
                "confidence": round(score, 3), "basis": "embedding",
            })
            c["links"].append(links[-1])
    return links


def map_claim_responses(b, claims, claim_vecs):
    filer_set = filer_like(b)
    added = []
    for c, cv in zip(claims, claim_vecs):
        issue_ids = {l["issue_id"] for l in c.get("links") or [] if l.get("issue_id")}
        if not issue_ids:
            scored = sorted(((cos(cv, iv), iid) for iid, iv in ISSUE_VEC.items()),
                            reverse=True)[:2]
            issue_ids = {iid for score, iid in scored if score >= 0.40}
        c["candidate_issues"] = sorted(issue_ids)
        c["candidate_requests"] = []
        for iid in sorted(issue_ids):
            scored = sorted(
                ((cos(cv, REQ_VEC[r["request_id"]]), r) for r in REQ_BY_ISSUE.get(iid, [])),
                key=lambda x: -x[0])[:3]
            for score, r in scored:
                if score < 0.30:
                    continue
                c["candidate_requests"].append({
                    "request_id": r["request_id"], "issue_id": iid,
                    "confidence": round(score, 3)})
                # select top 2 as the prefill response
                if len([x for x in c["responses"] if x.get("basis") == "embedding"]) < 2:
                    resp = {
                        "request_id": r["request_id"], "claim_id": c["claim_id"],
                        "confidence": round(score, 3), "basis": "embedding",
                        "review_status": "prefill",
                    }
                    c["responses"].append(resp)
                    b["responses"].append(resp)
                    added.append(resp)
    return added


def normalize_challenges(claims, norm=None, filer_set=None):
    rows = []
    if norm:
        by = {e["id"]: e for e in norm["canonical_entities"]}
        for r in norm.get("canonical_relations") or []:
            if r.get("relation") != "CHALLENGES":
                continue
            s = by.get(r["source"]); t = by.get(r["target"])
            if not s or not t:
                continue
            sa = (by.get(s.get("asserted_by_id")) or {}).get("name")
            ta = (by.get(t.get("asserted_by_id")) or {}).get("name")
            rows.append({
                "from": s["id"], "to": t["id"],
                "from_text": s.get("name", ""), "to_text": t.get("name", ""),
                "from_asserted_by": sa, "to_asserted_by": ta,
                "direction": challenge_direction(sa, ta, filer_set or set()),
                "confidence": r.get("confidence", 0.7),
            })
    return rows


def write_review(b, claims, out_dir):
    sid = b["submission_id"]
    lines = [f"# {b['document'].get('filer','')} — {sid}", "",
             f"Type: {b['document'].get('doc_type')} · Date: {b['document'].get('date')} · "
             f"Positions: {len(b['positions'])} · Claims: {len(claims)}", ""]
    lines.append("## Positions")
    lines.append("| position | issue | stance | selected request(s) | candidate requests |")
    lines.append("|---|---|---|---|---|")
    for p in b["positions"]:
        sel = ", ".join(f"{r['request_id']} ({r.get('confidence')})" for r in p.get("responses") or []) or "—"
        iid = p.get("issue_id")
        cands = []
        # candidates for review: reuse top requests under the issue, no new embedding
        for r in REQ_BY_ISSUE.get(iid, [])[:3]:
            cands.append(r["request_id"])
        lines.append(f"| {p['position_id']} | {iid} | {p.get('stance')} | {sel} | {', '.join(cands)} |")
    lines.append("")
    lines.append("## Enrichment claims")
    lines.append("| claim | kind | text | linked position(s) | selected request(s) | candidate requests |")
    lines.append("|---|---|---|---|---|---|")
    for c in claims:
        links = ", ".join(f"{l['position_id']}({l['relation']},{l['confidence']})" for l in c.get("links") or []) or "—"
        sel = ", ".join(f"{r['request_id']}({r.get('confidence')},{r.get('basis')})" for r in c.get("responses") or []) or "—"
        cands = ", ".join(f"{x['request_id']}({x['confidence']})" for x in (c.get("candidate_requests") or [])[:4]) or "—"
        lines.append(f"| {c['claim_id']} | {c.get('kind')} | {c.get('text','')[:110]} | {links} | {sel} | {cands} |")
    (out_dir / f"{sid}.md").write_text("\n".join(lines) + "\n")
    return {
        "sid": sid, "filer": b["document"].get("filer"), "type": b["document"].get("doc_type"),
        "positions": len(b["positions"]), "claims": len(claims),
        "claim_links": sum(len(c.get("links") or []) for c in claims),
        "claim_responses": sum(len(c.get("responses") or []) for c in claims),
        "low_conf": sum(1 for p in b["positions"] for r in p.get("responses") or []
                        if (r.get("confidence") or 0) < 0.45),
        "no_response": sum(1 for p in b["positions"] if not p.get("responses")),
    }


def main():
    review_dir = V3 / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    summary = []
    wifi_graph = json.loads(WIFI_GRAPH.read_text())
    for path in sorted((V3 / "filings").glob("*.filing.json")):
        b = json.loads(path.read_text())
        sid = b["submission_id"]
        print(f"[link] {sid}")
        # Wi-Fi keeps its earlier thinking-on/LLM-normalized enrichment
        if sid == WIFI_SID and b.get("enrichment") and b["enrichment"].get("claims"):
            claims = b["enrichment"]["claims"]
            for c in claims:
                c.setdefault("links", [])
                c.setdefault("responses", [])
                c.setdefault("about", [])
                c.setdefault("challenges", [])
            # links to gold positions + claim responses already exist from the v3 builder
            claim_vecs = embed_batch([claim_text(c) for c in claims])
            links = map_claims(b, claims, claim_vecs)
            b["enrichment"]["links"] = links
            # direction-normalized challenge rows from existing claim names
            name_to_claim = {c["text"]: c for c in claims}
            ch = []
            for c in claims:
                for target in c.get("challenges") or []:
                    t = name_to_claim.get(target)
                    if not t:
                        continue
                    ch.append({
                        "from": c["claim_id"], "to": t["claim_id"],
                        "from_text": c["text"], "to_text": t["text"],
                        "from_asserted_by": c.get("asserted_by"),
                        "to_asserted_by": t.get("asserted_by"),
                        "direction": challenge_direction(c.get("asserted_by"), t.get("asserted_by"),
                                                         filer_like(b)),
                    })
            b["enrichment"]["challenges"] = ch
        else:
            norm_path = V3 / "enrichment" / sid / "normalized.json"
            if not norm_path.exists():
                print(f"  skip: no enrichment for {sid}")
                continue
            norm = json.loads(norm_path.read_text())
            claims, by = claims_from_normalized(norm)
            claim_vecs = embed_batch([claim_text(c) for c in claims])
            links = map_claims(b, claims, claim_vecs)
            added = map_claim_responses(b, claims, claim_vecs)
            challenges = normalize_challenges(claims, norm=norm, filer_set=filer_like(b))
            b["enrichment"] = {
                "source": f"gold_v3/enrichment/{sid}/freewheel.json",
                "normalizer": "deterministic",
                "claims": claims,
                "links": links,
                "challenges": challenges,
            }
            print(f"  claims={len(claims)} links={len(links)} "
                  f"challenge_rows={len(challenges)} responses+={len(added)}")
        b["review"]["enrichment_notes"] = [
            "Enrichment claims are freewheel probe output; review_status=probe/prefill.",
            "Claim→position links and claim→request links are embedding prefill unless basis says llm_adjudicated.",
            "CHALLENGES direction is normalized by asserted_by; 'unclear' rows should not be used as stance signals.",
        ]
        path.write_text(json.dumps(b, indent=2, ensure_ascii=False))
        summary.append(write_review(b, claims, review_dir))

    # summary markdown
    lines = ["# Response-link review — v3 filing bundles", "",
             "Per-filing detail: `gold_v3/review/<sid>.md`.", "",
             "| sid | filer | type | pos | claims | claim links | claim resp | low-conf pos | no-resp pos |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|"]
    for s in summary:
        lines.append(f"| `{s['sid']}` | {(s['filer'] or '')[:40]} | {s['type']} | {s['positions']} | "
                     f"{s['claims']} | {s['claim_links']} | {s['claim_responses']} | "
                     f"{s['low_conf']} | {s['no_response']} |")
    lines += ["", "## How to review", "",
              "1. Open a filing's review file. Confirm the selected request(s) for each position/claim.",
              "2. For low-confidence (<0.45) or no-response rows, pick a request from the candidate list or mark unlinked.",
              "3. `basis=embedding` is prefill; `basis=llm_adjudicated` has a reason in the bundle.",
              "4. Promote to reviewed only after positions, spans, and responses are checked."]
    (ROOT / "fcc_doc_graph_triage/RESPONSE_LINK_REVIEW.md").write_text("\n".join(lines) + "\n")
    print(f"[link] wrote {len(summary)} review files")
    # update manifest
    manifest = json.loads((V3 / "manifest.json").read_text())
    by_sid = {s["sid"]: s for s in summary}
    for d in manifest.get("documents") or []:
        s = by_sid.get(d["submission_id"])
        if s:
            d["enrichment_claims"] = s["claims"]
            d["enrichment_links"] = s["claim_links"]
            d["enrichment_responses"] = s["claim_responses"]
    manifest["enrichment_review"] = "fcc_doc_graph_triage/RESPONSE_LINK_REVIEW.md"
    (V3 / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()