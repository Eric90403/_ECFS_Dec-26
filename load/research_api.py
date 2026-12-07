"""ECFS research API (plan task 9): read-only, provenance-tagged, :8005.

Endpoints:
  GET /rulemaking/{key}/dossier     rulemaking -> dockets -> document chain
  GET /docket/{bureau_id}/dossier   docket dossier (docs, filers, campaigns)
  GET /filer/{name}/profile         filer profile via normalizer/alias
  GET /rule/{section}/history       amendment chain + current eCFR text
  GET /coalition/{seed}             GDS co-filing community + shared counsel
  GET /docket/{bureau_id}/positions issue/stance inventory for a docket
  GET /filer/{name}/positions       extracted positions for a filer
  GET /issue/{issue_id}/landscape   issue -> positions/recs/arguments
All queries are read-only (open a default READ session; no writes are
executed by this service). GDS projections are created with
gds.graph.project and dropped after use (in-memory only).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from neo4j import GraphDatabase

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.normalize import normalize_name
from lib.secrets import load as load_secrets

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
load_secrets({"NEO4J_PASSWORD": "ecfs/neo4j_password"})

app = FastAPI(title="ECFS Research API", version="1.0",
              description="Read-only research access to the ECFS knowledge graph")
_d = GraphDatabase.driver(os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
                          auth=(os.environ.get("NEO4J_USER", "neo4j"),
                                os.environ.get("NEO4J_PASSWORD", "")))

def q(cypher: str, **params) -> list[dict]:
    with _d.session(default_access_mode="READ") as s:
        return [r.data() for r in s.run(cypher, **params)]

@app.get("/health")
def health():
    try:
        return {"ok": True, "nodes": q("MATCH (n) RETURN count(n) AS c")[0]["c"]}
    except Exception as e:
        raise HTTPException(503, str(e))

@app.get("/rulemaking/{key}/dossier")
def rulemaking_dossier(key: str):
    k = key if key.startswith(("rin:", "fronly:")) else f"rin:{key}"
    rm = q("MATCH (r:Rulemaking {key:$k}) RETURN r.key AS key, r.rin AS rin, r.name AS name", k=k)
    if not rm:
        raise HTTPException(404, f"rulemaking {k} not found")
    dockets = q(
        "MATCH (r:Rulemaking {key:$k})-[:COMPRISES]->(p:Proceeding) "
        "RETURN p.bureau_id AS bureau_id, p.title AS title ORDER BY bureau_id", k=k)
    docs = q(
        "MATCH (r:Rulemaking {key:$k})-[:ESTABLISHED_BY]->(d:Document) "
        "RETURN d.fr_document_number AS fr, d.doc_type AS type, d.date AS date, "
        "d.citation AS citation, d.title AS title ORDER BY d.date", k=k)
    filings = q(
        "MATCH (r:Rulemaking {key:$k})-[:COMPRISES]->(p:Proceeding)"
        "<-[:FILED_IN]-(f:Filing {kind:'standard'}) "
        "MATCH (f)-[:FILED_BY]->(x:Filer) "
        "RETURN x.norm_key AS filer, x.canonical_name AS name, count(*) AS filings "
        "ORDER BY filings DESC LIMIT 25", k=k)
    counsel = q(
        "MATCH (r:Rulemaking {key:$k})-[:COMPRISES]->(p:Proceeding)"
        "<-[:REPRESENTED_BY]-(:Filing)<-[:REPRESENTED_BY]-(lf:Filer {kind:'law_firm'}) "
        "RETURN lf.canonical_name AS law_firm, count(DISTINCT p) AS dockets "
        "ORDER BY dockets DESC LIMIT 15", k=k)
    # no-RIN rulemakings are per-doc (D15); sibling rulemakings sharing a
    # docket are surfaced here rather than silently merged
    siblings = q(
        "MATCH (r:Rulemaking {key:$k})-[:COMPRISES]->(p:Proceeding)"
        "<-[:COMPRISES]-(r2:Rulemaking) WHERE r2 <> r "
        "RETURN r2.key AS key, r2.rin AS rin, r2.name AS name, "
        "collect(DISTINCT p.bureau_id) AS shared_dockets ORDER BY key LIMIT 10", k=k)
    return {"rulemaking": rm[0], "dockets": dockets, "document_chain": docs,
            "stakeholders": filings, "law_firms": counsel,
            "sibling_rulemakings": siblings,
            "provenance": "edges carry source tags; documents chain FR -> eCFR via AMENDED_BY"}

@app.get("/docket/{bureau_id}/dossier")
def docket_dossier(bureau_id: str):
    p = q("MATCH (p:Proceeding {bureau_id:$b}) RETURN p", b=bureau_id)
    if not p:
        raise HTTPException(404, f"docket {bureau_id} not found")
    filings = q(
        "MATCH (p:Proceeding {bureau_id:$b})<-[:FILED_IN]-(f:Filing) "
        "RETURN f.kind AS kind, count(*) AS c ORDER BY c DESC", b=bureau_id)
    top = q(
        "MATCH (p:Proceeding {bureau_id:$b})<-[:FILED_IN]-(f:Filing {kind:'standard'})"
        "-[:FILED_BY]->(x:Filer) "
        "RETURN x.canonical_name AS name, x.norm_key AS norm_key, count(*) AS c "
        "ORDER BY c DESC LIMIT 20", b=bureau_id)
    docs = q(
        "MATCH (d:Document)-[:IN_PROCEEDING]->(p:Proceeding {bureau_id:$b}) "
        "RETURN d.document_key AS key, d.doc_type AS type, d.date AS date, "
        "d.doc_number AS doc_number, d.citation AS citation, d.doc_source AS source "
        "ORDER BY d.date LIMIT 50", b=bureau_id)
    campaigns = q(
        "MATCH (c:Campaign)-[:SUBMITTED_IN]->(p:Proceeding {bureau_id:$b}) "
        "RETURN c.count AS count, c.first_date AS first, c.last_date AS last, "
        "c.sample_ids AS sample_ids ORDER BY c.count DESC LIMIT 20", b=bureau_id)
    rulemakings = q(
        "MATCH (r:Rulemaking)-[:COMPRISES]->(p:Proceeding {bureau_id:$b}) "
        "RETURN r.key AS key, r.rin AS rin, r.name AS name", b=bureau_id)
    return {"docket": bureau_id, "proceeding": p[0]["p"],
            "filing_counts": filings, "top_standard_filers": top,
            "documents": docs, "campaigns": campaigns, "rulemakings": rulemakings}

@app.get("/filer/{name}/profile")
def filer_profile(name: str):
    nk = normalize_name(name)
    filer = q(
        "MATCH (x:Filer) WHERE x.norm_key = $nk OR x.norm_key STARTS WITH $nk "
        "RETURN x.norm_key AS norm_key, x.canonical_name AS name, x.kind AS kind "
        "LIMIT 5", nk=nk)
    if not filer:
        raise HTTPException(404, f"filer {name} (norm {nk}) not found")
    norm_keys = [f["norm_key"] for f in filer]
    filings = q(
        "MATCH (f:Filing {kind:'standard'})-[:FILED_BY]->(x:Filer) "
        "WHERE x.norm_key IN $keys "
        "MATCH (f)-[:FILED_IN]->(p:Proceeding) "
        "RETURN p.bureau_id AS docket, count(*) AS c ORDER BY c DESC LIMIT 25",
        keys=norm_keys)
    reps = q(
        "MATCH (f:Filing {kind:'standard'})-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'}) "
        "WHERE (f)-[:FILED_BY]->(:Filer) AND size([(f)-[:FILED_BY]->(x) | x]) = 0 "
        "RETURN 0 AS unused LIMIT 0")  # placeholder, kept for schema clarity
    lawfirms = q(
        "MATCH (x:Filer)-[:REPRESENTED_BY]-() WHERE x.norm_key IN $keys "
        "RETURN x.norm_key AS norm_key, x.canonical_name AS name LIMIT 5", keys=norm_keys)
    # docket participation of the represented party's filings
    repr_dockets = q(
        "MATCH (cl:Filer)-[:REPRESENTED_BY]-()<-[:REPRESENTED_BY]-(f:Filing)"
        "-[:FILED_IN]->(p:Proceeding) WHERE cl.norm_key IN $keys "
        "RETURN p.bureau_id AS docket, count(*) AS c ORDER BY c DESC LIMIT 25",
        keys=norm_keys)
    aliases = q(
        "MATCH (x:Filer) WHERE x.norm_key IN $keys "
        "OPTIONAL MATCH (x)-[:REVIEW_PAIR]-(y:Filer) "
        "RETURN y.norm_key AS review_candidate, y.canonical_name AS name LIMIT 10",
        keys=norm_keys)
    # D45 member-everywhere: solo + joint participation via JOINT_MEMBER
    joint = q(
        "MATCH (m:Filer) WHERE m.norm_key IN $keys "
        "MATCH (m)<-[:JOINT_MEMBER]-(coalition:Filer) "
        "OPTIONAL MATCH (coalition)<-[:FILED_BY]-(f2:Filing {kind:'standard'}) "
        "RETURN coalition.canonical_name AS coalition, coalition.norm_key AS norm_key, "
        "count(f2) AS filings", keys=norm_keys)
    return {"queried_norm": nk, "filers": filer, "docket_participation": filings,
            "law_firms": lawfirms, "counsel_docket_participation": repr_dockets,
            "joint_participation": joint, "review_candidates": aliases}

@app.get("/docket/{bureau_id}/positions")
def docket_positions(bureau_id: str):
    p = q("MATCH (p:Proceeding {bureau_id:$b}) RETURN 1 AS ok", b=bureau_id)
    if not p:
        raise HTTPException(404, f"docket {bureau_id} not found")
    rows = q(
        "MATCH (i:Issue {docket:$b}) "
        "OPTIONAL MATCH (pos:Position)-[:ON_ISSUE]->(i) "
        "OPTIONAL MATCH (pos)<-[:HAS_POSITION]-(f:Filing)-[:FILED_BY]->(x:Filer) "
        "RETURN i.issue_id AS issue_id, i.name AS issue, pos.stance AS stance, "
        "count(DISTINCT pos) AS positions, count(DISTINCT x) AS filers "
        "ORDER BY i.issue_id, stance", b=bureau_id)
    return {"docket": bureau_id, "positions": rows,
            "provenance": "Position nodes are extracted; quotes live on Argument nodes"}


@app.get("/filer/{name}/positions")
def filer_positions(name: str):
    nk = normalize_name(name)
    filer = q("MATCH (x:Filer {norm_key:$nk}) RETURN x.norm_key AS norm_key "
              "LIMIT 1", nk=nk)
    if not filer:
        raise HTTPException(404, f"filer {name} (norm {nk}) not found")
    rows = q(
        "MATCH (:Filer {norm_key:$nk})-[:TAKES_POSITION]->(p:Position)"
        "-[:ON_ISSUE]->(i:Issue) "
        "OPTIONAL MATCH (p)-[:PROPOSES]->(r:Recommendation) "
        "RETURN i.docket AS docket, i.issue_id AS issue_id, i.name AS issue, "
        "p.stance AS stance, p.recommendation_text AS recommendation, "
        "r.rec_id AS canonical_recommendation, p.confidence AS confidence "
        "ORDER BY i.docket, i.issue_id", nk=nk)
    return {"filer": nk, "positions": rows}


@app.get("/issue/{issue_id}/landscape")
def issue_landscape(issue_id: str):
    issue = q("MATCH (i:Issue {issue_id:$id}) RETURN i.issue_id AS issue_id, "
              "i.name AS name, i.category AS category, "
              "i.description AS description, i.docket AS docket, "
              "i.noi_para AS noi_para, i.quote AS quote", id=issue_id)
    if not issue:
        raise HTTPException(404, f"issue {issue_id} not found")
    stances = q(
        "MATCH (p:Position)-[:ON_ISSUE]->(i:Issue {issue_id:$id}) "
        "OPTIONAL MATCH (p)<-[:HAS_POSITION]-(f:Filing)-[:FILED_BY]->(x:Filer) "
        "RETURN p.stance AS stance, count(DISTINCT p) AS positions, "
        "count(DISTINCT x) AS filers ORDER BY stance", id=issue_id)
    recommendations = q(
        "MATCH (r:Recommendation)-[:ON_ISSUE]->(i:Issue {issue_id:$id}) "
        "OPTIONAL MATCH (p:Position)-[:PROPOSES]->(r) "
        "RETURN r.rec_id AS rec_id, r.rec_text AS recommendation, "
        "r.support_count AS support_count, r.filing_count AS filing_count, "
        "count(DISTINCT p) AS positions "
        "ORDER BY r.filing_count DESC, r.rec_id", id=issue_id)
    arguments = q(
        "MATCH (:Issue {issue_id:$id})<-[:ON_ISSUE]-(:Position)"
        "-[:HAS_ARGUMENT]->(a:Argument) "
        "RETURN a.arg_type AS arg_type, count(DISTINCT a) AS arguments, "
        "count(DISTINCT a.doc_id) AS filings ORDER BY arguments DESC",
        id=issue_id)
    return {"issue": issue[0], "stances": stances,
            "recommendations": recommendations, "argument_types": arguments,
            "provenance": "all Argument nodes carry doc_id/page/chunk_id/quote"}


@app.get("/rule/{section}/history")
def rule_history(section: str):
    sec = section if section.startswith("47 CFR ") else f"47 CFR {section}"
    rs = q("MATCH (rs:RuleSection {ecfr_id:$s}) RETURN rs", s=sec)
    if not rs:
        raise HTTPException(404, f"section {sec} not found")
    chain = q(
        "MATCH (rs:RuleSection {ecfr_id:$s})-[e:AMENDED_BY]->(d:Document) "
        "RETURN d.date AS date, d.citation AS citation, d.fr_document_number AS fr, "
        "d.title AS title, d.doc_type AS type ORDER BY d.date", s=sec)
    cites = q(
        "MATCH (d:Document)-[:CITES]->(rs:RuleSection {ecfr_id:$s}) "
        "RETURN d.document_key AS key, d.title AS title", s=sec)
    return {"section": sec, "current": rs[0]["rs"], "amendment_chain": chain,
            "citing_documents": cites}

@app.get("/coalition/{seed}")
def coalition(seed: str, community_size: int = 40):
    """GDS co-filing projection: standard filings sharing a docket.
    Louvain community of the seed filer + PageRank + shared-counsel edges."""
    nk = normalize_name(seed)
    exists = q("MATCH (x:Filer {norm_key:$nk}) RETURN 1 AS ok LIMIT 1", nk=nk)
    if not exists:
        raise HTTPException(404, f"filer {seed} (norm {nk}) not found")
    gname = f"cofiling_{nk.replace(' ', '_')}"
    with _d.session() as s:
        try:
            s.run("CALL gds.graph.drop($g, false) YIELD graphName", g=gname).consume()
        except Exception:
            pass
        s.run(
            "MATCH (x:Filer)-[:FILED_BY]-(:Filing {kind:'standard'})-[:FILED_IN]->(p:Proceeding) "
            "WITH x, p "
            "RETURN gds.graph.project($g, x, p) AS g", g=gname).consume()
        louvain = [r.data() for r in s.run(
            "CALL gds.louvain.stream($g) YIELD nodeId, communityId "
            "WITH gds.util.asNode(nodeId) AS x, communityId "
            "WHERE x:Filer AND x.norm_key = $nk "
            "WITH communityId AS c RETURN c", g=gname, nk=nk)]
        if not louvain:
            s.run("CALL gds.graph.drop($g, false)", g=gname).consume()
            raise HTTPException(404, "filer has no co-filing community")
        comm = louvain[0]["c"]
        members = [r.data() for r in s.run(
            "CALL gds.louvain.stream($g) YIELD nodeId, communityId "
            "WITH gds.util.asNode(nodeId) AS fx, communityId WHERE communityId = $c "
            "CALL { WITH fx OPTIONAL MATCH (fx)-[:FILED_BY]-(:Filing {kind:'standard'})"
            "-[:FILED_IN]->(p:Proceeding) WITH fx, count(DISTINCT p) AS dockets "
            "RETURN dockets } "
            "RETURN fx.norm_key AS norm_key, fx.canonical_name AS name, dockets "
            "ORDER BY dockets DESC LIMIT $sz", g=gname, c=comm, sz=community_size)]
        pr = [r.data() for r in s.run(
            "CALL gds.pageRank.stream($g) YIELD nodeId, score "
            "WITH gds.util.asNode(nodeId) AS x, score WHERE x:Filer "
            "RETURN x.norm_key AS norm_key, score ORDER BY score DESC LIMIT $sz",
            g=gname, sz=community_size)]
        s.run("CALL gds.graph.drop($g, false)", g=gname).consume()
    shared_counsel = q(
        "MATCH (a:Filer)<-[:REPRESENTED_BY]-(f1:Filing {kind:'standard'})-"
        "[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'})-[:REPRESENTED_BY]-"
        "(f2:Filing {kind:'standard'})-[:REPRESENTED_BY]->(b:Filer) "
        "WHERE a.norm_key = $nk AND b.norm_key <> $nk "
        "RETURN b.norm_key AS norm_key, b.canonical_name AS name, "
        "collect(DISTINCT lf.canonical_name) AS law_firms "
        "LIMIT 20", nk=nk)
    return {"seed": nk, "community": members, "pagerank": pr,
            "shared_counsel": shared_counsel,
            "note": "v1 structural only — funding/beard attribution is v2 (not derivable from FCC sources)"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8005)
