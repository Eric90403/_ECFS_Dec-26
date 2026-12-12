"""Build v3 review bundles for the 25 25-110 filings + the NOI document.

Schema v3 is a two-profile review bundle:

  document profile: document, paragraphs, issues, sub-issues, requests,
                    proposed rules
  filing profile:   document, source chunks, positions, arguments/evidence,
                    asks, responses to NOI requests, optional enrichment + memo

The legacy .gold.json is preserved; v3 is a derived review artifact.
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))

from lib.llm import embed  # noqa: E402
from sandbox.triage import parse_paragraphs  # noqa: E402

DATA = Path("/mnt/data/_ECFS_")
GOLD = DATA / "gold/25-110-paragraph"
OUT = DATA / "gold_v3"
NOI_TEXT = DATA / "enrichment/25-110/noi.txt"
ISSUES = DATA / "enrichment/25-110/issues.json"
TRIAGE = DATA / "sandbox/triage-25-110/triage.json"
WIFI_MAPPING = DATA / "sandbox/wifi_noi_mapping.json"
WIFI_REQ_MAPPING = DATA / "sandbox/wifi_noi_request_mapping.json"
WIFI_GRAPH = DATA / "sandbox/1042817716000-thinking/graph.json"
WIFI_SID = "1042817716000"

NOW = datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm_span(span):
    if not isinstance(span, dict) or not span.get("quote"):
        return None
    out = {"quote": span.get("quote", ""), "page": span.get("page"),
           "chunk_id": span.get("chunk_id")}
    if span.get("chunk_ids"):
        out["chunk_ids"] = span["chunk_ids"]
    if span.get("page_end") is not None:
        out["page_end"] = span["page_end"]
    return out


def embed_batch(texts, batch=32):
    out = []
    for i in range(0, len(texts), batch):
        out.extend(embed(texts[i:i + batch]))
    return out


def cos(a, b):
    d = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return d / (na * nb) if na and nb else 0.0


def build_document():
    triage = json.loads(TRIAGE.read_text())
    issues_raw = json.loads(ISSUES.read_text())
    paras = parse_paragraphs(NOI_TEXT.read_text(errors="replace"))
    totals = {i["issue_id"]: i["total"] for i in triage["summary"]["issues"]}
    issues = []
    for i in issues_raw:
        iid = i["issue_id"]
        total = totals.get(iid, 0)
        issues.append({
            "issue_id": iid, "name": i.get("name", ""),
            "category": i.get("category", "other"),
            "kind": "informational" if total == 0 else "substantive",
            "has_asks": total > 0, "request_count": total,
            "para_start": int(i.get("noi_para", 1)),
            "para_end": int(i.get("noi_para", 1)),
            "noi_para": int(i.get("noi_para", 1)),
            "description": i.get("description", ""),
            "quote": i.get("quote", ""),
        })
    requests = []
    for r in triage["requests"]:
        secondary = []
        if r.get("multi_issue"):
            for c in (r.get("candidates") or [])[1:]:
                if c["issue_id"] != r["primary_issue"] and c["score"] >= (r.get("primary_score", 0) - 0.05):
                    secondary.append(c["issue_id"])
        requests.append({
            "request_id": f"noi-25-110:{r['id']}",
            "text": r.get("text", ""), "quote": r.get("quote", ""),
            "para": r.get("para"), "paragraph_id": f"noi-25-110:{r['para']}" if r.get("para") else None,
            "modality": r.get("modality", "other"),
            "question_type": r.get("question_type", "other"),
            "topics": r.get("topics") or [],
            "primary_issue": r.get("primary_issue"),
            "secondary_issues": secondary,
            "confidence": round(float(r.get("primary_score") or 0.0), 3),
            "anchor": r.get("anchor", ""),
            "quote_valid": bool(r.get("quote_valid", True)),
            "review_status": "prefill",
        })
    # sub-issues, same topic grouping as the loader
    by_issue = defaultdict(list)
    for r in requests:
        by_issue[r["primary_issue"]].append(r)
    subissues = []
    for iid, rs in by_issue.items():
        if len(rs) < 10:
            continue
        groups = defaultdict(list)
        for r in rs:
            topic = (r["topics"][0] if r["topics"] else "Other")
            key = re.sub(r"\s+", " ", str(topic)).strip().lower()[:70] or "other"
            groups[key].append(r)
        chosen, other = [], []
        for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            if len(v) >= 3 and len(chosen) < 6:
                chosen.append((k, v))
            else:
                other.extend(v)
        if other:
            chosen.append(("other", other))
        for n, (k, v) in enumerate(chosen, 1):
            subissues.append({
                "subissue_id": f"{iid}:S{n:02d}", "issue_id": iid,
                "name": k.title() if k != "other" else "Other",
                "request_ids": [x["request_id"] for x in v],
            })
    return {
        "schema_version": "3.0",
        "profile": "document",
        "generated_at": NOW,
        "doc_id": "noi-25-110",
        "document": {
            "doc_id": "noi-25-110",
            "title": "Notice of Inquiry — Promoting PNT Technologies and Solutions (FCC 25-20)",
            "doc_type": "NOI", "docket": "25-110", "date": "2025-03-27",
            "bureau": "Wireless Telecommunications Bureau / OET",
            "source": "enrichment/25-110/noi.txt",
            "review_status": "prefill",
        },
        "paragraphs": [
            {"paragraph_id": f"noi-25-110:{p['para']}", "para": p["para"],
             "text": p["text"]} for p in paras],
        "issues": issues,
        "subissues": subissues,
        "requests": requests,
        "proposed_rules": [],
        "review": {
            "status": "prefill",
            "notes": [
                "Issue spine is curated from the NOI; requests are LLM prefill.",
                "Section ranges are single-paragraph for the NOI.",
            ],
            "reviewer": None, "reviewed_at": None,
        },
    }


WIFI_MEMO = {
    "source": "Wi-Fi-Alliance-25-110-Memo.pdf",
    "at_a_glance": {
        "title": "Written Ex Parte Communication — Wi-Fi Alliance / Plum Consulting",
        "type": "Letter / ex parte communication",
        "filer": "Wi-Fi Alliance",
        "author": "Plum Consulting (attached report)",
        "filed": "2025-04-28",
        "docket": "WT Docket No. 25-110 (PNT); also WT Docket No. 24-240",
        "bureau": "Wireless Telecommunications Bureau",
        "addressed_to": "Marlene H. Dortch, Secretary, FCC",
        "attachment": "Plum Report — Assessment of NextNav 900 MHz coexistence analysis",
        "length": "pp. 1–19 (as indexed)",
    },
    "coalition": [
        {"organization": "Wi-Fi Alliance", "signatory": "Alex Roytblat", "role": "Vice President of Regulatory Affairs", "filer": True},
        {"organization": "RAIN Alliance", "signatory": "Aileen Ryan", "role": "President", "filer": False},
        {"organization": "Wi-SUN Alliance", "signatory": "Phil Beecher", "role": "President and CEO", "filer": False},
        {"organization": "Z-Wave Alliance", "signatory": "Avi Rosenthal", "role": "Chairman of the Board", "filer": False},
        {"organization": "LoRa Alliance", "signatory": "Olivier Beaujard", "role": "Chair of the Board", "filer": False},
    ],
    "what_it_is_about": "NextNav's petition to reallocate 15 MHz of 902–928 MHz for terrestrial 5G and PNT; the filing critiques NextNav's Feb. 27, 2025 coexistence study and the proposed 902–907 MHz uplink / 918–928 MHz downlink blocks.",
    "argument": {
        "bottom_line": "NextNav's coexistence study is methodologically unsound and cannot support a finding that 5G can share the band with incumbent Part 15 devices.",
        "assumptions_attacked": [
            {"assumption": "20% base station loading", "page": 8},
            {"assumption": "Low 5G base-station density", "page": 6},
            {"assumption": "Even traffic split across uplink spectrum", "page": 8},
            {"assumption": "1% Part 15 activity ratio", "page": 13},
            {"assumption": "6 dBi Part 15 antenna gain", "page": 13},
            {"assumption": "Device-to-device (D2D) transmission model", "page": 13},
            {"assumption": "70%/30% indoor/outdoor deployment split", "page": 14},
            {"assumption": "Building entry loss of at least 20 dB", "page": 15},
            {"assumption": "Interference modeled as AWGN", "page": 17},
            {"assumption": "100-metre Part 15 coverage radius", "page": 14},
            {"assumption": "UE activity factor of 0.03–0.06%", "page": 8},
        ],
        "harms": [
            "The entire band may become unusable near 5G macrocell deployments (at 18).",
            "Out-of-block interference could exceed receiver noise by ~30 dB (at 18).",
            "Usable spectrum could shrink to 62% of the original resource (at 19).",
        ],
        "procedural_criticism": "The study is one-directional: it analyzes interference into 5G but not out of 5G into incumbent devices (at 19).",
    },
    "asks": [
        {"ask": "Consider the Plum Report's findings as the Commission proceeds in these dockets", "page": 1, "kind": "procedural"},
        {"ask": "Run simulations for the 100% outdoor case", "page": 14, "kind": "technical"},
        {"ask": "Conduct a bidirectional coexistence analysis", "page": 19, "kind": "technical"},
        {"ask": "Require laboratory testing to confirm the AWGN assumption", "page": 6, "kind": "technical"},
        {"ask": "Require a more rigorous analysis before authorizing 5G", "page": 6, "kind": "technical"},
    ],
    "noi_landing": ["25-110:I04", "25-110:I08", "25-110:I09", "25-110:I12", "25-110:I16", "25-110:I29", "25-110:I33"],
    "what_it_does_not_say": [
        "Does not propose substitute rule text or an alternative technical model of its own.",
        "Does not state a position on outright grant or denial of NextNav's underlying petition; the asks are procedural and evidentiary.",
        "The letter body and the attached Plum Report are not separately paginated in the index used for this record.",
    ],
    "assessment": "A coalition opposition brief dressed as a technical critique; its force is aggregate — every input is alleged to favor the petitioner, and the worst-case outdoor scenario is omitted. If the Commission credits even a few points, the study cannot carry the rulemaking.",
    "recommended_next_steps": [
        "Confirm interest and exposure: Part 15 devices in 902–928 MHz, or interests in WT Docket No. 24-240.",
        "Decide whether to file in support of the coalition's evidentiary asks (outdoor-case simulations; bidirectional analysis).",
        "Monitor the docket for the Commission's response to the request for additional testing before acting on NextNav's petition.",
    ],
}


def enrich_wifi():
    graph = json.loads(WIFI_GRAPH.read_text())
    issue_map = {m["claim_id"]: m for m in json.loads(WIFI_MAPPING.read_text())["mappings"]}
    req_map = {m["claim_id"]: m for m in json.loads(WIFI_REQ_MAPPING.read_text())["mappings"]}
    by = {n["id"]: n for n in graph["nodes"]}
    claims = []
    for n in graph["nodes"]:
        if not n.get("claimish"):
            continue
        cid = n["id"]
        im = issue_map.get(cid, {})
        rm = req_map.get(cid, {})
        claims.append({
            "claim_id": cid,
            "text": n.get("name", ""),
            "kind": n.get("claim_kind") or n.get("type", "Claim"),
            "asserted_by": (by.get(n.get("asserted_by_id")) or {}).get("name"),
            "about": [(by.get(x) or {}).get("name") for x in (n.get("about_ids") or [])],
            "evidence": [
                {"quote": e.get("quote", ""), "page": e.get("page"),
                 "chunk_id": e.get("chunk_id")}
                for e in (n.get("evidence") or [])
            ],
            "challenges": [
                (by.get(x) or {}).get("name")
                for x in (n.get("challenges_ids") or [])
            ],
            "issues": im.get("issue_ids", []),
            "responses": [
                {"request_id": f"noi-25-110:{rid}",
                 "confidence": rm.get("confidence", 0.8),
                 "basis": "llm_adjudicated",
                 "reason": rm.get("reason", "")}
                for rid in rm.get("request_ids", [])
            ],
        })
    return claims


def build_filing(path, doc):
    d = json.loads(path.read_text())
    sid = d["submission_id"]
    is_wifi = sid == WIFI_SID
    source_chunks = []
    for cid, c in (d.get("source_chunks") or {}).items():
        cid = int(cid) if str(cid).isdigit() else cid
        part = None
        if is_wifi and isinstance(cid, int):
            part = "letter" if cid <= 767 else "report"
        source_chunks.append({
            "chunk_id": cid, "page": c.get("page"),
            "text": c.get("text", ""), "part": part,
            "word_count": len((c.get("text") or "").split()),
        })
    source_chunks.sort(key=lambda c: (c["chunk_id"] if isinstance(c["chunk_id"], int) else 10**9))

    positions = []
    for idx, pos in enumerate(d.get("gold_positions") or []):
        pidx = pos.get("source_position_index", idx)
        pid = f"{sid}:P{pidx:02d}"
        args = []
        for j, a in enumerate(pos.get("arguments") or [], 1):
            args.append({
                "argument_id": f"{pid}:A{j:02d}",
                "arg_type": a.get("arg_type"),
                "claim_span": norm_span(a.get("claim_span")),
                "evidence_spans": [
                    s for s in (norm_span(e) for e in (a.get("evidence_spans") or []))
                    if s
                ],
                "window_index": a.get("window_index"),
            })
        rec = pos.get("recommendation")
        rec_span = norm_span(rec) if isinstance(rec, dict) else None
        positions.append({
            "position_id": pid, "issue_id": pos.get("issue_id"),
            "stance": pos.get("stance"),
            "stance_conflict": bool(pos.get("stance_conflict")),
            "recommendation": rec_span,
            "arguments": args,
            "responses": [],
            "review_status": "prefill",
        })

    # ask layer: one per position with a recommendation
    asks = []
    for p in positions:
        if not p["recommendation"]:
            continue
        asks.append({
            "ask_id": f"{p['position_id']}:ASK",
            "position_id": p["position_id"],
            "issue_id": p["issue_id"],
            "quote": p["recommendation"]["quote"],
            "page": p["recommendation"].get("page"),
            "chunk_id": p["recommendation"].get("chunk_id"),
            "responses": [],
        })

    document = {
        "doc_id": f"filing-{sid}",
        "submission_id": sid,
        "graph_doc_id": f"wifi-{sid}" if is_wifi else f"filing-{sid}",
        "title": ("Written Ex Parte Communication — Wi-Fi Alliance / Plum Consulting"
                  if is_wifi else f"{d.get('filer','Filing')} — {d.get('type','')}"),
        "doc_type": d.get("type"),
        "docket": d.get("docket", "25-110"),
        "date": d.get("date_received"),
        "filer": d.get("filer"),
        "author": "Plum Consulting" if is_wifi else None,
        "attachment": "Plum Report" if is_wifi else None,
        "signatories": (
            [c for c in WIFI_MEMO["coalition"]] if is_wifi else []
        ),
        "bureau": "Wireless Telecommunications Bureau",
        "source": f"gold/25-110-paragraph/{sid}.gold.json",
        "review_status": d.get("review_status", "prefill_unreviewed"),
        "needs_enrichment": not bool(is_wifi),
    }

    review = {
        "status": d.get("review_status", "prefill_unreviewed"),
        "legacy_review_status": d.get("review_status"),
        "legacy_instructions": d.get("instructions", ""),
        "memo": WIFI_MEMO if is_wifi else None,
        "memo_available": is_wifi,
        "stance_nuance": (
            {
                "opposes": "study sufficiency / the coexistence conclusion",
                "does_not_take_position_on": "outright grant or denial of the NextNav petition",
                "asks_are": "procedural and evidentiary",
                "basis": "client memo, Wi-Fi-Alliance-25-110-Memo.pdf",
            } if is_wifi else None
        ),
        "notes": [],
        "reviewer": None, "reviewed_at": None,
    }

    bundle = {
        "schema_version": "3.0",
        "profile": "filing",
        "generated_at": NOW,
        "doc_id": f"filing-{sid}",
        "submission_id": sid,
        "graph_doc_id": document["graph_doc_id"],
        "document": document,
        "source_chunks": source_chunks,
        "positions": positions,
        "asks": asks,
        "responses": [],
        "enrichment": None,
        "review": review,
        "provenance": {
            "source_gold": str(path),
            "source_extraction": f"enrichment/25-110-paragraph/extractions/{sid}.json",
            "schema_version": "3.0",
            "extractor_version": "extract-v4",
            "legacy_schema": "gold_positions/arguments/source_chunks",
            "generated_at": NOW,
        },
    }

    if is_wifi:
        claims = enrich_wifi()
        bundle["enrichment"] = {
            "source": "sandbox/1042817716000-thinking/graph.json (freewheel probe)",
            "claims": claims,
            "position_vs_claim_note": (
                "positions are the validated gold worksheet; enrichment.claims are "
                "freewheel probe claims, kept for entity/topic/assumption richness."
            ),
        }
    return bundle


def attach_responses(bundles, doc):
    """Map each position to NOI requests under its issue by embedding."""
    req_by_issue = defaultdict(list)
    for r in doc["requests"]:
        req_by_issue[r["primary_issue"]].append(r)
    req_texts, req_ids = [], []
    for iid, rs in req_by_issue.items():
        for r in rs:
            req_ids.append(r["request_id"])
            req_texts.append(f"{r['text']}. Topics: {', '.join(r['topics'])}")
    req_vec = dict(zip(req_ids, embed_batch(req_texts)))
    # flatten positions needing responses
    flat = []
    for b in bundles:
        for p in b["positions"]:
            if not p["issue_id"] or p["issue_id"] not in req_by_issue:
                continue
            texts = []
            if p.get("recommendation"):
                texts.append(p["recommendation"]["quote"])
            for a in p.get("arguments") or []:
                if a.get("claim_span"):
                    texts.append(a["claim_span"]["quote"])
            if not texts:
                continue
            flat.append((b, p, " ".join(texts)[:2500]))
    if flat:
        pos_vecs = embed_batch([x[2] for x in flat])
        for (b, p, _), pv in zip(flat, pos_vecs):
            scored = []
            for r in req_by_issue.get(p["issue_id"], []):
                scored.append((cos(pv, req_vec[r["request_id"]]), r["request_id"]))
            scored.sort(reverse=True)
            for score, rid in scored[:2]:
                if score >= 0.30:
                    resp = {
                        "request_id": rid,
                        "position_id": p["position_id"],
                        "confidence": round(score, 3),
                        "basis": "embedding",
                        "review_status": "prefill",
                    }
                    p["responses"].append(resp)
                    b["responses"].append(resp)
            for ask in b["asks"]:
                if ask["position_id"] == p["position_id"]:
                    ask["responses"] = [r["request_id"] for r in p["responses"]]
    # Wi-Fi enrichment claims carry LLM-authored responses
    for b in bundles:
        if not b.get("enrichment"):
            continue
        for c in b["enrichment"]["claims"]:
            for r in c.get("responses") or []:
                b["responses"].append({
                    "request_id": r["request_id"],
                    "claim_id": c["claim_id"],
                    "confidence": r.get("confidence", 0.8),
                    "basis": "llm_adjudicated",
                    "reason": r.get("reason", ""),
                    "review_status": "prefill",
                })


def validate(doc, bundles, manifest):
    req_ids = {r["request_id"] for r in doc["requests"]}
    issue_ids = {i["issue_id"] for i in doc["issues"]}
    chunk_ids = {c["chunk_id"] for c in []}
    warnings = []
    totals = Counter()
    unknown_issues = Counter()
    for b in bundles:
        sid = b["submission_id"]
        chunks = {c["chunk_id"] for c in b["source_chunks"]}
        totals["positions"] += len(b["positions"])
        totals["arguments"] += sum(len(p["arguments"]) for p in b["positions"])
        totals["evidence"] += sum(len(a["evidence_spans"]) for p in b["positions"]
                                  for a in p["arguments"])
        totals["asks"] += len(b["asks"])
        totals["responses"] += len(b["responses"])
        for p in b["positions"]:
            if p["issue_id"] not in issue_ids:
                unknown_issues[p["issue_id"]] += 1
            for a in p["arguments"]:
                for span in [a.get("claim_span")] + (a.get("evidence_spans") or []):
                    if span and span.get("chunk_id") not in chunks:
                        warnings.append(f"{sid}: chunk {span.get('chunk_id')} not in source_chunks")
            for r in p["responses"]:
                if r["request_id"] not in req_ids:
                    warnings.append(f"{sid}: response {r['request_id']} not in NOI requests")
        for r in b["responses"]:
            if r["request_id"] not in req_ids:
                warnings.append(f"{sid}: response {r['request_id']} not in NOI requests")
    manifest["totals"] = dict(totals)
    manifest["validation"] = {
        "filings": len(bundles),
        "unknown_issue_ids": dict(unknown_issues),
        "warnings": warnings[:50],
        "warning_count": len(warnings),
        "expected_positions": 383,
        "expected_arguments": 1349,
        "expected_evidence": 840,
    }
    return manifest


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "document").mkdir(exist_ok=True)
    (OUT / "filings").mkdir(exist_ok=True)
    print("[v3] building NOI document bundle")
    doc = build_document()
    (OUT / "document/noi-25-110.document.json").write_text(
        json.dumps(doc, indent=2, ensure_ascii=False))
    print(f"  {len(doc['requests'])} requests, {len(doc['issues'])} issues, "
          f"{len(doc['subissues'])} sub-issues, {len(doc['paragraphs'])} paragraphs")

    bundles = []
    for path in sorted(GOLD.glob("*.gold.json")):
        sid = path.name.split(".")[0]
        print(f"[v3] {sid}")
        b = build_filing(path, doc)
        bundles.append(b)
    print("[v3] mapping responses …")
    attach_responses(bundles, doc)
    for b in bundles:
        (OUT / "filings" / f"{b['submission_id']}.filing.json").write_text(
            json.dumps(b, indent=2, ensure_ascii=False))

    manifest = {
        "schema_version": "3.0",
        "generated_at": NOW,
        "document_bundle": "document/noi-25-110.document.json",
        "filing_bundles": [f"filings/{b['submission_id']}.filing.json" for b in bundles],
        "documents": [{
            "submission_id": b["submission_id"],
            "filer": b["document"]["filer"],
            "doc_type": b["document"]["doc_type"],
            "review_status": b["document"]["review_status"],
            "positions": len(b["positions"]),
            "arguments": sum(len(p["arguments"]) for p in b["positions"]),
            "evidence": sum(len(a["evidence_spans"]) for p in b["positions"] for a in p["arguments"]),
            "asks": len(b["asks"]),
            "responses": len(b["responses"]),
            "memo_available": b["review"]["memo_available"],
            "needs_enrichment": b["document"]["needs_enrichment"],
        } for b in bundles],
    }
    manifest = validate(doc, bundles, manifest)
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))

    print("\n=== v3 summary ===")
    print(f"document: {len(doc['requests'])} requests, {len(doc['issues'])} issues")
    print(f"filings: {len(bundles)}")
    print("totals:", manifest["totals"])
    print("validation:", manifest["validation"]["filings"],
          "warnings", manifest["validation"]["warning_count"],
          "unknown issues", manifest["validation"]["unknown_issue_ids"])
    print(f"output: {OUT}")


if __name__ == "__main__":
    main()