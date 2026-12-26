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
  POST /docket/{bureau_id}/topic-census one-call Qdrant census + v2 positions + anchor check
  GET /docket/{bureau_id}/anchor    Commission anchor document (NOI/NPRM/PN) text & search
  GET /documents/edocs              search/filter FCC EDOCS Bureau releases (docket-less & enriched)
  GET /documents/edocs/{doc_number} single EDOCS document detail + cached ordering-clause excerpt
All queries are read-only (open a default READ session; no writes are
executed by this service). GDS projections are created with
gds.graph.project and dropped after use (in-memory only).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from neo4j import GraphDatabase
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.edocs import extract_edocs_excerpt, normalize_bureau_code, normalize_doc_number
from lib.llm import embed as embed_texts
from lib.normalize import normalize_name
from lib.obqc import validate_cypher
from lib.secrets import load as load_secrets
from lib.spectrum_match import SpectrumMatcher

COLLECTION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

_d = None


def _init_driver():
    global _d
    if _d is None:
        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
        load_secrets({"NEO4J_PASSWORD": "ecfs/neo4j_password"})
        _d = GraphDatabase.driver(
            os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
            auth=(os.environ.get("NEO4J_USER", "neo4j"),
                  os.environ.get("NEO4J_PASSWORD", "")),
        )
    return _d


@asynccontextmanager
async def lifespan(_app):
    _init_driver()
    try:
        yield
    finally:
        global _d
        driver, _d = _d, None
        if driver is not None:
            driver.close()


app = FastAPI(title="ECFS Research API", version="1.0",
              description="Read-only research access to the ECFS knowledge graph",
              lifespan=lifespan)

def q(cypher: str, **params) -> list[dict]:
    driver = _d if _d is not None else _init_driver()
    with driver.session(default_access_mode="READ") as s:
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
def filer_positions(name: str, docket: str | None = None):
    if docket is not None and not DOCKET_ID_RE.fullmatch(docket):
        raise HTTPException(400, f"invalid docket id: {docket}")
    nk = normalize_name(name)
    filer = q("MATCH (x:Filer {norm_key:$nk}) RETURN x.norm_key AS norm_key "
              "LIMIT 1", nk=nk)
    if not filer:
        raise HTTPException(404, f"filer {name} (norm {nk}) not found")
    rows = q(
        "MATCH (target:Filer {norm_key:$nk}) "
        "OPTIONAL MATCH (pred:Filer)-[:SUCCEEDED_BY*1..3]->(target) "
        "WITH target, collect(DISTINCT pred) AS preds "
        "WITH preds + [target] AS lineage "
        "UNWIND lineage AS party "
        "OPTIONAL MATCH (coal:Filer)-[:JOINT_MEMBER]->(party) "
        "WITH collect(DISTINCT party) AS parties, collect(DISTINCT coal) AS coals "
        "WITH parties + coals AS entities "
        "UNWIND entities AS entity "
        "MATCH (entity)-[:TAKES_POSITION]->(p:Position)-[:ON_ISSUE]->(i:Issue) "
        "WHERE ($docket IS NULL OR i.docket = $docket) "
        "OPTIONAL MATCH (p)-[:PROPOSES]->(r:Recommendation) "
        "RETURN DISTINCT i.docket AS docket, i.issue_id AS issue_id, i.name AS issue, "
        "p.stance AS stance, p.recommendation_text AS recommendation, "
        "r.rec_id AS canonical_recommendation, p.confidence AS confidence "
        "ORDER BY i.docket, i.issue_id", nk=nk, docket=docket)
    out = {"filer": nk, "positions": rows}
    if docket is not None:
        out["docket"] = docket
    return out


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
    docket: str | None = None,
):
    """Deterministic certified spectrum term -> processed filing mention evidence."""
    if docket is not None and not DOCKET_ID_RE.fullmatch(docket):
        raise HTTPException(400, f"invalid docket id: {docket}")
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
        "AND ($docket IS NULL OR r.docket = $docket) "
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
        docket=docket,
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
            group_dockets = [docket] if docket is not None else dockets
            for gd in group_dockets:
                dockets_map.setdefault(gd, []).append(filing)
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
    for gd in sorted(dockets_map):
        filings = sorted(
            dockets_map[gd],
            key=lambda f: (f["date_received"] or "", f["submission_id"]),
        )
        dockets_out.append({
            "docket": gd,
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
            "docket": docket,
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
    if not 1 <= community_size <= 500:
        raise HTTPException(422, "community_size must be between 1 and 500")
    nk = normalize_name(seed)
    exists = q("MATCH (x:Filer {norm_key:$nk}) RETURN 1 AS ok LIMIT 1", nk=nk)
    if not exists:
        raise HTTPException(404, f"filer {seed} (norm {nk}) not found")
    gname = f"cofiling_{uuid.uuid4().hex[:12]}"
    driver = _d if _d is not None else _init_driver()
    with driver.session() as s:
        s.run(
            "MATCH (x:Filer)-[:FILED_BY]-(:Filing {kind:'standard'})-[:FILED_IN]->(p:Proceeding) "
            "WITH x, p "
            "RETURN gds.graph.project($g, x, p) AS g", g=gname).consume()
        try:
            louvain = [r.data() for r in s.run(
                "CALL gds.louvain.stream($g) YIELD nodeId, communityId "
                "WITH gds.util.asNode(nodeId) AS x, communityId "
                "WHERE x:Filer "
                "RETURN x.norm_key AS norm_key, communityId AS c",
                g=gname)]
            seed_row = next((r for r in louvain if r.get("norm_key") == nk), None)
            if seed_row is None:
                raise HTTPException(404, "filer has no co-filing community")
            comm = seed_row["c"]
            member_keys = [r["norm_key"] for r in louvain if r.get("c") == comm]
            members = [r.data() for r in s.run(
                "UNWIND $keys AS key "
                "MATCH (fx:Filer {norm_key:key}) "
                "OPTIONAL MATCH (fx)<-[:FILED_BY]-(:Filing {kind:'standard'})"
                "-[:FILED_IN]->(p:Proceeding) "
                "WITH fx, count(DISTINCT p) AS dockets "
                "RETURN fx.norm_key AS norm_key, fx.canonical_name AS name, dockets "
                "ORDER BY dockets DESC, norm_key ASC LIMIT $sz",
                keys=member_keys, sz=community_size)]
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
    collection: str = Field(default="fcc_25_110_trx", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$",
                            description="Qdrant collection (e.g. fcc_25_110_trx, fcc_26_263_trx, fcc_25_168_trx, fcc_docs_trx)")
    top_k: int = Field(default=8, ge=1, le=25)
    rerank: bool = Field(default=True, description="Apply BGE reranker if available")


@app.post("/cypher/validate")
def cypher_validate(req: CypherValidateRequest):
    """Ontology-Based Query Checker (OBQC): pre-validate read-only Cypher before execution."""
    return validate_cypher(req.cypher)


@app.get("/band/{band_id}/trajectory")
def band_trajectory(band_id: str, since: str = "2016-01-01"):
    """Longitudinal FCC policy trajectory + 47 CFR § 2.106 allocations for a SpectrumBand (macro, Level-2, or Level-3; includes descendants up to 2 hops)."""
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
        "OPTIONAL MATCH (root)-[:BROADER_THAN*1..2]->(child:SpectrumBand) "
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
        "OPTIONAL MATCH (root)-[:BROADER_THAN*1..2]->(child:SpectrumBand) "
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
def filer_trajectory(name: str, docket: str | None = None):
    """Longitudinal Filer stance trajectory across corporate predecessors (SUCCEEDED_BY) & coalitions (JOINT_MEMBER)."""
    if docket is not None and not DOCKET_ID_RE.fullmatch(docket):
        raise HTTPException(400, f"invalid docket id: {docket}")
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
        "WHERE ($docket IS NULL OR iss.docket = $docket) "
        "MATCH (fl:Filing)-[:HAS_POSITION]->(pos) "
        "OPTIONAL MATCH (fl)-[:FILED_IN]->(pr:Proceeding) "
        "RETURN entity.canonical_name AS filer, entity.norm_key AS filer_norm_key, "
        "fl.date_submission AS date_submission, fl.type AS filing_stage, "
        "fl.submission_id AS submission_id, collect(DISTINCT pr.bureau_id) AS dockets, "
        "iss.issue_id AS issue_id, iss.name AS issue_name, "
        "pos.stance AS stance, pos.recommendation_text AS recommendation "
        "ORDER BY fl.date_submission ASC, iss.issue_id ASC",
        nk=nk,
        docket=docket,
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

    out = {
        "filer": exists[0],
        "predecessors": lineage,
        "positions": positions,
        "stance_shifts": stance_shifts,
    }
    if docket is not None:
        out["docket"] = docket
    return out


def _qdrant_search(collection: str, vector: list[float], limit: int) -> list[dict]:
    if not COLLECTION_RE.fullmatch(collection):
        raise ValueError(f"invalid Qdrant collection name: {collection!r}")
    safe_collection = urllib.parse.quote(collection, safe="")
    req = urllib.request.Request(
        f"{config.QDRANT_URL}/collections/{safe_collection}/points/search",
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


# ---------------------------------------------------------------------------
# Fast single-call docket topic census & Commission anchor document access
# ---------------------------------------------------------------------------
DOCKET_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
_CORPUS_CACHE: dict[str, tuple[float, list[dict]]] = {}
_CORPUS_CACHE_TTL_S = 300.0
_CORPUS_CACHE_MAX = 4


class TopicCensusRequest(BaseModel):
    terms: list[str] = Field(..., min_length=1, max_length=25)
    literal_checks: list[str] = Field(default_factory=list, max_length=15)
    exclude_terms: list[str] = Field(default_factory=list, max_length=10)
    include_snippets: bool = True
    max_filings: int = Field(default=60, ge=1, le=200)
    max_snippets_per_filing: int = Field(default=2, ge=1, le=6)
    max_non_support_samples: int = Field(default=20, ge=0, le=60)


def _compile_phrase_re(term: str, *, range_variants: bool = False) -> re.Pattern[str]:
    t = term.strip()
    parts = re.split(r"\s*[-–—]\s*", t) if range_variants else [t]
    escaped_parts = []
    for part in parts:
        p = re.escape(part)
        p = re.sub(r"(?:\\\s)+", r"\\s+", p)
        if not range_variants:
            p = p.replace(r"\-", r"[-–—\s]+")
        escaped_parts.append(p)
    if range_variants and len(escaped_parts) > 1:
        body = r"\s*(?:MHz\s*)?(?:-|–|—|to)\s*".join(escaped_parts)
    else:
        body = escaped_parts[0]
    prefix = r"\b" if t and t[0].isalnum() else ""
    suffix = r"\b" if t and t[-1].isalnum() else ""
    return re.compile(prefix + body + suffix, re.IGNORECASE)


def _qdrant_scroll_all(collection: str) -> list[dict] | None:
    if not COLLECTION_RE.fullmatch(collection):
        raise ValueError(f"invalid Qdrant collection name: {collection!r}")
    now = time.monotonic()
    cached = _CORPUS_CACHE.get(collection)
    if cached and (now - cached[0]) < _CORPUS_CACHE_TTL_S:
        return cached[1]

    safe_col = urllib.parse.quote(collection, safe="")
    points: list[dict] = []
    offset = None
    while True:
        body: dict = {"limit": 1000, "with_payload": True, "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        req = urllib.request.Request(
            f"{config.QDRANT_URL}/collections/{safe_col}/points/scroll",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                res = json.loads(resp.read()).get("result") or {}
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise
        batch = res.get("points") or []
        points.extend(batch)
        offset = res.get("next_page_offset")
        if offset is None or not batch:
            break

    if len(_CORPUS_CACHE) >= _CORPUS_CACHE_MAX:
        oldest_key = min(_CORPUS_CACHE, key=lambda k: _CORPUS_CACHE[k][0])
        _CORPUS_CACHE.pop(oldest_key, None)
    _CORPUS_CACHE[collection] = (now, points)
    return points


def _find_anchor_file(bureau_id: str) -> Path | None:
    if not DOCKET_ID_RE.fullmatch(bureau_id):
        return None
    enr_dir = config.DATA_ROOT / "enrichment" / bureau_id
    if not enr_dir.is_dir():
        return None
    for name in ("noi.txt", "nprm.txt", "pn.txt", "order.txt", "anchor.txt"):
        cand = enr_dir / name
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    skip = {"remaining_sids.txt", "pilot_sids.txt", "retry_sids.txt", "issues_raw_response.txt"}
    txts = sorted(
        (p for p in enr_dir.glob("*.txt") if p.name not in skip and p.stat().st_size >= 5000),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    return txts[0] if txts else None


def _excerpt_around(text: str, rx: re.Pattern[str], max_len: int = 280) -> str:
    flat = " ".join(text.split())
    m = rx.search(flat)
    if not m:
        return flat[:max_len]
    half = max_len // 2
    start = max(0, m.start() - half)
    end = min(len(flat), start + max_len)
    if end - start < max_len:
        start = max(0, end - max_len)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(flat) else ""
    return f"{prefix}{flat[start:end]}{suffix}"


def _search_anchor_paragraphs(anchor_text: str, patterns: list[re.Pattern[str]], max_hits: int = 20) -> list[dict]:
    lines = anchor_text.splitlines()
    hits: list[dict] = []
    seen_buckets: set[int] = set()
    for idx, line in enumerate(lines, 1):
        if any(rx.search(line) for rx in patterns):
            bucket = idx // 6
            if bucket in seen_buckets:
                continue
            seen_buckets.add(bucket)
            lo = max(0, idx - 3)
            hi = min(len(lines), idx + 5)
            excerpt = " ".join(" ".join(lines[lo:hi]).split())[:420]
            hits.append({"line": idx, "excerpt": excerpt})
            if len(hits) >= max_hits:
                break
    return hits


@app.get("/docket/{bureau_id}/anchor")
def docket_anchor(
    bureau_id: str,
    query: str | None = None,
    start_line: int | None = None,
    end_line: int | None = None,
    max_hits: int = 25,
):
    """Read-only access to the Commission anchor document (NOI/NPRM/PN) text for a docket."""
    if not DOCKET_ID_RE.fullmatch(bureau_id):
        raise HTTPException(400, f"invalid docket id: {bureau_id}")
    proc = q("MATCH (p:Proceeding {bureau_id:$b}) RETURN p.bureau_id AS bureau_id, p.title AS title", b=bureau_id)
    if not proc:
        raise HTTPException(404, f"docket {bureau_id} not found")
    docs = q(
        "MATCH (d:Document)-[:IN_PROCEEDING]->(p:Proceeding {bureau_id:$b}) "
        "RETURN d.document_key AS key, d.doc_type AS doc_type, d.fcc_doc_type AS fcc_doc_type, "
        "d.doc_number AS doc_number, d.date AS date, d.citation AS citation, d.title AS title "
        "ORDER BY d.date",
        b=bureau_id,
    )
    anchor_path = _find_anchor_file(bureau_id)
    if anchor_path is None:
        return {
            "docket": bureau_id,
            "proceeding": proc[0],
            "commission_documents": docs,
            "anchor_file": None,
            "message": "No local anchor text file found under enrichment directory.",
        }
    text = anchor_path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    out: dict = {
        "docket": bureau_id,
        "proceeding": proc[0],
        "commission_documents": docs,
        "anchor_file": anchor_path.name,
        "total_lines": len(lines),
        "bytes": len(text.encode("utf-8")),
    }
    if start_line is not None:
        lo = max(1, start_line)
        hi = min(len(lines), end_line if end_line is not None else lo + 150)
        if hi - lo > 400:
            hi = lo + 400
        out["line_range"] = [lo, hi]
        out["text"] = "\n".join(f"{i}|{lines[i - 1]}" for i in range(lo, hi + 1))
    if query:
        terms = [t.strip() for t in re.split(r"[|,]", query) if t.strip()][:15]
        pats = [_compile_phrase_re(t, range_variants=bool(re.search(r"\d+\s*[-–—]\s*\d+", t))) for t in terms]
        out["query_hits"] = _search_anchor_paragraphs(text, pats, max_hits=min(max(1, max_hits), 60))
    if start_line is None and not query:
        # Return header + numbered-paragraph headings/questions overview
        out["header_excerpt"] = "\n".join(lines[:45])
        q_rx = re.compile(r"(We seek comment|seek comment on|\?\s*$)", re.IGNORECASE)
        out["question_paragraphs"] = _search_anchor_paragraphs(text, [q_rx], max_hits=min(max(1, max_hits), 40))
    return out


@app.post("/docket/{bureau_id}/topic-census")
def docket_topic_census(bureau_id: str, req: TopicCensusRequest):
    """Single-call docket topic census: Qdrant full-text scan + Neo4j v2 positions + band mentions + anchor check."""
    if not DOCKET_ID_RE.fullmatch(bureau_id):
        raise HTTPException(400, f"invalid docket id: {bureau_id}")
    proc = q("MATCH (p:Proceeding {bureau_id:$b}) RETURN p.bureau_id AS bureau_id, p.title AS title", b=bureau_id)
    if not proc:
        raise HTTPException(404, f"docket {bureau_id} not found")

    filing_counts = q(
        "MATCH (p:Proceeding {bureau_id:$b})<-[:FILED_IN]-(f:Filing) "
        "RETURN f.kind AS kind, count(*) AS c, "
        "sum(CASE WHEN f.is_staff_upload IN [true, 1] THEN 1 ELSE 0 END) AS staff_uploads",
        b=bureau_id,
    )
    comm_docs = q(
        "MATCH (d:Document)-[:IN_PROCEEDING]->(p:Proceeding {bureau_id:$b}) "
        "RETURN d.document_key AS key, d.doc_type AS doc_type, d.fcc_doc_type AS fcc_doc_type, "
        "d.doc_number AS doc_number, d.date AS date, d.citation AS citation, d.title AS title "
        "ORDER BY d.date",
        b=bureau_id,
    )
    band_mentions = q(
        "MATCH (f:Filing)-[m:MENTIONS_SPECTRUM_TERM]->(b:SpectrumBand) "
        "WHERE m.docket = $d "
        "RETURN b.band_id AS band_id, b.preferred_label AS label, "
        "b.min_mhz AS min_mhz, b.max_mhz AS max_mhz, "
        "count(DISTINCT f.submission_id) AS filings, count(m) AS mentions "
        "ORDER BY filings DESC, mentions DESC LIMIT 30",
        d=bureau_id,
    )

    terms_clean = [t.strip() for t in req.terms if t.strip()]
    if not terms_clean:
        raise HTTPException(400, "terms must include at least one non-empty string")
    term_res = [
        (t, _compile_phrase_re(t, range_variants=bool(re.search(r"\d+\s*[-–—]\s*\d+", t))))
        for t in terms_clean
    ]
    exclude_res = [_compile_phrase_re(t) for t in req.exclude_terms if t.strip()]
    literal_res = [
        (lit.strip(), _compile_phrase_re(lit.strip(), range_variants=bool(re.search(r"\d+\s*[-–—]\s*\d+", lit))))
        for lit in req.literal_checks
        if lit.strip()
    ]

    # 1. Anchor document check
    anchor_path = _find_anchor_file(bureau_id)
    anchor_text = anchor_path.read_text(encoding="utf-8", errors="ignore") if anchor_path else ""
    anchor_summary = None
    if anchor_path is not None:
        anchor_summary = {
            "file": anchor_path.name,
            "bytes": len(anchor_text.encode("utf-8")),
            "matched_paragraphs": _search_anchor_paragraphs(anchor_text, [rx for _, rx in term_res], max_hits=18),
        }

    # 2. Qdrant full-text corpus census (cached in memory for 5 min)
    collection = f"fcc_{bureau_id.replace('-', '_')}_trx"
    points = _qdrant_scroll_all(collection)

    corpus_stats = None
    literal_results: list[dict] = []
    term_counts: list[dict] = []
    matched_filings_list: list[dict] = []
    matched_filings_total = 0

    if points is not None:
        all_docs: set[str] = set()
        dates: list[str] = []
        term_chunk_counts: dict[str, int] = {t: 0 for t, _ in term_res}
        term_docs: dict[str, set[str]] = {t: set() for t, _ in term_res}
        lit_chunk_counts: dict[str, int] = {lit: 0 for lit, _ in literal_res}
        lit_docs: dict[str, set[str]] = {lit: set() for lit, _ in literal_res}
        filings_map: dict[str, dict[str, Any]] = {}

        for pt in points:
            pl = pt.get("payload") or {}
            text = pl.get("text") or ""
            did = str(pl.get("doc_id") or "")
            if did:
                all_docs.add(did)
            dt = str(pl.get("date_received") or "")[:10]
            if dt and dt[0].isdigit():
                dates.append(dt)

            for lit, lrx in literal_res:
                if lrx.search(text):
                    lit_chunk_counts[lit] += 1
                    if did:
                        lit_docs[lit].add(did)

            chunk_terms: list[tuple[str, re.Pattern[str]]] = []
            for t, rx in term_res:
                if rx.search(text):
                    term_chunk_counts[t] += 1
                    if did:
                        term_docs[t].add(did)
                    chunk_terms.append((t, rx))

            if not chunk_terms:
                continue
            if exclude_res and any(erx.search(text) for erx in exclude_res):
                continue

            rec = filings_map.get(did)
            if rec is None:
                rec: dict[str, Any] = {
                    "submission_id": did,
                    "date_received": dt,
                    "filer": pl.get("filer") or "",
                    "type": pl.get("type") or "",
                    "matched_terms": set(),
                    "chunk_count": 0,
                    "pages": set(),
                    "snippets": [],
                }
                filings_map[did] = rec
            rec["chunk_count"] += 1
            for t, _ in chunk_terms:
                rec["matched_terms"].add(t)
            pg = pl.get("page")
            if pg is not None:
                rec["pages"].add(pg)
            if req.include_snippets and len(rec["snippets"]) < req.max_snippets_per_filing:
                rec["snippets"].append({
                    "chunk_id": pt.get("id"),
                    "page": pg,
                    "excerpt": _excerpt_around(text, chunk_terms[0][1]),
                })

        corpus_stats = {
            "collection": collection,
            "total_chunks": len(points),
            "total_docs": len(all_docs),
            "date_min": min(dates) if dates else None,
            "date_max": max(dates) if dates else None,
        }
        for lit, lrx in literal_res:
            anchor_hits = len(lrx.findall(anchor_text)) if anchor_text else 0
            literal_results.append({
                "literal": lit,
                "qdrant_chunks": lit_chunk_counts[lit],
                "qdrant_docs": len(lit_docs[lit]),
                "anchor_hits": anchor_hits,
            })
        for t, _ in term_res:
            term_counts.append({
                "term": t,
                "chunks": term_chunk_counts[t],
                "docs": len(term_docs[t]),
                "sample_sids": sorted(term_docs[t])[:8],
            })
        # Rank or order matched filings chronologically (after selecting top by chunk_count if truncated)
        all_matched = list(filings_map.values())
        matched_filings_total = len(all_matched)
        if len(all_matched) > req.max_filings:
            all_matched.sort(key=lambda r: (-r["chunk_count"], r["date_received"], r["submission_id"]))
            all_matched = all_matched[: req.max_filings]
        all_matched.sort(key=lambda r: (r["date_received"], r["submission_id"]))
        for rec in all_matched:
            matched_filings_list.append({
                "submission_id": rec["submission_id"],
                "date_received": rec["date_received"],
                "filer": rec["filer"],
                "type": rec["type"],
                "matched_terms": sorted(rec["matched_terms"]),
                "chunk_count": rec["chunk_count"],
                "pages": sorted(rec["pages"], key=lambda x: (isinstance(x, str), x))[:15],
                "snippets": rec["snippets"],
            })
    else:
        for lit, lrx in literal_res:
            literal_results.append({
                "literal": lit,
                "qdrant_chunks": None,
                "qdrant_docs": None,
                "anchor_hits": len(lrx.findall(anchor_text)) if anchor_text else 0,
            })

    # 3. Neo4j v2 positions/issues/stances rollup
    docket_totals = q(
        "OPTIONAL MATCH (i:Issue {docket:$d}) "
        "WITH count(DISTINCT i) AS issues "
        "OPTIONAL MATCH (p:Position {docket:$d}) "
        "RETURN issues, count(DISTINCT p) AS positions",
        d=bureau_id,
    )[0]

    v2_rows = q(
        "MATCH (p:Position {docket:$d})-[:ON_ISSUE]->(i:Issue) "
        "MATCH (p)-[:HAS_ARGUMENT]->(a:Argument) "
        "OPTIONAL MATCH (f:Filing)-[:HAS_POSITION]->(p) "
        "OPTIONAL MATCH (f)-[:FILED_BY]->(fl:Filer) "
        "RETURN p.position_id AS pid, p.stance AS stance, p.recommendation_text AS rec, "
        "i.issue_id AS issue_id, i.name AS issue_name, i.anchor_ref AS anchor_ref, "
        "f.submission_id AS sid, fl.canonical_name AS filer, "
        "a.claim AS claim, a.quote AS quote",
        d=bureau_id,
    )
    matched_pids: dict[str, dict] = {}
    for r in v2_rows:
        blob = f"{r.get('claim') or ''} {r.get('quote') or ''} {r.get('rec') or ''}"
        if not any(rx.search(blob) for _, rx in term_res):
            continue
        if exclude_res and any(erx.search(blob) for erx in exclude_res):
            continue
        pid = r["pid"]
        if pid not in matched_pids:
            matched_pids[pid] = {
                "pid": pid,
                "stance": r.get("stance") or "unclear",
                "rec": r.get("rec") or "",
                "issue_id": r.get("issue_id"),
                "issue_name": r.get("issue_name"),
                "anchor_ref": r.get("anchor_ref"),
                "sid": r.get("sid"),
                "filer": r.get("filer") or "",
                "sample_claim": (r.get("claim") or "")[:240],
            }

    stance_counts = Counter(v["stance"] for v in matched_pids.values())
    issue_rollup: dict[str, dict[str, Any]] = {}
    non_support_samples: list[dict] = []
    for v in matched_pids.values():
        iid = v["issue_id"] or "unknown"
        ir = issue_rollup.setdefault(iid, {
            "issue_id": iid,
            "name": v["issue_name"],
            "anchor_ref": v["anchor_ref"],
            "positions": 0,
            "stances": Counter(),
        })
        ir["positions"] += 1
        ir["stances"][v["stance"]] += 1
        if v["stance"] in ("oppose", "mixed", "conditional") and len(non_support_samples) < req.max_non_support_samples:
            non_support_samples.append({
                "submission_id": v["sid"],
                "filer": v["filer"],
                "issue_id": v["issue_id"],
                "stance": v["stance"],
                "recommendation": v["rec"][:220],
                "sample_claim": v["sample_claim"],
            })

    top_issues = sorted(issue_rollup.values(), key=lambda x: -x["positions"])[:12]
    for ti in top_issues:
        ti["stances"] = dict(ti["stances"])

    v2_summary = {
        "total_docket_issues": docket_totals["issues"],
        "total_docket_positions": docket_totals["positions"],
        "matched_positions": len(matched_pids),
        "matched_filings": len({v["sid"] for v in matched_pids.values() if v["sid"]}),
        "stance_counts": dict(stance_counts),
        "top_issues": top_issues,
        "non_support_samples": non_support_samples,
    }

    return {
        "docket": bureau_id,
        "proceeding": proc[0],
        "filing_counts": filing_counts,
        "commission_documents": comm_docs,
        "corpus_stats": corpus_stats,
        "literal_checks": literal_results,
        "term_counts": term_counts,
        "spectrum_band_mentions": band_mentions,
        "v2_positions": v2_summary,
        "anchor_document": anchor_summary,
        "matched_filings_total": matched_filings_total,
        "matched_filings": matched_filings_list,
        "provenance": "Qdrant full-text payload census + Neo4j v1/v2/taxonomy graph + local Commission anchor text",
    }

# ---------------------------------------------------------------------------
# Read-only FCC EDOCS / Bureau RSS document lookup (D91, Issue #16)
# ---------------------------------------------------------------------------
FILE_NUMBER_PARAM_RE = re.compile(r"^\d{1,10}$")
BUREAU_PARAM_RE = re.compile(r"^[A-Za-z]{2,10}$")


def _normalize_file_number_param(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not FILE_NUMBER_PARAM_RE.fullmatch(cleaned):
        raise HTTPException(400, f"invalid file_number: {value!r}; expected up to 10 digits")
    return cleaned.zfill(10)


def _parse_iso_date_param(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(400, f"invalid {name} date {value!r}; expected YYYY-MM-DD")


def _read_edocs_excerpt(
    local_txt_path: str | None,
    *,
    query: str | None = None,
    file_number: str | None = None,
    max_chars: int = 1800,
) -> str | None:
    """Path-traversal-guarded read of a cached local EDOCS `.txt` attachment."""
    if not local_txt_path:
        return None
    allowed_root = (config.RAW_ROOT / "edocs" / "attachments").resolve()
    try:
        candidate = Path(local_txt_path).resolve()
        if not candidate.is_relative_to(allowed_root) or not candidate.is_file():
            return None
        text = candidate.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None
    return extract_edocs_excerpt(text, query=query, file_number=file_number, max_chars=max_chars)


def _format_edocs_row(
    row: dict[str, Any],
    *,
    include_excerpt: bool = False,
    query: str | None = None,
    file_number: str | None = None,
) -> dict[str, Any]:
    released = row.get("released_date")
    if not released and row.get("date"):
        released = str(row["date"])[:10]
    bureaus = sorted({b for b in (row.get("bureaus") or []) if b})
    dockets = sorted({d for d in (row.get("dockets") or []) if d})
    file_numbers = sorted({str(fn) for fn in (row.get("file_numbers") or []) if fn})
    doc = {
        "document_key": row.get("document_key"),
        "doc_number": row.get("doc_number"),
        "doc_source": row.get("doc_source"),
        "doc_type": row.get("doc_type"),
        "fcc_doc_type": row.get("fcc_doc_type"),
        "bureaus": bureaus,
        "adopted_date": row.get("adopted_date"),
        "released_date": released,
        "digest_date": row.get("digest_date"),
        "file_numbers": file_numbers,
        "dockets": dockets,
        "report_number": row.get("report_number"),
        "citation": row.get("citation"),
        "title": row.get("title"),
        "synopsis": row.get("synopsis"),
        "url": row.get("url"),
        "pdf_url": row.get("pdf_url"),
        "txt_url": row.get("txt_url"),
        "attachment_sha256": row.get("attachment_sha256"),
        "excerpt": (
            _read_edocs_excerpt(
                row.get("local_txt_path"),
                query=query,
                file_number=file_number,
            )
            if include_excerpt
            else None
        ),
    }
    return doc


@app.get("/documents/edocs")
def search_edocs_documents(
    file_number: str | None = None,
    doc_number: str | None = None,
    bureau: str | None = None,
    docket: str | None = None,
    query: Annotated[str | None, Query(alias="q")] = None,
    since: str | None = None,
    until: str | None = None,
    include_excerpt: bool = False,
    limit: int = 25,
):
    """Strictly read-only search over FCC EDOCS Bureau releases (docket-less & enriched ECFS)."""
    if not 1 <= limit <= 100:
        raise HTTPException(422, "limit must be between 1 and 100")
    file_number = _normalize_file_number_param(file_number)
    norm_doc_num: str | None = None
    if doc_number is not None:
        norm_doc_num = normalize_doc_number(doc_number)
        if not norm_doc_num:
            raise HTTPException(400, f"invalid doc_number: {doc_number!r}")
    bureau_codes: list[str] | None = None
    if bureau is not None:
        b_clean = bureau.strip().upper()
        if not BUREAU_PARAM_RE.fullmatch(b_clean):
            raise HTTPException(400, f"invalid bureau code: {bureau!r}")
        mapped = normalize_bureau_code(b_clean)
        bureau_codes = sorted({b_clean, *( [mapped] if mapped else [] )})
    if docket is not None and not DOCKET_ID_RE.fullmatch(docket):
        raise HTTPException(400, f"invalid docket id: {docket!r}")
    since_d = _parse_iso_date_param(since, "since")
    until_d = _parse_iso_date_param(until, "until")
    if since_d and until_d and since_d > until_d:
        raise HTTPException(400, "since must be on or before until")
    q_low = query.strip().lower() if (query and query.strip()) else None

    rows = q(
        """
        MATCH (d:Document)
        WHERE (d.doc_source = 'edocs' OR d.edocs_enriched = true)
          AND ($file_number IS NULL OR $file_number IN coalesce(d.file_numbers, []))
          AND ($doc_number IS NULL OR toUpper(trim(coalesce(d.doc_number, ''))) = $doc_number)
          AND ($since IS NULL OR coalesce(d.released_date, substring(d.date, 0, 10)) >= $since)
          AND ($until IS NULL OR coalesce(d.released_date, substring(d.date, 0, 10)) <= $until)
          AND (
              $q_low IS NULL
              OR toLower(coalesce(d.title, '')) CONTAINS $q_low
              OR toLower(coalesce(d.synopsis, '')) CONTAINS $q_low
              OR toLower(coalesce(d.doc_number, '')) CONTAINS $q_low
          )
        OPTIONAL MATCH (d)-[:ISSUED_BY]->(b:Bureau)
        OPTIONAL MATCH (d)-[:IN_PROCEEDING]->(p:Proceeding)
        WITH d,
             collect(DISTINCT coalesce(b.edocs_bureau_code, b.code)) AS bureaus,
             collect(DISTINCT toUpper(b.code)) + collect(DISTINCT toUpper(coalesce(b.edocs_bureau_code, ''))) AS match_bureaus,
             collect(DISTINCT p.bureau_id) AS dockets
        WHERE ($bureau_codes IS NULL OR any(bc IN $bureau_codes WHERE bc IN match_bureaus))
          AND ($docket IS NULL OR $docket IN dockets)
        RETURN d.document_key AS document_key,
               d.doc_number AS doc_number,
               d.doc_source AS doc_source,
               d.doc_type AS doc_type,
               d.fcc_doc_type AS fcc_doc_type,
               d.adopted_date AS adopted_date,
               d.released_date AS released_date,
               d.digest_date AS digest_date,
               d.date AS date,
               d.file_numbers AS file_numbers,
               d.report_number AS report_number,
               d.citation AS citation,
               d.title AS title,
               d.synopsis AS synopsis,
               d.url AS url,
               d.pdf_url AS pdf_url,
               d.txt_url AS txt_url,
               d.local_txt_path AS local_txt_path,
               d.attachment_sha256 AS attachment_sha256,
               bureaus,
               dockets
        ORDER BY CASE WHEN $file_number IS NOT NULL THEN
                     CASE WHEN d.doc_number STARTS WITH 'FCC-' THEN 0
                          WHEN d.doc_number STARTS WITH 'DA-' THEN 1
                          ELSE 2 END
                 ELSE 0 END ASC,
                 coalesce(d.released_date, substring(d.date, 0, 10)) DESC,
                 CASE WHEN d.doc_number STARTS WITH 'FCC-' THEN 0
                      WHEN d.doc_number STARTS WITH 'DA-' THEN 1
                      ELSE 2 END ASC,
                 d.doc_number ASC
        LIMIT $limit
        """,
        file_number=file_number,
        doc_number=norm_doc_num,
        bureau_codes=bureau_codes,
        docket=docket,
        q_low=q_low,
        since=since_d,
        until=until_d,
        limit=limit,
    )

    docs = [
        _format_edocs_row(
            r,
            include_excerpt=bool(include_excerpt),
            query=query,
            file_number=file_number,
        )
        for r in rows
    ]
    return {
        "filters": {
            "file_number": file_number,
            "doc_number": norm_doc_num,
            "bureau": bureau.strip().upper() if bureau else None,
            "docket": docket,
            "q": query,
            "since": since_d,
            "until": until_d,
            "include_excerpt": bool(include_excerpt),
            "limit": limit,
        },
        "count": len(docs),
        "documents": docs,
        "provenance": "EDOCS Daily Digest / Bureau RSS / file-search cache; strictly read-only, zero outbound network calls",
    }


@app.get("/documents/edocs/{doc_number}")
def get_edocs_document(
    doc_number: str,
    include_excerpt: bool = True,
    query: Annotated[str | None, Query(alias="q")] = None,
    file_number: str | None = None,
):
    """Fetch a single FCC EDOCS document by normalized DA/FCC/DOC number + optional cached `.txt` excerpt."""
    norm = normalize_doc_number(doc_number)
    if not norm:
        raise HTTPException(400, f"invalid EDOCS doc_number: {doc_number!r}")
    file_number = _normalize_file_number_param(file_number)

    rows = q(
        """
        MATCH (d:Document)
        WHERE (d.doc_source = 'edocs' OR d.edocs_enriched = true)
          AND toUpper(trim(coalesce(d.doc_number, ''))) = $doc_number
        OPTIONAL MATCH (d)-[:ISSUED_BY]->(b:Bureau)
        OPTIONAL MATCH (d)-[:IN_PROCEEDING]->(p:Proceeding)
        OPTIONAL MATCH (d)-[tb:TOUCHES_BAND]->(sb:SpectrumBand)
        RETURN d.document_key AS document_key,
               d.doc_number AS doc_number,
               d.doc_source AS doc_source,
               d.doc_type AS doc_type,
               d.fcc_doc_type AS fcc_doc_type,
               d.adopted_date AS adopted_date,
               d.released_date AS released_date,
               d.digest_date AS digest_date,
               d.date AS date,
               d.file_numbers AS file_numbers,
               d.report_number AS report_number,
               d.citation AS citation,
               d.title AS title,
               d.synopsis AS synopsis,
               d.url AS url,
               d.pdf_url AS pdf_url,
               d.txt_url AS txt_url,
               d.local_txt_path AS local_txt_path,
               d.attachment_sha256 AS attachment_sha256,
               collect(DISTINCT coalesce(b.edocs_bureau_code, b.code)) AS bureaus,
               collect(DISTINCT p.bureau_id) AS dockets,
               collect(DISTINCT {band_id: sb.band_id, evidence_span: tb.evidence_span, method: tb.method}) AS spectrum_bands
        ORDER BY CASE WHEN d.doc_source = 'edocs' THEN 0 ELSE 1 END ASC,
                 d.document_key ASC
        LIMIT 1
        """,
        doc_number=norm,
    )
    if not rows:
        raise HTTPException(404, f"EDOCS document {norm} not found")

    row = rows[0]
    out = _format_edocs_row(
        row,
        include_excerpt=bool(include_excerpt),
        query=query,
        file_number=file_number,
    )
    out["spectrum_bands"] = [b for b in (row.get("spectrum_bands") or []) if b.get("band_id")]
    out["provenance"] = "EDOCS Daily Digest / Bureau RSS / file-search cache; strictly read-only, zero outbound network calls"
    return out


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8005)
