"""Load one or more v3 filing bundles into Neo4j under :FCCDocGraphV3.

Design goals:
  - namespace all filing-scoped IDs
  - preserve unresolved mentions as FDG3Mention nodes (no silent drops)
  - load canonical entities + mention resolution edges
  - load document attribution (filer/author/attachment/signatory/addressee)
  - load selected responses; candidates separately
  - load freewheel relations (entity/claim layer) with a relation whitelist
  - bridge to the main ECFS Filing/Proceeding
  - run a QA gate for orphans / unresolved / duplicates / dangling refs
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.graph import run, run_write  # noqa: E402
from lib.roles import canonical_role  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
DOC = json.loads((V3 / "document/noi-25-110.document.json").read_text())
NS = "FCCDocGraphV3"
REL_WHITELIST = {
    "MENTIONS", "AUTHORED", "USES_BAND", "CITES", "REGULATES", "PART_OF",
    "ASSUMES", "OPERATES_IN", "INTERFERES_WITH", "BASED_ON", "HAS_METRIC",
    "EVIDENCED_BY", "COMPARES_TO", "HAS_ROLE", "ATTACHED_TO", "REFERENCES",
    "REQUESTS", "PROPOSES", "AFFECTS", "SUPPORTS", "SUBMITTED_BY",
    "RECEIVED_BY", "REPRESENTS", "MODELS", "PRODUCES", "DEPENDS_ON", "ABOUT",
    "ON_BEHALF_OF",
}
GLOBAL_TYPES = {"Organization", "Person", "Technology", "SpectrumBand",
                "Standard", "LegalAuthority", "Proceeding"}
SHARED_TYPES = {"Document"}


def bnode(label, key, rows, extra=""):
    for i in range(0, len(rows), 500):
        run_write(f"UNWIND $rows AS row MERGE (n:{NS}:{label} {{{key}: row.{key}}}) "
                  f"SET n += row {extra}", rows=rows[i:i + 500])


def bedge(rel, from_label, from_key, to_label, to_key, rows, props=True):
    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]
        if props:
            chunk = [dict(r, props=(r.get("props") or {})) for r in chunk]
        p = " SET r += row.props" if props else ""
        run_write(
            f"UNWIND $rows AS row "
            f"MATCH (a:{NS}:{from_label} {{{from_key}: row.from_id}}) "
            f"MATCH (b:{NS}:{to_label} {{{to_key}: row.to_id}}) "
            f"MERGE (a)-[r:{rel}]->(b){p}", rows=chunk)


def match_node(alias, node_id, where="WHERE"):
    return (f"MATCH ({alias}:{NS}) WHERE {alias}.claim_id=$id OR "
            f"{alias}.entity_id=$id OR {alias}.mention_id=$id")


def load_document():
    print("[load] document bundle")
    d = DOC["document"]
    bnode("FDG3Document", "doc_id", [d])
    bnode("FDG3Paragraph", "paragraph_id",
          [{"paragraph_id": p["paragraph_id"], "doc_id": d["doc_id"],
            "para": p["para"], "text": p["text"]} for p in DOC["paragraphs"]])
    issues = []
    for i in DOC["issues"]:
        issues.append({**i, "doc_id": d["doc_id"]})
    bnode("FDG3Issue", "issue_id", issues)
    bnode("FDG3SubIssue", "subissue_id", DOC["subissues"])
    requests = []
    for r in DOC["requests"]:
        requests.append({**r, "doc_id": d["doc_id"]})
    bnode("FDG3Request", "request_id", requests)
    # edges
    bedge("HAS_PARAGRAPH", "FDG3Document", "doc_id", "FDG3Paragraph", "paragraph_id",
          [{"from_id": d["doc_id"], "to_id": p["paragraph_id"]} for p in DOC["paragraphs"]])
    bedge("HAS_ISSUE", "FDG3Document", "doc_id", "FDG3Issue", "issue_id",
          [{"from_id": d["doc_id"], "to_id": i["issue_id"]} for i in DOC["issues"]])
    bedge("ASKED_IN", "FDG3Issue", "issue_id", "FDG3Paragraph", "paragraph_id",
          [{"from_id": i["issue_id"], "to_id": f"noi-25-110:{i['noi_para']}"}
           for i in DOC["issues"]])
    covers = []
    for i in DOC["issues"]:
        for p in range(i["para_start"], i["para_end"] + 1):
            covers.append({"from_id": i["issue_id"], "to_id": f"noi-25-110:{p}"})
    bedge("COVERS_PARAGRAPH", "FDG3Issue", "issue_id", "FDG3Paragraph", "paragraph_id", covers)
    bedge("IN_PARAGRAPH", "FDG3Request", "request_id", "FDG3Paragraph", "paragraph_id",
          [{"from_id": r["request_id"], "to_id": r["paragraph_id"]} for r in DOC["requests"] if r.get("paragraph_id")])
    asks = []
    for r in DOC["requests"]:
        for iid in [r["primary_issue"]] + list(r.get("secondary_issues") or []):
            asks.append({"from_id": r["request_id"], "to_id": iid,
                         "props": {"confidence": r.get("confidence", 0),
                                   "review_status": "prefill"}})
    bedge("ASKS_ABOUT", "FDG3Request", "request_id", "FDG3Issue", "issue_id", asks)
    bedge("HAS_SUBISSUE", "FDG3Issue", "issue_id", "FDG3SubIssue", "subissue_id",
          [{"from_id": s["issue_id"], "to_id": s["subissue_id"]} for s in DOC["subissues"]])
    bedge("PART_OF", "FDG3Request", "request_id", "FDG3SubIssue", "subissue_id",
          [{"from_id": rid, "to_id": s["subissue_id"]}
           for s in DOC["subissues"] for rid in s["request_ids"]])


def load_filing(b):
    sid = b["submission_id"]; d = b["document"]; e = b["enrichment"]
    doc_id = d["doc_id"]
    print(f"[load] filing {sid}")
    bnode("FDG3Document", "doc_id", [{
        "doc_id": doc_id, "submission_id": sid, "graph_doc_id": b.get("graph_doc_id"),
        "title": d.get("title"), "doc_type": d.get("doc_type"),
        "docket": d.get("docket"), "date": d.get("date"), "filer": d.get("filer"),
        "author": d.get("author"), "attachment": d.get("attachment"),
        "bureau": d.get("bureau"), "review_status": d.get("review_status"),
        "needs_enrichment": d.get("needs_enrichment"),
    }])
    bnode("FDG3Proceeding", "docket", [{"docket": d.get("docket", "25-110"),
                                       "name": d.get("docket", "25-110")}])
    # chunks
    bnode("FDG3Chunk", "chunk_id", [{
        "chunk_id": f"{sid}:{c['chunk_id']}", "doc_id": doc_id,
        "local_chunk_id": c["chunk_id"], "page": c.get("page"),
        "text": c.get("text", ""), "part": c.get("part"),
    } for c in b["source_chunks"]])
    bedge("HAS_CHUNK", "FDG3Document", "doc_id", "FDG3Chunk", "chunk_id",
          [{"from_id": doc_id, "to_id": f"{sid}:{c['chunk_id']}"}
           for c in b["source_chunks"]])
    # canonical entities + mentions
    canon = {}
    for local, m in e["entity_map"].items():
        if m.get("canonical_id") and m["canonical_id"] not in canon:
            cid = m["canonical_id"]
            etype = m.get("canonical_type") or m.get("type")
            canon[cid] = {
                "entity_id": cid,
                "name": m.get("canonical_name") or m.get("name"),
                "entity_type": etype,
                "review_status": m.get("canonical_status") or m.get("review_status", "candidate"),
                "scope": m.get("scope") or ("global" if etype in GLOBAL_TYPES else
                                             "shared" if etype in SHARED_TYPES else "filing"),
                "scope_note": m.get("scope_note"),
                "organization_name": m.get("organization_name"),
                "source": "registry",
            }
            for f in ("verification_status", "verification_source", "verification_ref"):
                if m.get(f):
                    canon[cid][f] = m[f]
    bnode("FDG3Entity", "entity_id", list(canon.values()))
    mentions = [m for m in e["mentions"] if m.get("kind") != "claim"]
    bnode("FDG3Mention", "mention_id", [{
        "mention_id": m["mention_id"], "doc_id": doc_id,
        "local_id": m.get("local_id"), "name": m.get("name"),
        "entity_type": m.get("type"), "context": "",
        "status": m.get("review_status", "unresolved"),
        "confidence": m.get("confidence"), "method": m.get("method"),
        "canonical_id": m.get("canonical_id"),
        "filer_name_raw": d.get("filer"), "id_submission": sid,
        "as_of": d.get("date"),
    } for m in mentions])
    bedge("HAS_MENTION", "FDG3Document", "doc_id", "FDG3Mention", "mention_id",
          [{"from_id": doc_id, "to_id": m["mention_id"]} for m in mentions])
    resolves = [{"from_id": m["mention_id"], "to_id": m["canonical_id"]}
                for m in mentions if m.get("canonical_id")]
    bedge("RESOLVES_TO", "FDG3Mention", "mention_id", "FDG3Entity", "entity_id", resolves)
    # document attribution
    def one(rel, key, tid):
        if not tid: return
        bedge(rel, "FDG3Document", "doc_id",
              "FDG3Entity" if key == "entity_id" else key, key,
              [{"from_id": doc_id, "to_id": tid}], props=False)
    for rel, field in (("SUBMITTED_BY", "filer_id"), ("AUTHORED_BY", "author_id"),
                       ("HAS_ATTACHMENT", "attachment_id"),
                       ("ADDRESSED_TO", "addressed_to_id")):
        one(rel, "entity_id", d.get(field))
    for i, s in enumerate(d.get("signatories") or []):
        if not s.get("entity_id"): continue
        bedge("SIGNED_BY", "FDG3Document", "doc_id", "FDG3Entity", "entity_id",
              [{"from_id": doc_id, "to_id": s["entity_id"]}], props=False)
        org_id = s.get("organization_id") or d.get("filer_id")
        if org_id:
            bedge("REPRESENTS", "FDG3Entity", "entity_id", "FDG3Entity", "entity_id",
                  [{"from_id": s["entity_id"], "to_id": org_id}], props=False)
        role = s.get("role")
        if role:
            info = canonical_role(role, s.get("organization"))
            if info["action"] == "role":
                rid = info["role_id"]
                bnode("FDG3Entity", "entity_id", [{
                    "entity_id": rid, "name": info["title"], "entity_type": "Role",
                    "scope": "filing", "review_status": "candidate",
                    "organization_name": info.get("org"),
                }])
                bedge("HOLDS_ROLE", "FDG3Entity", "entity_id", "FDG3Entity", "entity_id",
                      [{"from_id": s["entity_id"], "to_id": rid}], props=False)
                if org_id := s.get("organization_id"):
                    bedge("AT_ORGANIZATION", "FDG3Entity", "entity_id", "FDG3Entity", "entity_id",
                          [{"from_id": rid, "to_id": org_id}], props=False)
    bedge("IN_PROCEEDING", "FDG3Document", "doc_id", "FDG3Proceeding", "docket",
          [{"from_id": doc_id, "to_id": d.get("docket", "25-110")}], props=False)
    # bridge to main graph
    run_write(f"MATCH (d:{NS}:FDG3Document {{doc_id:$doc}}) "
              "MATCH (f:Filing {submission_id:$sid}) "
              "MERGE (d)-[:SAME_FILING]->(f)", doc=doc_id, sid=sid)
    run_write(f"MATCH (d:{NS}:FDG3Document {{doc_id:$doc}})-[:IN_PROCEEDING]->(p:{NS}:FDG3Proceeding)-[r]->(x) "
              "RETURN count(r)", doc=doc_id)
    run_write(f"MATCH (p:{NS}:FDG3Proceeding {{docket:'25-110'}}) "
              "MATCH (mp:Proceeding {bureau_id:'25-110'}) "
              "MERGE (p)-[:SAME_PROCEEDING]->(mp)")
    # positions / arguments / evidence / asks
    pos_rows, arg_rows, arg_part, ev_rows, ev_links, ask_rows = [], [], [], [], [], []
    for p in b["positions"]:
        pos_rows.append({"position_id": p["position_id"], "doc_id": doc_id,
                         "issue_id": p.get("issue_id"), "stance": p.get("stance"),
                         "stance_conflict": p.get("stance_conflict"),
                         "review_status": p.get("review_status", "prefill")})
        for a in p.get("arguments") or []:
            cs = a.get("claim_span") or {}
            arg_rows.append({"argument_id": a["argument_id"], "doc_id": doc_id,
                             "arg_type": a.get("arg_type"),
                             "claim_quote": cs.get("quote", ""),
                             "chunk_id": f"{sid}:{cs.get('chunk_id')}" if cs.get("chunk_id") is not None else None})
            arg_part.append({"from_id": a["argument_id"], "to_id": p["position_id"]})
            spans = [("claim", cs)] + [("ev", x) for x in (a.get("evidence_spans") or [])]
            for n, (kind, sp) in enumerate(spans, 1):
                if not sp or not sp.get("quote"): continue
                eid = f"{a['argument_id']}:{kind}{n}"
                ev_rows.append({"evidence_id": eid, "doc_id": doc_id,
                                "quote": sp.get("quote"), "page": sp.get("page"),
                                "chunk_id": f"{sid}:{sp.get('chunk_id')}" if sp.get("chunk_id") is not None else None,
                                "kind": kind})
                ev_links.append({"from_id": a["argument_id"], "to_id": eid})
    for a in b["asks"]:
        ask_rows.append({"ask_id": a["ask_id"], "doc_id": doc_id,
                         "position_id": a.get("position_id"),
                         "issue_id": a.get("issue_id"), "quote": a.get("quote"),
                         "page": a.get("page"),
                         "defective": str(a.get("quote", "")).startswith(("20230 March 4", "The Honorable")),
                         "review_status": "defective" if str(a.get("quote", "")).startswith(("20230 March 4", "The Honorable")) else "prefill"})
    bnode("FDG3Position", "position_id", pos_rows)
    bnode("FDG3Argument", "argument_id", arg_rows)
    bnode("FDG3Evidence", "evidence_id", ev_rows)
    bnode("FDG3Ask", "ask_id", ask_rows)
    bedge("ON_ISSUE", "FDG3Position", "position_id", "FDG3Issue", "issue_id",
          [{"from_id": p["position_id"], "to_id": p["issue_id"]}
           for p in pos_rows if p.get("issue_id")], props=False)
    bedge("HAS_ARGUMENT", "FDG3Position", "position_id", "FDG3Argument", "argument_id",
          [{"from_id": x["to_id"], "to_id": x["from_id"]} for x in arg_part], props=False)
    bedge("PART_OF", "FDG3Argument", "argument_id", "FDG3Position", "position_id",
          arg_part, props=False)
    bedge("EVIDENCED_BY", "FDG3Argument", "argument_id", "FDG3Evidence", "evidence_id",
          ev_links, props=False)
    bedge("FROM_CHUNK", "FDG3Evidence", "evidence_id", "FDG3Chunk", "chunk_id",
          [{"from_id": x["evidence_id"], "to_id": x["chunk_id"]}
           for x in ev_rows if x.get("chunk_id")], props=False)
    bedge("HAS_POSITION", "FDG3Document", "doc_id", "FDG3Position", "position_id",
          [{"from_id": doc_id, "to_id": p["position_id"]} for p in pos_rows], props=False)
    bedge("HAS_ASK", "FDG3Position", "position_id", "FDG3Ask", "ask_id",
          [{"from_id": a["position_id"], "to_id": a["ask_id"]}
           for a in ask_rows if a.get("position_id")], props=False)
    bedge("ON_ISSUE", "FDG3Ask", "ask_id", "FDG3Issue", "issue_id",
          [{"from_id": a["ask_id"], "to_id": a["issue_id"]}
           for a in ask_rows if a.get("issue_id")], props=False)
    # positions -> requests
    pos_resp = [{"from_id": p["position_id"], "to_id": r["request_id"],
                 "props": {"confidence": r.get("confidence"),
                           "basis": r.get("basis", "embedding"),
                           "review_status": r.get("review_status", "prefill")}}
                for p in b["positions"] for r in p.get("responses") or []]
    bedge("RESPONDS_TO", "FDG3Position", "position_id", "FDG3Request", "request_id", pos_resp)
    # enrichment claims
    claims, claim_rows = [], []
    for c in e["claims"]:
        cid = f"claim:{sid}:{c['claim_id']}"
        claim_rows.append({"claim_id": cid, "doc_id": doc_id,
                           "text": c.get("text"), "kind": c.get("kind"),
                           "asserted_by": c.get("asserted_by"),
                           "review_status": "candidate" if c.get("resolution_status") != "asserted" else "asserted"})
        claims.append((c, cid))
    bnode("FDG3Claim", "claim_id", claim_rows)
    bedge("ASSERTED_IN", "FDG3Claim", "claim_id", "FDG3Document", "doc_id",
          [{"from_id": cid, "to_id": doc_id} for _, cid in claims], props=False)
    # claim about / asserted_by / mentions
    about_rows, ass_rows, ment_rows = [], [], []
    for c, cid in claims:
        for target in c.get("about_ids") or []:
            about_rows.append({"from_id": cid, "to_id": target})
        if c.get("asserted_by_id"):
            ass_rows.append({"from_id": cid, "to_id": c["asserted_by_id"]})
        # mentions whose node_id is this claim's about/asserted or local id
        for m in mentions:
            if m.get("node_id") in (c.get("about_ids") or []) + ([c.get("asserted_by_id")] if c.get("asserted_by_id") else []):
                ment_rows.append({"from_id": cid, "to_id": m["mention_id"]})
    run_write(f"UNWIND $rows AS row MATCH (a:{NS}:FDG3Claim {{claim_id:row.from_id}}) "
              f"MATCH (b:{NS}) WHERE b.entity_id=row.to_id OR b.claim_id=row.to_id "
              f"OR b.mention_id=row.to_id MERGE (a)-[:ABOUT]->(b)", rows=about_rows)
    run_write(f"UNWIND $rows AS row MATCH (a:{NS}:FDG3Claim {{claim_id:row.from_id}}) "
              f"MATCH (b:{NS}:FDG3Entity {{entity_id:row.to_id}}) MERGE (a)-[:ASSERTED_BY]->(b)",
              rows=ass_rows)
    bedge("MENTIONS", "FDG3Claim", "claim_id", "FDG3Mention", "mention_id", ment_rows, props=False)
    # claim links / responses / candidates
    link_rows = []
    for c, cid in claims:
        for l in c.get("links") or []:
            link_rows.append({"from_id": cid, "to_id": l["position_id"],
                              "props": {"relation": l["relation"],
                                        "confidence": l.get("confidence"),
                                        "basis": l.get("basis")}})
    run_write(f"UNWIND $rows AS row MATCH (a:{NS}:FDG3Claim {{claim_id:row.from_id}}) "
              f"MATCH (b:{NS}:FDG3Position {{position_id:row.to_id}}) "
              "MERGE (a)-[r:SAME_AS]->(b) SET r += row.props", rows=link_rows)
    claim_resp = [{"from_id": f"claim:{sid}:{r['claim_id']}", "to_id": r["request_id"],
                   "props": {"confidence": r.get("confidence"),
                             "basis": r.get("basis"),
                             "reason": r.get("reason", ""),
                             "review_status": r.get("review_status", "prefill")}}
                  for r in b["responses"] if r.get("claim_id")]
    bedge("RESPONDS_TO", "FDG3Claim", "claim_id", "FDG3Request", "request_id", claim_resp)
    cand = []
    for c, cid in claims:
        for x in c.get("candidate_requests") or []:
            cand.append({"from_id": cid, "to_id": x["request_id"],
                         "props": {"confidence": x.get("confidence"),
                                   "review_status": "candidate"}})
    bedge("CANDIDATE_RESPONSE", "FDG3Claim", "claim_id", "FDG3Request", "request_id", cand)
    # freewheel relations
    by_type = defaultdict(list)
    for r in e.get("relations") or []:
        if r["relation"] not in REL_WHITELIST: continue
        by_type[r["relation"]].append(r)
    for rel, rows in by_type.items():
        for i in range(0, len(rows), 500):
            chunk = rows[i:i + 500]
            run_write(
                f"UNWIND $rows AS row MATCH (a:{NS}) WHERE a.claim_id=row.source_node "
                f"OR a.entity_id=row.source_node OR a.mention_id=row.source_node "
                f"MATCH (b:{NS}) WHERE b.claim_id=row.target_node OR b.entity_id=row.target_node "
                f"OR b.mention_id=row.target_node MERGE (a)-[r:{rel}]->(b) "
                "SET r.confidence=row.confidence", rows=chunk)
    print(f"  positions={len(pos_rows)} args={len(arg_rows)} claims={len(claim_rows)} "
          f"mentions={len(mentions)} entities={len(canon)} relations={len(e.get('relations') or [])}")


def qa():
    print("\n[qa]")
    out = {}
    out["nodes"] = {r["label"]: r["n"] for r in run(
        "MATCH (n:FCCDocGraphV3) UNWIND [l IN labels(n) WHERE l <> 'FCCDocGraphV3'] AS label "
        "RETURN label, count(*) AS n ORDER BY label")}
    out["edges"] = {r["t"]: r["n"] for r in run(
        "MATCH (a:FCCDocGraphV3)-[r]->(b:FCCDocGraphV3) RETURN type(r) AS t, count(*) AS n ORDER BY t")}
    out["orphans"] = [dict(r) for r in run(
        "MATCH (n:FCCDocGraphV3) WHERE NOT (n)--() RETURN labels(n)[0] AS label, count(*) AS n ORDER BY n DESC")]
    out["unresolved_mentions"] = run(
        "MATCH (m:FCCDocGraphV3:FDG3Mention) WHERE m.status='unresolved' RETURN count(m) AS n")[0]["n"]
    out["candidate_entities"] = run(
        "MATCH (e:FCCDocGraphV3:FDG3Entity) WHERE e.review_status='candidate' RETURN count(e) AS n")[0]["n"]
    out["claims_without_about"] = run(
        "MATCH (c:FCCDocGraphV3:FDG3Claim) WHERE NOT (c)-[:ABOUT|ASSERTED_BY]->() RETURN count(c) AS n")[0]["n"]
    out["claims_without_document"] = run(
        "MATCH (c:FCCDocGraphV3:FDG3Claim) WHERE NOT (c)-[:ASSERTED_IN]->(:FDG3Document) RETURN count(c) AS n")[0]["n"]
    out["positions_without_document"] = run(
        "MATCH (p:FCCDocGraphV3:FDG3Position) WHERE NOT (:FDG3Document)-[:HAS_POSITION]->(p) RETURN count(p) AS n")[0]["n"]
    out["bridges"] = {r["t"]: r["n"] for r in run(
        "MATCH (a:FCCDocGraphV3)-[r]->(b) WHERE NOT b:FCCDocGraphV3 RETURN type(r) AS t, count(*) AS n")}
    out["entity_status"] = {r["s"]: r["n"] for r in run(
        "MATCH (e:FDG3Entity) RETURN e.review_status AS s, count(*) AS n")}
    out["entity_scope"] = {r["s"]: r["n"] for r in run(
        "MATCH (e:FDG3Entity) RETURN e.scope AS s, count(*) AS n")}
    out["defective_asks"] = run(
        "MATCH (a:FDG3Ask) WHERE a.defective=true RETURN count(a) AS n")[0]["n"]
    out["duplicate_canonicals"] = [dict(r) for r in run(
        "MATCH (e:FDG3Entity) WITH toLower(e.name) AS n, e.entity_type AS t, "
        "coalesce(e.organization_name,'') AS org, count(*) AS c "
        "WHERE c>1 RETURN n,t,org,c ORDER BY c DESC LIMIT 20")]
    print(json.dumps(out, indent=2))
    (V3 / "qa_v3.json").write_text(json.dumps(out, indent=2))
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--sids", default="1030622877502")
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()
    if args.reset:
        run_write("MATCH (n:FCCDocGraphV3) DETACH DELETE n")
    for name in ["v3_doc","v3_issue","v3_req","v3_para","v3_sub","v3_pos","v3_arg",
                 "v3_ev","v3_claim","v3_ent","v3_ment","v3_chunk","v3_ask","v3_role","v3_proc"]:
        try:
            run(f"DROP CONSTRAINT {name} IF EXISTS")
        except Exception:
            pass
    for c in [
        "CREATE CONSTRAINT v3_doc IF NOT EXISTS FOR (n:FDG3Document) REQUIRE n.doc_id IS UNIQUE",
        "CREATE CONSTRAINT v3_issue IF NOT EXISTS FOR (n:FDG3Issue) REQUIRE n.issue_id IS UNIQUE",
        "CREATE CONSTRAINT v3_req IF NOT EXISTS FOR (n:FDG3Request) REQUIRE n.request_id IS UNIQUE",
        "CREATE CONSTRAINT v3_para IF NOT EXISTS FOR (n:FDG3Paragraph) REQUIRE n.paragraph_id IS UNIQUE",
        "CREATE CONSTRAINT v3_sub IF NOT EXISTS FOR (n:FDG3SubIssue) REQUIRE n.subissue_id IS UNIQUE",
        "CREATE CONSTRAINT v3_pos IF NOT EXISTS FOR (n:FDG3Position) REQUIRE n.position_id IS UNIQUE",
        "CREATE CONSTRAINT v3_arg IF NOT EXISTS FOR (n:FDG3Argument) REQUIRE n.argument_id IS UNIQUE",
        "CREATE CONSTRAINT v3_ev IF NOT EXISTS FOR (n:FDG3Evidence) REQUIRE n.evidence_id IS UNIQUE",
        "CREATE CONSTRAINT v3_claim IF NOT EXISTS FOR (n:FDG3Claim) REQUIRE n.claim_id IS UNIQUE",
        "CREATE CONSTRAINT v3_ent IF NOT EXISTS FOR (n:FDG3Entity) REQUIRE n.entity_id IS UNIQUE",
        "CREATE CONSTRAINT v3_ment IF NOT EXISTS FOR (n:FDG3Mention) REQUIRE n.mention_id IS UNIQUE",
        "CREATE CONSTRAINT v3_chunk IF NOT EXISTS FOR (n:FDG3Chunk) REQUIRE n.chunk_id IS UNIQUE",
        "CREATE CONSTRAINT v3_ask IF NOT EXISTS FOR (n:FDG3Ask) REQUIRE n.ask_id IS UNIQUE",
        "CREATE CONSTRAINT v3_role IF NOT EXISTS FOR (n:FDG3Role) REQUIRE n.role_id IS UNIQUE",
        "CREATE CONSTRAINT v3_proc IF NOT EXISTS FOR (n:FDG3Proceeding) REQUIRE n.docket IS UNIQUE",
    ]:
        run(c)
    load_document()
    for sid in args.sids.split(","):
        b = json.loads((V3 / "filings" / f"{sid}.filing.json").read_text())
        load_filing(b)
    qa()


if __name__ == "__main__":
    main()