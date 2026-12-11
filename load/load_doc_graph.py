"""Load the ECFS document-triage graph into Neo4j (Aura-compatible labels).

Isolated namespace: every node carries :FCCDocGraph plus a specific FDG* label.
Loads NOI 25-110, UWB 26-245, Auction 115, 2022 QRR, and the Wi-Fi Alliance
ex parte comment, with request/issue/paragraph/proposed-rule/claim layers.

Idempotent: deletes only :FCCDocGraph nodes first, then MERGEs.
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))

from lib.graph import run, run_write  # noqa: E402
from lib.llm import embed  # noqa: E402
from sandbox.triage import parse_paragraphs  # noqa: E402

DATA = Path("/mnt/data/_ECFS_")
ENRICH = DATA / "enrichment"
SANDBOX = DATA / "sandbox"

DOCS = [
    {
        "doc_id": "noi-25-110",
        "text": ENRICH / "25-110/noi.txt",
        "issues": ENRICH / "25-110/issues.json",
        "triage": SANDBOX / "triage-25-110/triage.json",
        "title": "Notice of Inquiry — Promoting PNT Technologies and Solutions (FCC 25-20)",
        "doc_type": "NOI", "docket": "25-110", "date": "2025-03-27",
        "bureau": "Wireless Telecommunications Bureau / OET",
    },
    {
        "doc_id": "uwb-26-245",
        "text": ENRICH / "uwb-26-245/nprm_body_numbered.txt",
        "issues": ENRICH / "uwb-26-245/uwb_issues.json",
        "triage": SANDBOX / "triage-uwb-26-245/triage.json",
        "title": "Unleashing the Power of Unlicensed Ultra-Wideband Devices (FCC 26-66)",
        "doc_type": "NPRM", "docket": "26-245", "date": "2026-11-02",
        "bureau": "Office of Engineering and Technology / WTB",
    },
    {
        "doc_id": "au-26-191",
        "text": ENRICH / "au-26-191/au_clean.txt",
        "issues": ENRICH / "au-26-191/au_issues.json",
        "triage": SANDBOX / "triage-au-26-191/triage.json",
        "title": "Auction 115 — Upper C-Band Competitive Bidding Procedures (FCC 26-66 / DA 26-769)",
        "doc_type": "NPRM/Auction Procedures", "docket": "26-191", "date": "2026-08-03",
        "bureau": "Office of Economics and Analytics / WTB",
    },
    {
        "doc_id": "qrr-22-459",
        "text": ENRICH / "qrr-22-459/qrr_clean.txt",
        "issues": ENRICH / "qrr-22-459/qrr_issues.json",
        "triage": SANDBOX / "triage-qrr-22-459/triage.json",
        "title": "2022 Quadrennial Regulatory Review — Broadcast Ownership Rules (FCC 25-64)",
        "doc_type": "NPRM", "docket": "22-459", "date": "2025-11-17",
        "bureau": "Media Bureau",
    },
]

WIFI_DOC = {
    "doc_id": "wifi-1042817716000",
    "title": "Written Ex Parte Communication — Wi-Fi Alliance / Plum Consulting",
    "doc_type": "LETTER/EX_PARTE", "docket": "25-110", "date": "2025-04-28",
    "bureau": "Wireless Telecommunications Bureau",
    "filer": "Wi-Fi Alliance", "author": "Plum Consulting",
}

CONSTRAINTS = [
    "CREATE CONSTRAINT fdg_doc IF NOT EXISTS FOR (n:FDGDocument) REQUIRE n.doc_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_para IF NOT EXISTS FOR (n:FDGParagraph) REQUIRE n.paragraph_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_issue IF NOT EXISTS FOR (n:FDGIssue) REQUIRE n.issue_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_subissue IF NOT EXISTS FOR (n:FDGSubIssue) REQUIRE n.subissue_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_request IF NOT EXISTS FOR (n:FDGRequest) REQUIRE n.request_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_rule IF NOT EXISTS FOR (n:FDGProposedRule) REQUIRE n.rule_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_claim IF NOT EXISTS FOR (n:FDGClaim) REQUIRE n.claim_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_entity IF NOT EXISTS FOR (n:FDGEntity) REQUIRE n.entity_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_evidence IF NOT EXISTS FOR (n:FDGEvidence) REQUIRE n.evidence_id IS UNIQUE",
    "CREATE CONSTRAINT fdg_proceeding IF NOT EXISTS FOR (n:FDGProceeding) REQUIRE n.docket IS UNIQUE",
    "CREATE INDEX fdg_issue_name IF NOT EXISTS FOR (n:FDGIssue) ON (n.name)",
    "CREATE INDEX fdg_req_text IF NOT EXISTS FOR (n:FDGRequest) ON (n.text)",
    "CREATE INDEX fdg_req_issue IF NOT EXISTS FOR (n:FDGRequest) ON (n.primary_issue)",
]


def batch(rows, size=500):
    for i in range(0, len(rows), size):
        yield rows[i:i + size]


def bnode(label, key, rows):
    for chunk in batch(rows):
        run_write(
            f"UNWIND $rows AS row MERGE (n:FCCDocGraph:{label} "
            f"{{{key}: row.{key}}}) SET n += row", rows=chunk)


def bedge(rel, from_label, from_key, to_label, to_key, rows, props=False):
    for chunk in batch(rows):
        prop_set = " SET r += row.props" if props else ""
        run_write(
            f"UNWIND $rows AS row "
            f"MATCH (a:{from_label} {{{from_key}: row.from_id}}) "
            f"MATCH (b:{to_label} {{{to_key}: row.to_id}}) "
            f"MERGE (a)-[r:{rel}]->(b){prop_set}", rows=chunk)


def paragraphs_for(doc):
    text = Path(doc["text"]).read_text(errors="replace")
    parsed = {p["para"]: p["text"] for p in parse_paragraphs(text)}
    maxp = max(parsed) if parsed else 0
    return [
        {"paragraph_id": f"{doc['doc_id']}:{p}", "doc_id": doc["doc_id"],
         "para": p, "text": parsed.get(p, "")}
        for p in range(1, maxp + 1)
    ]


def issues_for(doc):
    issues = json.loads(Path(doc["issues"]).read_text())
    triage = json.loads(Path(doc["triage"]).read_text())
    totals = {i["issue_id"]: i["total"] for i in triage["summary"]["issues"]}
    out = []
    for i in issues:
        start = int(i.get("para_start", i.get("noi_para", 1)))
        end = int(i.get("para_end", i.get("noi_para", start)))
        total = totals.get(i["issue_id"], 0)
        kind = "informational" if total == 0 else "substantive"
        if total == 0 and i.get("category") == "procedural":
            kind = "procedural"
        out.append({
            "issue_id": i["issue_id"], "doc_id": doc["doc_id"],
            "name": i.get("name", ""), "category": i.get("category", "other"),
            "description": i.get("description", ""), "quote": i.get("quote", ""),
            "para_start": start, "para_end": end,
            "noi_para": int(i.get("noi_para", start)),
            "kind": kind, "has_asks": total > 0, "request_count": total,
            "source": "curated" if doc["doc_id"] in ("noi-25-110",) else "derived",
        })
    return out


def requests_for(doc):
    triage = json.loads(Path(doc["triage"]).read_text())
    out = []
    for r in triage["requests"]:
        p = r.get("para")
        out.append({
            "request_id": f"{doc['doc_id']}:{r['id']}",
            "doc_id": doc["doc_id"], "text": r.get("text", ""),
            "quote": r.get("quote", ""), "modality": r.get("modality", "other"),
            "question_type": r.get("question_type", "other"),
            "topics": r.get("topics") or [], "para": p,
            "paragraph_id": f"{doc['doc_id']}:{p}" if p is not None else None,
            "primary_issue": r.get("primary_issue"),
            "confidence": round(float(r.get("primary_score") or 0.0), 3),
            "anchor": r.get("anchor", ""),
            "multi_issue": bool(r.get("multi_issue")),
            "quote_valid": bool(r.get("quote_valid", True)),
            "review_status": "prefill",
        })
    return out


def subissues_for(doc, reqs):
    by_issue = defaultdict(list)
    for r in reqs:
        by_issue[r["primary_issue"]].append(r)
    out = []
    for issue_id, rs in by_issue.items():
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
            out.append({
                "subissue_id": f"{issue_id}:S{n:02d}",
                "issue_id": issue_id, "doc_id": doc["doc_id"],
                "name": (k.title() if k != "other" else "Other"),
                "request_ids": [x["request_id"] for x in v],
            })
    return out


def wr(cypher, **params):
    return run_write(cypher, **params)


def main():
    print("[load] clearing previous :FCCDocGraph …")
    run_write("MATCH (n:FCCDocGraph) DETACH DELETE n")
    for stmt in CONSTRAINTS:
        run(stmt)

    all_docs, all_paras, all_issues, all_requests = [], [], [], []
    all_subissues, all_rules, all_rule_links = [], [], []
    all_asks, all_in_para, all_covers, all_partof = [], [], [], []

    for doc in DOCS:
        print(f"[load] {doc['doc_id']}")
        all_docs.append({k: doc[k] for k in
                         ("doc_id", "title", "doc_type", "docket", "date", "bureau")}
                        | {"source": str(doc["text"])})
        paras = paragraphs_for(doc)
        issues = issues_for(doc)
        reqs = requests_for(doc)
        subs = subissues_for(doc, reqs)
        all_paras += paras
        all_issues += issues
        all_requests += reqs
        all_subissues += subs

        para_ids = {p["paragraph_id"] for p in paras}
        issue_ids = {i["issue_id"] for i in issues}
        for i in issues:
            for p in range(i["para_start"], i["para_end"] + 1):
                pid = f"{doc['doc_id']}:{p}"
                if pid in para_ids:
                    all_covers.append({"from_id": i["issue_id"], "to_id": pid})
        for r in reqs:
            if r["paragraph_id"] in para_ids:
                all_in_para.append({"from_id": r["request_id"],
                                    "to_id": r["paragraph_id"]})
            if r["primary_issue"] in issue_ids:
                all_asks.append({"from_id": r["request_id"],
                                 "to_id": r["primary_issue"],
                                 "props": {"confidence": r["confidence"],
                                           "review_status": "prefill"}})
        # secondary issues for genuinely multi-issue requests
        triage = json.loads(Path(doc["triage"]).read_text())
        by_id = {x["request_id"]: x for x in
                 [{"request_id": f"{doc['doc_id']}:{r['id']}", **r}
                  for r in triage["requests"]]}
        for r in triage["requests"]:
            if not r.get("multi_issue"):
                continue
            rid = f"{doc['doc_id']}:{r['id']}"
            for c in (r.get("candidates") or [])[1:]:
                if c["issue_id"] in issue_ids and c["score"] >= (r.get("primary_score", 0) - 0.05):
                    all_asks.append({"from_id": rid, "to_id": c["issue_id"],
                                     "props": {"confidence": round(c["score"], 3),
                                               "review_status": "prefill"}})
        # proposals
        for r in reqs:
            if r["modality"] in ("propose_rule", "propose_action"):
                rid = r["request_id"]
                rule = {
                    "rule_id": f"{rid}:PR", "doc_id": doc["doc_id"],
                    "target": r["primary_issue"], "change_type": r["modality"],
                    "text": r["text"], "request_id": rid, "source": "request",
                }
                all_rules.append(rule)
                all_rule_links.append({"req": rid, "rule": rule["rule_id"],
                                       "issue": r["primary_issue"]})
        # subissues
        for s in subs:
            all_partof.append({"from_id": s["subissue_id"], "to_id": s["issue_id"]})
            for rid in s["request_ids"]:
                all_partof.append({"from_id": rid, "to_id": s["subissue_id"]})

    # UWB Part 15 amendments
    print("[load] UWB Part 15 amendments")
    uwb_text = (ENRICH / "uwb-26-245/nprm_clean.txt").read_text(errors="replace")
    uwb_map = {
        "15.503": "UWB:I01", "15.505": "UWB:I02", "15.509": "UWB:I06",
        "15.510": "UWB:I06", "15.511": "UWB:I06", "15.513": "UWB:I06",
        "15.521": "UWB:I13", "15.525": "UWB:I04",
    }
    for line in uwb_text.splitlines():
        s = line.strip()
        m = re.match(r"^(\d+)\.\s+(Amend|Remove|Revise|Add|Reserve)\b.*?"
                     r"(Sec(?:tion)?\.?\s*15\.\d+[a-z]?)", s, re.I)
        if not m:
            continue
        target = re.sub(r"\s+", " ", m.group(3))
        sec = target.split()[-1]
        rule = {
            "rule_id": f"uwb-26-245:PR{int(m.group(1)):02d}",
            "doc_id": "uwb-26-245", "target": target,
            "change_type": m.group(2).lower(), "text": s,
            "source": "part15_amendment",
        }
        all_rules.append(rule)
        if sec in uwb_map:
            all_rule_links.append({"req": None, "rule": rule["rule_id"],
                                   "issue": uwb_map[sec]})

    # QRR rule reviews
    qrr_reviews = [
        ("qrr-22-459:PR:radio", "Local Radio Ownership Rule", "QRR:I02"),
        ("qrr-22-459:PR:tv", "Local Television Ownership Rule", "QRR:I05"),
        ("qrr-22-459:PR:dual", "Dual Network Rule", "QRR:I08"),
    ]
    for rid, target, issue in qrr_reviews:
        all_rules.append({"rule_id": rid, "doc_id": "qrr-22-459",
                          "target": target, "change_type": "review",
                          "text": f"Review whether the {target} remains necessary "
                                  f"or should be modified or repealed.",
                          "source": "rule_review"})
        all_rule_links.append({"req": None, "rule": rid, "issue": issue})

    # ---- write core nodes
    print("[load] nodes")
    bnode("FDGDocument", "doc_id", all_docs)
    bnode("FDGParagraph", "paragraph_id", all_paras)
    bnode("FDGIssue", "issue_id", all_issues)
    bnode("FDGRequest", "request_id", all_requests)
    bnode("FDGSubIssue", "subissue_id",
          [{k: v for k, v in s.items() if k != "request_ids"} for s in all_subissues])
    bnode("FDGProposedRule", "rule_id", all_rules)

    # ---- edges
    print("[load] edges")
    bedge("HAS_PARAGRAPH", "FDGDocument", "doc_id", "FDGParagraph", "paragraph_id",
          [{"from_id": d["doc_id"], "to_id": p["paragraph_id"]}
           for d in all_docs for p in all_paras if p["doc_id"] == d["doc_id"]])
    bedge("IN_PARAGRAPH", "FDGRequest", "request_id", "FDGParagraph", "paragraph_id",
          all_in_para)
    bedge("ASKS_ABOUT", "FDGRequest", "request_id", "FDGIssue", "issue_id",
          all_asks, props=True)
    bedge("COVERS_PARAGRAPH", "FDGIssue", "issue_id", "FDGParagraph", "paragraph_id",
          all_covers)
    bedge("ASKED_IN", "FDGIssue", "issue_id", "FDGParagraph", "paragraph_id",
          [{"from_id": i["issue_id"],
            "to_id": f"{i['doc_id']}:{i['noi_para']}"} for i in all_issues])
    bedge("HAS_SUBISSUE", "FDGIssue", "issue_id", "FDGSubIssue", "subissue_id",
          [{"from_id": s["issue_id"], "to_id": s["subissue_id"]}
           for s in all_subissues])
    bedge("PART_OF", "FDGRequest", "request_id", "FDGSubIssue", "subissue_id",
          [{"from_id": rid, "to_id": s["subissue_id"]}
           for s in all_subissues for rid in s["request_ids"]])
    bedge("PART_OF", "FDGSubIssue", "subissue_id", "FDGIssue", "issue_id",
          [{"from_id": s["subissue_id"], "to_id": s["issue_id"]}
           for s in all_subissues])
    # proposed rules
    bedge("PROPOSES", "FDGRequest", "request_id", "FDGProposedRule", "rule_id",
          [{"from_id": l["req"], "to_id": l["rule"]}
           for l in all_rule_links if l["req"]])
    bedge("HAS_PROPOSED_RULE", "FDGIssue", "issue_id", "FDGProposedRule", "rule_id",
          [{"from_id": l["issue"], "to_id": l["rule"]}
           for l in all_rule_links if l["issue"]])
    bedge("HAS_PROPOSED_RULE", "FDGDocument", "doc_id", "FDGProposedRule", "rule_id",
          [{"from_id": d["doc_id"], "to_id": r["rule_id"]}
           for d in all_docs for r in all_rules if r["doc_id"] == d["doc_id"]])

    # IRFA restatement edges (Auction I26 -> earlier proposals)
    print("[load] auction IRFA RESTATES")
    triage_au = json.loads((SANDBOX / "triage-au-26-191/triage.json").read_text())
    i26 = [r for r in triage_au["requests"] if r["primary_issue"] == "AU:I26"]
    earlier = [r for r in triage_au["requests"]
               if r["modality"] in ("propose_rule", "propose_action")
               and r["primary_issue"] != "AU:I26"]
    stop = set("the a an of to and or in on for with by from as is are be this that "
               "we our it its at least more less than such not no".split())
    def toks(t):
        return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in stop}
    restates = []
    for r in i26:
        rt = toks(r["text"])
        best, bestj = None, 0.0
        for q in earlier:
            qt = toks(q["text"])
            j = len(rt & qt) / max(1, len(rt | qt))
            if j > bestj:
                best, bestj = q, j
        if best and bestj >= 0.42:
            restates.append({"from_id": f"au-26-191:{r['id']}",
                             "to_id": f"au-26-191:{best['id']}"})
    bedge("RESTATES", "FDGRequest", "request_id", "FDGRequest", "request_id",
          restates)
    print(f"  {len(restates)} RESTATES edges")

    # ---- Wi-Fi
    print("[load] Wi-Fi comment")
    wifi_graph = json.loads(
        (SANDBOX / "1042817716000-thinking/graph.json").read_text())
    mapping = json.loads((SANDBOX / "wifi_noi_mapping.json").read_text())
    wifi_nodes = wifi_graph["nodes"]
    by_raw = {n["id"]: n for n in wifi_nodes}
    prefix = "wifi-1042817716000:"
    entities = []
    for n in wifi_nodes:
        entities.append({
            "entity_id": prefix + n["id"], "doc_id": WIFI_DOC["doc_id"],
            "name": n.get("name", ""), "entity_type": n.get("type", "Other"),
            "subtype": n.get("subtype", ""),
            "description": n.get("description", ""),
            "aliases": n.get("aliases") or [],
            "claim_kind": n.get("claim_kind", ""),
            "is_claim": bool(n.get("claimish")),
        })
    bnode("FDGEntity", "entity_id", entities)
    claims = [n for n in wifi_nodes if n.get("claimish")]
    claim_rows = [{"entity_id": prefix + n["id"], "claim_id": prefix + n["id"],
                   "text": n.get("name", ""),
                   "kind": n.get("claim_kind") or n.get("type", "Claim")}
                  for n in claims]
    for chunk in batch(claim_rows):
        wr("UNWIND $rows AS row MATCH (e:FDGEntity {entity_id: row.entity_id}) "
           "SET e:FDGClaim SET e.claim_id=row.claim_id, e.text=row.text, "
           "e.kind=row.kind", rows=chunk)
    for kind, label in (("assum", "FDGAssumption"), ("recommend", "FDGRecommendation")):
        rows = [r for r in claim_rows
                if r["kind"].lower().startswith(kind)]
        for chunk in batch(rows):
            wr(f"UNWIND $rows AS row MATCH (e:FDGEntity {{entity_id: row.entity_id}}) "
               f"SET e:{label}", rows=chunk)

    # evidence
    evidence_rows, evidence_links = [], []
    for n in claims:
        for i, ev in enumerate(n.get("evidence") or [], 1):
            eid = f"{prefix}{n['id']}:EV{i:02d}"
            evidence_rows.append({
                "evidence_id": eid, "doc_id": WIFI_DOC["doc_id"],
                "quote": ev.get("quote", ""), "chunk_id": ev.get("chunk_id"),
                "page": ev.get("page")})
            evidence_links.append({"from_id": prefix + n["id"], "to_id": eid})
    bnode("FDGEvidence", "evidence_id", evidence_rows)
    bedge("EVIDENCED_BY", "FDGClaim", "claim_id", "FDGEvidence", "evidence_id",
          evidence_links)

    # Wi-Fi document + proceeding + org links
    wifi_doc_rows = [{k: WIFI_DOC[k] for k in
                      ("doc_id", "title", "doc_type", "docket", "date", "bureau")}
                     | {"filer": WIFI_DOC["filer"], "author": WIFI_DOC["author"],
                        "source": "gold/25-110-paragraph/1042817716000"}]
    bnode("FDGDocument", "doc_id", wifi_doc_rows)
    # proceeding nodes
    proceedings = [{"docket": d, "name": d} for d in
                   ["25-110", "26-245", "26-191", "22-459"]]
    bnode("FDGProceeding", "docket", proceedings)
    all_doc_ids = [d["doc_id"] for d in all_docs] + [WIFI_DOC["doc_id"]]
    all_dockets = {d["doc_id"]: d["docket"] for d in all_docs}
    all_dockets[WIFI_DOC["doc_id"]] = WIFI_DOC["docket"]
    bedge("IN_PROCEEDING", "FDGDocument", "doc_id", "FDGProceeding", "docket",
          [{"from_id": did, "to_id": all_dockets[did]} for did in all_doc_ids])

    # claim ASSERTED_IN wifi doc
    bedge("ASSERTED_IN", "FDGClaim", "claim_id", "FDGDocument", "doc_id",
          [{"from_id": prefix + n["id"], "to_id": WIFI_DOC["doc_id"]}
           for n in claims])

    # about / challenges / asserted_by from the Wi-Fi graph
    about_links, challenge_links, asserted_links = [], [], []
    for n in claims:
        for target in n.get("about_ids") or []:
            if target in by_raw:
                about_links.append({"from_id": prefix + n["id"],
                                    "to_id": prefix + target})
    for e in wifi_graph["edges"]:
        if e["source"] not in by_raw or e["target"] not in by_raw:
            continue
        if e["relation"] == "CHALLENGES":
            challenge_links.append({"from_id": prefix + e["source"],
                                    "to_id": prefix + e["target"]})
        elif e["relation"] == "ASSERTED_BY":
            asserted_links.append({"from_id": prefix + e["source"],
                                   "to_id": prefix + e["target"]})
    bedge("ABOUT", "FDGClaim", "claim_id", "FDGEntity", "entity_id", about_links)
    bedge("CHALLENGES", "FDGClaim", "claim_id", "FDGEntity", "entity_id", challenge_links)
    bedge("ASSERTED_BY", "FDGClaim", "claim_id", "FDGEntity", "entity_id", asserted_links)

    # document authorship/attachment
    name_to_entity = {e["name"]: e["entity_id"] for e in entities}
    links = []
    if "Wi-Fi Alliance" in name_to_entity:
        links.append({"from_id": WIFI_DOC["doc_id"],
                      "to_id": name_to_entity["Wi-Fi Alliance"]})
        bedge("SUBMITTED_BY", "FDGDocument", "doc_id", "FDGEntity", "entity_id", links)
    links = []
    if "Plum Consulting" in name_to_entity:
        links.append({"from_id": WIFI_DOC["doc_id"],
                      "to_id": name_to_entity["Plum Consulting"]})
        bedge("AUTHORED_BY", "FDGDocument", "doc_id", "FDGEntity", "entity_id", links)
    links = []
    if "Plum Report" in name_to_entity:
        links.append({"from_id": WIFI_DOC["doc_id"],
                      "to_id": name_to_entity["Plum Report"]})
        bedge("HAS_ATTACHMENT", "FDGDocument", "doc_id", "FDGEntity", "entity_id", links)

    # claims -> NOI issues (LLM mapping)
    claim_issue = []
    for m in mapping["mappings"]:
        cid = prefix + m["claim_id"]
        for iid in m["issue_ids"]:
            claim_issue.append({"from_id": cid, "to_id": iid,
                                "props": {"confidence": m.get("confidence", 0.8),
                                          "review_status": "prefill"}})
    bedge("ON_ISSUE", "FDGClaim", "claim_id", "FDGIssue", "issue_id",
          claim_issue, props=True)

    # claims -> NOI requests (top-2 per mapped issue by embedding)
    print("[load] Wi-Fi claim -> NOI request edges")
    noi_triage = json.loads((SANDBOX / "triage-25-110/triage.json").read_text())
    noi_reqs = [{"request_id": f"noi-25-110:{r['id']}", **r}
                for r in noi_triage["requests"]]
    req_by_issue = defaultdict(list)
    for r in noi_reqs:
        req_by_issue[r["primary_issue"]].append(r)
    claim_texts = [by_raw[m["claim_id"]]["name"] for m in mapping["mappings"]]
    req_texts = [r["text"] for r in noi_reqs]
    cvecs = embed(claim_texts)
    rvecs = embed(req_texts)
    rvec_by_id = {r["request_id"]: v for r, v in zip(noi_reqs, rvecs)}

    def cos(a, b):
        d = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        return d / (na * nb) if na and nb else 0.0

    responds = []
    for m, cv in zip(mapping["mappings"], cvecs):
        for iid in m["issue_ids"]:
            scored = sorted(((cos(cv, rvec_by_id[r["request_id"]]), r)
                             for r in req_by_issue.get(iid, [])), reverse=True)
            for score, r in scored[:2]:
                if score >= 0.30:
                    responds.append({
                        "from_id": prefix + m["claim_id"],
                        "to_id": r["request_id"],
                        "props": {"confidence": round(score * m.get("confidence", 0.8), 2),
                                  "review_status": "prefill"}})
    bedge("RESPONDS_TO", "FDGClaim", "claim_id", "FDGRequest", "request_id",
          responds, props=True)
    print(f"  {len(responds)} claim->request RESPONDS_TO edges")

    # ---- summary
    print("\n[load] node counts")
    for row in run("MATCH (n:FCCDocGraph) RETURN labels(n) AS labels, count(*) AS c "
                   "ORDER BY c DESC"):
        print("  ", row["labels"], row["c"])
    print("\n[load] relationship counts")
    for row in run("MATCH (a:FCCDocGraph)-[r]->(b:FCCDocGraph) "
                   "RETURN type(r) AS t, count(*) AS c ORDER BY c DESC LIMIT 25"):
        print("  ", row["t"], row["c"])


if __name__ == "__main__":
    main()