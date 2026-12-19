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
  GET /topic/{topic_id}/positions   curated Topic -> issues/dockets -> positions
  GET /spectrum/term/{term_id}/filings certified spectrum term -> filing mentions
  GET /band/{band_id}/trajectory    longitudinal FCC band policy & § 2.106 allocations
  GET /filer/{name}/trajectory      longitudinal Filer stance & M&A lineage trajectory
  POST /cypher/validate             OBQC ontology pre-validator for read-only Cypher
  POST /search/graphrag             one-step Qdrant semantic search + Neo4j hydration
All queries are read-only (open a default READ session; no writes are
executed by this service). GDS projections are created with
gds.graph.project and dropped after use (in-memory only).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
import uuid
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from neo4j import GraphDatabase
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import embed as embed_texts
from lib.normalize import normalize_name
from lib.obqc import validate_cypher
from lib.secrets import load as load_secrets
from lib.spectrum_match import SpectrumMatcher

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

_spectrum_matcher = None


def _get_spectrum_matcher() -> SpectrumMatcher:
    global _spectrum_matcher
    if _spectrum_matcher is None:
        _spectrum_matcher = SpectrumMatcher()
    return _spectrum_matcher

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
        "<-[:FILED_IN]-(:Filing {kind:'standard'})-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'}) "
        "WHERE lf.norm_key <> '' "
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
    lawfirms = q(
        "MATCH (x:Filer)<-[:FILED_BY]-(f:Filing {kind:'standard'})"
        "-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'}) "
        "WHERE x.norm_key IN $keys AND lf.norm_key <> '' "
        "RETURN lf.norm_key AS norm_key, lf.canonical_name AS name, "
        "count(DISTINCT f) AS filings ORDER BY filings DESC LIMIT 10", keys=norm_keys)
    # docket participation when the queried filer itself acted as counsel
    repr_dockets = q(
        "MATCH (lf:Filer)<-[:REPRESENTED_BY]-(f:Filing {kind:'standard'})"
        "-[:FILED_IN]->(p:Proceeding) WHERE lf.norm_key IN $keys "
        "RETURN p.bureau_id AS docket, count(DISTINCT f) AS c "
        "ORDER BY c DESC LIMIT 25",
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
              "i.noi_para AS noi_para, i.source AS source, "
              "i.source_doc AS source_doc, i.anchor_ref AS anchor_ref, "
              "i.quote AS quote", id=issue_id)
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


@app.get("/topic/{topic_id}/positions")
def topic_positions(topic_id: str):
    topics = q(
        "MATCH (root:Topic {topic_id:$id}) "
        "OPTIONAL MATCH (root)-[:BROADER_THAN*1..2]->(child:Topic) "
        "WITH root, collect(DISTINCT child.topic_id) AS descendant_ids "
        "RETURN root.topic_id AS topic_id, root.preferred_label AS preferred_label, "
        "root.scope_note AS scope_note, root.does_not_include AS does_not_include, "
        "root.taxonomy_version AS taxonomy_version, "
        "descendant_ids AS descendant_topic_ids",
        id=topic_id,
    )
    if not topics:
        raise HTTPException(404, f"topic {topic_id} not found")
    topic = dict(topics[0])
    expanded = [topic_id] + sorted(
        t for t in (topic.pop("descendant_topic_ids", None) or []) if t and t != topic_id
    )
    issue_rows = q(
        "MATCH (i:Issue)-[m:MAPS_TO_TOPIC]->(t:Topic) "
        "WHERE t.topic_id IN $topic_ids "
        "RETURN i.issue_id AS issue_id, i.name AS name, i.category AS category, "
        "i.docket AS docket, i.description AS description, i.quote AS quote, "
        "t.topic_id AS matched_topic_id, t.preferred_label AS matched_topic, "
        "m.match AS match, m.primary AS primary, m.confidence AS confidence, "
        "m.rationale AS rationale, m.review_status AS review_status, "
        "m.taxonomy_version AS taxonomy_version, m.reviewed_by AS reviewed_by, "
        "m.reviewed_at AS reviewed_at "
        "ORDER BY i.docket, i.issue_id, t.topic_id",
        topic_ids=expanded,
    )
    issue_ids = sorted({r["issue_id"] for r in issue_rows})
    position_rows = []
    if issue_ids:
        position_rows = q(
            "MATCH (p:Position)-[:ON_ISSUE]->(i:Issue) "
            "WHERE i.issue_id IN $issue_ids "
            "OPTIONAL MATCH (f:Filing)-[:HAS_POSITION]->(p) "
            "OPTIONAL MATCH (f)-[:FILED_BY]->(x:Filer) "
            "WITH i, p, f, collect(DISTINCT x.canonical_name) AS filers "
            "RETURN i.issue_id AS issue_id, p.position_id AS position_id, "
            "p.stance AS stance, p.recommendation_text AS recommendation, "
            "p.confidence AS confidence, f.submission_id AS submission_id, "
            "f.date_received AS date_received, f.type AS filing_type, filers "
            "ORDER BY i.issue_id, f.date_received, p.position_id",
            issue_ids=issue_ids,
        )
    positions_by_issue: dict[str, list[dict]] = {}
    for row in position_rows:
        positions_by_issue.setdefault(row["issue_id"], []).append({
            "position_id": row["position_id"],
            "stance": row["stance"],
            "recommendation": row["recommendation"],
            "confidence": row["confidence"],
            "submission_id": row["submission_id"],
            "date_received": row["date_received"],
            "filing_type": row["filing_type"],
            "filers": row["filers"],
        })
    issues_by_id: dict[str, dict] = {}
    for row in issue_rows:
        iid = row["issue_id"]
        issue = issues_by_id.get(iid)
        if issue is None:
            issue = {
                "issue_id": iid,
                "name": row["name"],
                "category": row["category"],
                "docket": row["docket"],
                "description": row["description"],
                "quote": row["quote"],
                "mappings": [],
                "positions": positions_by_issue.get(iid, []),
            }
            issues_by_id[iid] = issue
        issue["mappings"].append({
            "topic_id": row["matched_topic_id"],
            "preferred_label": row["matched_topic"],
            "match": row["match"],
            "primary": row["primary"],
            "confidence": row["confidence"],
            "rationale": row["rationale"],
            "review_status": row["review_status"],
            "taxonomy_version": row["taxonomy_version"],
            "reviewed_by": row["reviewed_by"],
            "reviewed_at": row["reviewed_at"],
        })
    issues = list(issues_by_id.values())
    positions_total = sum(len(i["positions"]) for i in issues)
    return {
        "topic": topic,
        "expanded_topic_ids": expanded,
        "issues": issues,
        "summary": {
            "issues": len(issues),
            "positions": positions_total,
            "dockets": sorted({i["docket"] for i in issues if i.get("docket")}),
        },
        "provenance": "Issue nodes remain docket-scoped evidence anchors; "
                      "MAPS_TO_TOPIC edges are curated (method='curated') with mapping rationale",
    }


@app.get("/spectrum/term/{term_id}/filings")
def spectrum_term_filings(
    term_id: str,
    since: str | None = None,
    until: str | None = None,
    include_metadata: bool = False,
):
    """Deterministic certified spectrum term -> processed filing mention evidence."""
    matcher = _get_spectrum_matcher()
    resolved = matcher.resolve_term_ids(term_id)
    if not resolved:
        raise HTTPException(404, f"spectrum term {term_id} not found")

    def _parse_date(value: str | None, name: str) -> str | None:
        if value is None:
            return None
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            raise HTTPException(
                400, f"invalid {name} date {value!r}; expected YYYY-MM-DD"
            )

    since_d = _parse_date(since, "since")
    until_d = _parse_date(until, "until")
    if since_d and until_d and since_d > until_d:
        raise HTTPException(400, "since must be on or before until")

    terms = q(
        "MATCH (b:SpectrumBand {band_id:$id}) "
        "RETURN b.band_id AS term_id, b.preferred_label AS preferred_label, "
        "b.level AS level, b.term_kind AS term_kind, b.block_label AS block_label, "
        "b.parent AS parent, b.min_mhz AS min_mhz, b.max_mhz AS max_mhz, "
        "b.status AS status, b.taxonomy_version AS taxonomy_version",
        id=term_id,
    )
    if not terms:
        raise HTTPException(404, f"spectrum term {term_id} not found")

    rows = q(
        "MATCH (f:Filing)-[r:MENTIONS_SPECTRUM_TERM]->(b:SpectrumBand) "
        "WHERE b.band_id IN $term_ids "
        "AND ($include_metadata OR r.method <> 'metadata_mention') "
        "AND f.kind = 'standard' AND f.date_received IS NOT NULL "
        "AND substring(f.date_received, 0, 10) >= $since "
        "AND substring(f.date_received, 0, 10) <= $until "
        "OPTIONAL MATCH (f)-[:FILED_IN]->(p:Proceeding) "
        "OPTIONAL MATCH (f)-[:FILED_BY]->(x:Filer) "
        "WITH f, r, b, collect(DISTINCT p.bureau_id) AS dockets, "
        "     collect(DISTINCT x.canonical_name) AS filers "
        "RETURN f.submission_id AS submission_id, f.type AS filing_type, "
        "f.date_received AS date_received, f.is_staff_upload AS is_staff_upload, "
        "f.description AS description, dockets, filers, "
        "r.mention_id AS mention_id, r.docket AS source_docket, "
        "b.band_id AS term_id, b.preferred_label AS preferred_label, "
        "r.method AS method, r.matched_text AS matched_text, "
        "r.evidence_span AS evidence_span, r.chunk_id AS chunk_id, "
        "r.page AS page, r.confidence AS confidence, "
        "r.review_status AS review_status, r.extractor_version AS extractor_version "
        "ORDER BY date_received, submission_id, term_id, chunk_id, mention_id",
        term_ids=resolved,
        include_metadata=bool(include_metadata),
        since=since_d or "0000-01-01",
        until=until_d or "9999-12-31",
    )

    filings_by_id: dict[str, dict] = {}
    dockets_map: dict[str, list[dict]] = {}
    method_counts: dict[str, int] = {}
    evidence_ids: set[str] = set()
    for row in rows:
        sid = row["submission_id"]
        dockets = [d for d in (row.get("dockets") or []) if d]
        if not dockets and row.get("source_docket"):
            dockets = [row["source_docket"]]
        filing = filings_by_id.get(sid)
        if filing is None:
            filing = {
                "submission_id": sid,
                "date_received": row["date_received"],
                "filing_type": row["filing_type"],
                "is_staff_upload": row["is_staff_upload"],
                "description": row["description"],
                "filers": row.get("filers") or [],
                "dockets": dockets,
                "evidence": [],
            }
            filings_by_id[sid] = filing
            for docket in dockets:
                dockets_map.setdefault(docket, []).append(filing)
        filing["evidence"].append({
            "mention_id": row["mention_id"],
            "term_id": row["term_id"],
            "preferred_label": row["preferred_label"],
            "method": row["method"],
            "matched_text": row["matched_text"],
            "evidence_span": row["evidence_span"],
            "chunk_id": row["chunk_id"],
            "page": row["page"],
            "confidence": row["confidence"],
            "review_status": row["review_status"],
            "extractor_version": row["extractor_version"],
            "source_docket": row["source_docket"],
        })
        evidence_ids.add(row["mention_id"])
        method_counts[row["method"]] = method_counts.get(row["method"], 0) + 1

    dockets_out = []
    for docket in sorted(dockets_map):
        filings = sorted(
            dockets_map[docket],
            key=lambda f: (f["date_received"] or "", f["submission_id"]),
        )
        dockets_out.append({
            "docket": docket,
            "filing_count": len(filings),
            "evidence_count": sum(len(f["evidence"]) for f in filings),
            "filings": filings,
        })

    return {
        "term": terms[0],
        "resolved_term_ids": resolved,
        "filters": {
            "since": since_d,
            "until": until_d,
            "date_field": "Filing.date_received",
            "include_metadata": bool(include_metadata),
        },
        "dockets": dockets_out,
        "summary": {
            "dockets": len(dockets_out),
            "filings": len(filings_by_id),
            "evidence": len(evidence_ids),
            "methods": method_counts,
        },
        "coverage": {
            "scope": "processed dockets only (chunks/enrichment present)",
            "express_excluded": True,
            "metadata_included": bool(include_metadata),
            "metadata_method": "metadata_mention",
            "full_text_methods": ["numeric_range", "channel_alias", "synonym_alias"],
            "note": "Certified taxonomy term mentions in filing text; no ULS/license/holder data and no cross-table relative findings.",
        },
    }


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
    gname = f"cofiling_{uuid.uuid4().hex[:12]}"
    with _d.session() as s:
        s.run(
            "MATCH (x:Filer)-[:FILED_BY]-(:Filing {kind:'standard'})-[:FILED_IN]->(p:Proceeding) "
            "WITH x, p "
            "RETURN gds.graph.project($g, x, p) AS g", g=gname).consume()
        try:
            louvain = [r.data() for r in s.run(
                "CALL gds.louvain.stream($g) YIELD nodeId, communityId "
                "WITH gds.util.asNode(nodeId) AS x, communityId "
                "WHERE x:Filer AND x.norm_key = $nk "
                "WITH communityId AS c RETURN c", g=gname, nk=nk)]
            if not louvain:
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
        finally:
            try:
                s.run("CALL gds.graph.drop($g, false) YIELD graphName", g=gname).consume()
            except Exception:
                pass
    shared_counsel = q(
        "MATCH (a:Filer {norm_key:$nk})<-[:FILED_BY]-(:Filing {kind:'standard'})"
        "-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'})"
        "<-[:REPRESENTED_BY]-(:Filing {kind:'standard'})-[:FILED_BY]->(b:Filer) "
        "WHERE b.norm_key <> $nk AND lf.norm_key <> '' "
        "RETURN b.norm_key AS norm_key, b.canonical_name AS name, "
        "collect(DISTINCT lf.canonical_name) AS law_firms "
        "LIMIT 20", nk=nk)
    return {"seed": nk, "community": members, "pagerank": pr,
            "shared_counsel": shared_counsel,
            "note": "v1 structural only — funding/beard attribution is v2 (not derivable from FCC sources)"}


# ==============================================================================
# Phase C (D77): OBQC Cypher Validator, Longitudinal Trajectories & GraphRAG
# ==============================================================================

S2P_PREFIX = (
    "Instruct: Given a web search query, retrieve relevant passages that "
    "answer the query.\nQuery: "
)


class CypherValidateRequest(BaseModel):
    cypher: str = Field(..., description="Read-only Cypher query to validate against ECFS ontology")


class GraphRAGRequest(BaseModel):
    query: str = Field(..., min_length=2, description="Natural-language regulatory search query")
    collection: str = Field(default="fcc_25_110_trx", description="Qdrant collection (e.g. fcc_25_110_trx, fcc_26_263_trx, fcc_25_168_trx, fcc_docs_trx)")
    top_k: int = Field(default=8, ge=1, le=25)
    rerank: bool = Field(default=True, description="Apply BGE reranker if available")


@app.post("/cypher/validate")
def cypher_validate(req: CypherValidateRequest):
    """Ontology-Based Query Checker (OBQC): pre-validate read-only Cypher before execution."""
    return validate_cypher(req.cypher)


@app.get("/band/{band_id}/trajectory")
def band_trajectory(band_id: str, since: str = "2016-01-01"):
    """Longitudinal FCC policy trajectory + 47 CFR § 2.106 allocations for a SpectrumBand (macro or Level-2)."""
    band = q(
        "MATCH (b:SpectrumBand {band_id:$id}) "
        "RETURN b.band_id AS band_id, b.preferred_label AS preferred_label, b.level AS level, "
        "b.min_mhz AS min_mhz, b.max_mhz AS max_mhz, b.scope_note AS scope_note, "
        "b.does_not_include AS does_not_include, b.priority AS priority, "
        "b.ntia_review AS ntia_review, b.cfr_parts AS cfr_parts",
        id=band_id,
    )
    if not band:
        raise HTTPException(404, f"SpectrumBand '{band_id}' not found")

    allocations = q(
        "MATCH (root:SpectrumBand {band_id:$id}) "
        "OPTIONAL MATCH (root)-[:BROADER_THAN]->(child:SpectrumBand) "
        "WITH root, collect(DISTINCT child) AS children "
        "WITH children + [root] AS bands "
        "UNWIND bands AS b "
        "MATCH (b)-[:HAS_SLICE]->(s:AllocationSlice) "
        "OPTIONAL MATCH (s)-[a:ALLOCATED_TO]->(svc:RadioService) "
        "OPTIONAL MATCH (s)-[:HAS_FOOTNOTE]->(fn:AllocationFootnote) "
        "OPTIONAL MATCH (s)-[:GOVERNED_BY_PART]->(rp:RulePart) "
        "RETURN b.band_id AS band_id, s.table AS table, s.band_label AS band_label, "
        "s.min_mhz AS min_mhz, s.max_mhz AS max_mhz, "
        "collect(DISTINCT {service: svc.service_name, status: a.status}) AS services, "
        "collect(DISTINCT fn.code) AS footnotes, "
        "collect(DISTINCT rp.part) AS rule_parts "
        "ORDER BY s.min_mhz ASC, s.table ASC LIMIT 120",
        id=band_id,
    )

    actions = q(
        "MATCH (root:SpectrumBand {band_id:$id}) "
        "OPTIONAL MATCH (root)-[:BROADER_THAN]->(child:SpectrumBand) "
        "WITH root, collect(DISTINCT child) AS children "
        "WITH children + [root] AS bands "
        "UNWIND bands AS b "
        "MATCH (d:Document)-[tb:TOUCHES_BAND]->(b) "
        "WHERE d.date >= $since "
        "AND d.fcc_doc_type IN ['R&O', 'NPRM', 'FNPRM', 'NOI', 'MO&O / Recon'] "
        "OPTIONAL MATCH (d)-[:SIGNALS_PHILOSOPHY]->(lp:LicensingPhilosophy) "
        "OPTIONAL MATCH (d)-[:IN_PROCEEDING]->(pr:Proceeding) "
        "RETURN d.document_key AS document_key, d.date AS date, "
        "d.fcc_doc_type AS fcc_doc_type, d.doc_type AS raw_doc_type, "
        "d.citation AS citation, d.fr_document_number AS fr_document_number, d.title AS title, "
        "collect(DISTINCT b.band_id) AS bands, "
        "collect(DISTINCT tb.evidence_span) AS band_evidence, "
        "collect(DISTINCT tb.method) AS band_methods, "
        "d.amends_allocation_table AS amends_2_106, "
        "collect(DISTINCT lp.philosophy_id) AS philosophy_ids, "
        "collect(DISTINCT lp.preferred_label) AS philosophy_signals, "
        "collect(DISTINCT pr.bureau_id) AS dockets "
        "ORDER BY d.date ASC, d.document_key ASC",
        id=band_id,
        since=since,
    )
    return {
        "band": band[0],
        "since": since,
        "allocation_slices": allocations,
        "agency_actions": actions,
        "provenance": "§ 2.106 slices from fcctable.docx + eCFR XML; agency signals carry verbatim evidence_span & review_status",
    }


@app.get("/filer/{name}/trajectory")
def filer_trajectory(name: str):
    """Longitudinal Filer stance trajectory across corporate predecessors (SUCCEEDED_BY) & coalitions (JOINT_MEMBER)."""
    nk = normalize_name(name)
    exists = q(
        "MATCH (f:Filer {norm_key:$nk}) "
        "RETURN f.norm_key AS norm_key, f.canonical_name AS canonical_name, f.modern_name AS modern_name",
        nk=nk,
    )
    if not exists:
        raise HTTPException(404, f"filer {name} (norm {nk}) not found")

    lineage = q(
        "MATCH (target:Filer {norm_key:$nk}) "
        "OPTIONAL MATCH (pred:Filer)-[r:SUCCEEDED_BY*1..3]->(target) "
        "RETURN [p IN collect(DISTINCT pred) | {norm_key: p.norm_key, name: p.canonical_name}] AS predecessors",
        nk=nk,
    )[0]["predecessors"]

    positions = q(
        "MATCH (target:Filer {norm_key:$nk}) "
        "OPTIONAL MATCH (pred:Filer)-[:SUCCEEDED_BY*1..3]->(target) "
        "WITH target, collect(DISTINCT pred) AS preds "
        "WITH preds + [target] AS lineage "
        "UNWIND lineage AS party "
        "OPTIONAL MATCH (coal:Filer)-[:JOINT_MEMBER]->(party) "
        "WITH collect(DISTINCT party) AS parties, collect(DISTINCT coal) AS coals "
        "WITH parties + coals AS all_entities "
        "UNWIND all_entities AS entity "
        "MATCH (entity)-[:TAKES_POSITION]->(pos:Position)-[:ON_ISSUE]->(iss:Issue) "
        "MATCH (fl:Filing)-[:HAS_POSITION]->(pos) "
        "OPTIONAL MATCH (fl)-[:FILED_IN]->(pr:Proceeding) "
        "RETURN entity.canonical_name AS filer, entity.norm_key AS filer_norm_key, "
        "fl.date_submission AS date_submission, fl.type AS filing_stage, "
        "fl.submission_id AS submission_id, collect(DISTINCT pr.bureau_id) AS dockets, "
        "iss.issue_id AS issue_id, iss.name AS issue_name, "
        "pos.stance AS stance, pos.recommendation_text AS recommendation "
        "ORDER BY fl.date_submission ASC, iss.issue_id ASC",
        nk=nk,
    )

    # Detect genuine longitudinal stance shifts: group stances per submission_id first,
    # and flag only when the per-filing stance set actually changes across filings.
    by_issue: dict[str, list[dict]] = {}
    for p in positions:
        by_issue.setdefault(p["issue_id"], []).append(p)
    stance_shifts = []
    for iid, items in by_issue.items():
        per_filing: dict[str, set[str]] = {}
        for it in items:
            sid = it.get("submission_id")
            st = it.get("stance")
            if sid and st:
                per_filing.setdefault(sid, set()).add(st)
        distinct_filing_sets = {frozenset(s) for s in per_filing.values()}
        if len(per_filing) > 1 and len(distinct_filing_sets) > 1:
            stance_shifts.append({
                "issue_id": iid,
                "issue_name": items[0]["issue_name"],
                "sequence": [
                    {"date": it["date_submission"], "stage": it["filing_stage"],
                     "stance": it["stance"], "submission_id": it["submission_id"]}
                    for it in items
                ],
            })

    return {
        "filer": exists[0],
        "predecessors": lineage,
        "positions": positions,
        "stance_shifts": stance_shifts,
    }


def _qdrant_search(collection: str, vector: list[float], limit: int) -> list[dict]:
    req = urllib.request.Request(
        f"{config.QDRANT_URL}/collections/{collection}/points/search",
        data=json.dumps({"vector": vector, "limit": limit, "with_payload": True}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read()).get("result") or []


def _rerank_docs(query: str, documents: list[str], top_n: int) -> list[dict] | None:
    try:
        req = urllib.request.Request(
            config.RERANK_URL,
            data=json.dumps({
                "model": config.RERANK_MODEL,
                "query": query,
                "documents": documents,
                "top_n": top_n,
            }).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read()).get("results") or []
    except Exception:
        return None


def _hydrate_graph_context(doc_ids: list[str]) -> dict[str, dict]:
    """Hydrate Qdrant doc_ids (Filing submission_ids or FCC Document keys) from Neo4j."""
    if not doc_ids:
        return {}
    ctx: dict[str, dict] = {}

    # 1. Filing hydration (submission_id)
    f_rows = q(
        "UNWIND $ids AS sid "
        "MATCH (f:Filing {submission_id: sid}) "
        "OPTIONAL MATCH (f)-[:FILED_BY]->(x:Filer) "
        "OPTIONAL MATCH (x)-[:SUCCEEDED_BY]->(succ:Filer) "
        "OPTIONAL MATCH (f)-[:FILED_IN]->(p:Proceeding) "
        "OPTIONAL MATCH (rm:Rulemaking)-[:COMPRISES]->(p) "
        "OPTIONAL MATCH (f)-[:HAS_POSITION]->(pos:Position)-[:ON_ISSUE]->(iss:Issue) "
        "RETURN f.submission_id AS doc_id, f.date_submission AS date_submission, "
        "f.type AS filing_type, "
        "collect(DISTINCT {norm_key: x.norm_key, name: x.canonical_name, successor: succ.canonical_name}) AS filers, "
        "collect(DISTINCT p.bureau_id) AS dockets, "
        "collect(DISTINCT rm.key)[..5] AS rulemakings, "
        "collect(DISTINCT {issue_id: iss.issue_id, stance: pos.stance})[..8] AS positions",
        ids=doc_ids,
    )
    for r in f_rows:
        ctx[r["doc_id"]] = {
            "kind": "filing",
            "date_submission": r["date_submission"],
            "filing_type": r["filing_type"],
            "filers": [f for f in r["filers"] if f.get("norm_key")],
            "dockets": r["dockets"],
            "rulemakings": r["rulemakings"],
            "positions": [p for p in r["positions"] if p.get("issue_id")],
        }

    # 2. FCC Document hydration (fcc:<doc_id>)
    missing = [d for d in doc_ids if d not in ctx]
    if missing:
        fcc_keys = [f"fcc:{d}" for d in missing]
        d_rows = q(
            "UNWIND $keys AS dk "
            "MATCH (d:Document {document_key: dk}) "
            "OPTIONAL MATCH (d)-[:IN_PROCEEDING]->(p:Proceeding) "
            "OPTIONAL MATCH (d)-[:TOUCHES_BAND]->(b:SpectrumBand) "
            "OPTIONAL MATCH (d)-[:SIGNALS_PHILOSOPHY]->(lp:LicensingPhilosophy) "
            "RETURN d.document_key AS dk, d.title AS title, d.date AS date, "
            "d.fcc_doc_type AS fcc_doc_type, d.citation AS citation, "
            "collect(DISTINCT p.bureau_id) AS dockets, "
            "collect(DISTINCT b.band_id) AS spectrum_bands, "
            "collect(DISTINCT lp.philosophy_id) AS philosophy_signals",
            keys=fcc_keys,
        )
        for r in d_rows:
            raw_id = r["dk"].removeprefix("fcc:")
            ctx[raw_id] = {
                "kind": "document",
                "document_key": r["dk"],
                "title": r["title"],
                "date": r["date"],
                "fcc_doc_type": r["fcc_doc_type"],
                "citation": r["citation"],
                "dockets": r["dockets"],
                "spectrum_bands": r["spectrum_bands"],
                "philosophy_signals": r["philosophy_signals"],
            }
    return ctx


@app.post("/search/graphrag")
def search_graphrag(req: GraphRAGRequest):
    """One-step Graph-Enhanced Vector Search: Qdrant semantic search + optional rerank + Neo4j hydration."""
    try:
        vec = embed_texts([S2P_PREFIX + req.query])[0]
    except Exception as exc:
        raise HTTPException(503, f"Embedding service unavailable: {exc}")

    try:
        candidates = _qdrant_search(req.collection, vec, limit=max(req.top_k * 3, 20))
    except Exception as exc:
        raise HTTPException(502, f"Qdrant search failed on '{req.collection}': {exc}")

    if not candidates:
        return {"query": req.query, "collection": req.collection, "reranked": False, "results": []}

    reranked_flag = False
    ordered: list[tuple[dict, float | None]] = []
    if req.rerank:
        docs_text = [(c.get("payload") or {}).get("text", "") for c in candidates]
        rr = _rerank_docs(req.query, docs_text, top_n=req.top_k)
        if rr:
            reranked_flag = True
            for item in rr:
                c = candidates[item["index"]]
                ordered.append((c, item.get("relevance_score", item.get("score"))))
    if not ordered:
        ordered = [(c, None) for c in candidates[: req.top_k]]

    doc_ids = sorted({
        str((c.get("payload") or {}).get("doc_id"))
        for c, _ in ordered
        if (c.get("payload") or {}).get("doc_id") is not None
    })
    graph_ctx = _hydrate_graph_context(doc_ids)

    results = []
    for rank, (hit, rr_score) in enumerate(ordered, 1):
        p = hit.get("payload") or {}
        did = str(p.get("doc_id")) if p.get("doc_id") is not None else None
        results.append({
            "rank": rank,
            "dense_score": hit.get("score"),
            "rerank_score": rr_score,
            "chunk_id": hit.get("id"),
            "doc_id": did,
            "page": p.get("page"),
            "docket": p.get("docket"),
            "snippet": " ".join((p.get("text") or "").split())[:450],
            "graph_context": graph_ctx.get(did) if did else None,
        })

    return {
        "query": req.query,
        "collection": req.collection,
        "reranked": reranked_flag,
        "results": results,
        "provenance": "Lexical chunks from Qdrant; canonical Filer/Proceeding/Band/Position hydrated from Neo4j",
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8005)
