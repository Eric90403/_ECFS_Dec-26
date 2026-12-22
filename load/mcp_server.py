"""ECFS Read-Only MCP Sidecar Server (Streamable HTTP on 127.0.0.1:8006).

Thin HTTP sidecar wrapping the local ECFS Research API (`load/research_api.py`
on `127.0.0.1:8005`). Exposes all 16 research routes + health (17 read-only MCP
tools) and 4 static discovery resources, protected by per-user SHA-256 Bearer
tokens, sliding-window rate limits, heavy-tool concurrency caps, and JSONL audit
logging (`lib/mcp_auth.py`).

Run locally:
    venv/bin/uvicorn load.mcp_server:app --host 127.0.0.1 --port 8006
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import urllib.parse
from pathlib import Path
from typing import Any

import httpx
import yaml
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from lib import config
from lib.mcp_auth import (
    AuditLogger,
    HEAVY_TOOLS,
    MCPAuthMiddleware,
    SlidingWindowRateLimiter,
    TokenStore,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8006
DEFAULT_RESEARCH_API_URL = "http://127.0.0.1:8005"
DEFAULT_MAX_RESPONSE_CHARS = 48000
STANDARD_TIMEOUT_S = 30.0
HEAVY_TIMEOUT_S = 90.0

READ_ONLY_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)

SERVER_INSTRUCTIONS = (
    "Read-only MCP interface to the ECFS FCC regulatory knowledge graph and corpus. "
    "All tools are strictly read-only. Follow these citation and coverage rules:\n"
    "1. Every filing reference MUST cite submission_id, docket, date_submission (or date_received), and filer name.\n"
    "2. Every rule or FCC agency action MUST cite 47 CFR <section> or Federal Register citation / fr_document_number.\n"
    "3. Every quoted claim MUST cite doc_id, page, and chunk_id.\n"
    "4. Standard party filings only (express mass comments are excluded from the warehouse).\n"
    "5. V2 extracted Issues/Positions/Arguments/Recommendations currently cover 9 enriched dockets "
    "(read ecfs://dockets for exact docket & Qdrant collection IDs; read ecfs://taxonomy/spectrum "
    "and ecfs://taxonomy/topics for certified band_id / topic_id values; read ecfs://contract for full rules).\n"
    "6. Never fabricate IDs, quotes, or citations — if the warehouse has no record, state that explicitly."
)

_TRUNCATION_HINT = (
    "Response truncated to stay within MCP payload size limits. "
    "Narrow the query with date filters (since/until), more specific IDs, or lower max_filings."
)

_PREFERRED_LIST_KEYS = (
    "filings",
    "positions",
    "agency_actions",
    "matched_filings",
    "results",
    "allocation_slices",
    "documents",
    "amendment_chain",
    "citing_documents",
)

_NESTED_LIST_CONTAINERS = (
    ("dockets", "filings"),
    ("issues", "positions"),
)


def _json_len(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


def _trim_flat_list_binary_search(
    out: dict[str, Any],
    key: str,
    max_chars: int,
) -> dict[str, Any]:
    items = out[key]
    total = len(items)
    lo, hi = 0, total
    best = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = dict(out)
        candidate[key] = items[:mid]
        candidate["_truncated"] = True
        candidate["_truncated_field"] = key
        candidate["_total_items"] = total
        candidate["_returned_items"] = mid
        candidate["_hint"] = _TRUNCATION_HINT
        if _json_len(candidate) <= max_chars:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    result = dict(out)
    result[key] = items[:best]
    result["_truncated"] = True
    result["_truncated_field"] = key
    result["_total_items"] = total
    result["_returned_items"] = best
    result["_hint"] = _TRUNCATION_HINT
    return result


def _trim_nested_list(
    out: dict[str, Any],
    outer_key: str,
    inner_key: str,
    max_chars: int,
) -> dict[str, Any]:
    containers = out[outer_key]
    total_inner = sum(
        len(c[inner_key])
        for c in containers
        if isinstance(c, dict) and isinstance(c.get(inner_key), list)
    )

    def _build(limit: int) -> dict[str, Any]:
        remaining = limit
        new_containers: list[Any] = []
        returned = 0
        for item in containers:
            if not isinstance(item, dict) or not isinstance(item.get(inner_key), list):
                new_containers.append(item)
                continue
            sub = item[inner_key]
            take = min(len(sub), remaining)
            remaining -= take
            returned += take
            copied = dict(item)
            copied[inner_key] = sub[:take]
            new_containers.append(copied)
        cand = dict(out)
        cand[outer_key] = new_containers
        cand["_truncated"] = True
        cand["_truncated_field"] = f"{outer_key}.{inner_key}"
        cand["_total_items"] = total_inner
        cand["_returned_items"] = returned
        cand["_hint"] = _TRUNCATION_HINT
        return cand

    lo, hi = 0, total_inner
    best_limit = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        if _json_len(_build(mid)) <= max_chars:
            best_limit = mid
            lo = mid + 1
        else:
            hi = mid - 1
    result = _build(best_limit)
    if _json_len(result) > max_chars:
        result = _trim_flat_list_binary_search(result, outer_key, max_chars)
    return result


def truncate_payload(data: Any, max_chars: int = DEFAULT_MAX_RESPONSE_CHARS) -> Any:
    """Deterministically trim oversized JSON payloads while keeping valid JSON + metadata."""
    if max_chars <= 0 or _json_len(data) <= max_chars:
        return data
    if not isinstance(data, dict):
        if isinstance(data, list):
            wrapped = {"items": data}
            return _trim_flat_list_binary_search(wrapped, "items", max_chars)
        return data

    out = copy.deepcopy(data)

    # 1. Check nested containers like dockets[*].filings or issues[*].positions
    for outer_key, inner_key in _NESTED_LIST_CONTAINERS:
        val = out.get(outer_key)
        if isinstance(val, list) and val and any(
            isinstance(item, dict) and isinstance(item.get(inner_key), list) and item[inner_key]
            for item in val
        ):
            out = _trim_nested_list(out, outer_key, inner_key, max_chars)
            if _json_len(out) <= max_chars:
                return out

    # 2. Check preferred top-level list fields, choosing the largest serialized one first
    preferred_candidates = [
        k for k in _PREFERRED_LIST_KEYS if isinstance(out.get(k), list) and out[k]
    ]
    if preferred_candidates:
        largest_key = max(preferred_candidates, key=lambda k: _json_len(out[k]))
        out = _trim_flat_list_binary_search(out, largest_key, max_chars)
        if _json_len(out) <= max_chars:
            return out

    # 3. Fallback: trim any remaining largest non-empty top-level list
    for _ in range(len(out)):
        list_keys = [k for k, v in out.items() if isinstance(v, list) and v]
        if not list_keys or _json_len(out) <= max_chars:
            break
        largest_key = max(list_keys, key=lambda k: _json_len(out[k]))
        out = _trim_flat_list_binary_search(out, largest_key, max_chars)

    # 4. Final fallback: trim largest top-level string field (e.g. anchor text)
    if _json_len(out) > max_chars:
        str_keys = [
            k for k, v in out.items() if isinstance(v, str) and not k.startswith("_") and len(v) > 200
        ]
        if str_keys:
            largest_str = max(str_keys, key=lambda k: len(out[k]))
            orig_len = len(out[largest_str])
            excess = _json_len(out) - max_chars + 256
            keep = max(0, orig_len - excess)
            out[largest_str] = out[largest_str][:keep]
            out["_truncated"] = True
            out["_truncated_field"] = largest_str
            out["_total_items"] = orig_len
            out["_returned_items"] = keep
            out["_hint"] = _TRUNCATION_HINT

    return out


def _q(val: str) -> str:
    """Strict RFC-3986 path-segment URL encoding."""
    return urllib.parse.quote(val, safe="")


def _extract_upstream_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict) and "detail" in payload:
            detail = payload["detail"]
            if isinstance(detail, str):
                return detail
            return json.dumps(detail, ensure_ascii=False)
    except Exception:
        pass
    text = response.text.strip()
    if text:
        return text[:300]
    return response.reason_phrase or "Upstream request failed"


def _build_transport_security(
    host: str,
    port: int,
    public_host: str | None = None,
    extra_allowed_hosts: list[str] | None = None,
) -> TransportSecuritySettings:
    allowed_hosts: list[str] = [
        f"127.0.0.1:{port}",
        f"localhost:{port}",
        "127.0.0.1",
        "localhost",
        "127.0.0.1:*",
        "localhost:*",
        "[::1]:*",
    ]
    allowed_origins: list[str] = [
        "http://127.0.0.1:*",
        "http://localhost:*",
        "http://[::1]:*",
    ]
    if host and host not in ("127.0.0.1", "localhost", "::1"):
        allowed_hosts.extend([host, f"{host}:{port}"])
    if public_host:
        ph = public_host.strip()
        if ph and not ph.startswith("mcp.<"):
            allowed_hosts.append(ph)
            if ":" not in ph:
                allowed_hosts.append(f"{ph}:*")
            allowed_origins.append(f"https://{ph}")
            allowed_origins.append(f"http://{ph}")
    if extra_allowed_hosts:
        for h in extra_allowed_hosts:
            if h and h not in allowed_hosts:
                allowed_hosts.append(h)
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(dict.fromkeys(allowed_hosts)),
        allowed_origins=list(dict.fromkeys(allowed_origins)),
    )


def _load_dockets_resource(code_root: Path) -> str:
    path = code_root / "dockets.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_dockets = doc.get("dockets") or {}
    enriched: dict[str, dict[str, Any]] = {}
    for docket_id, meta in raw_dockets.items():
        entry = dict(meta) if isinstance(meta, dict) else {}
        entry["qdrant_collection"] = config.docket_collection(str(docket_id))
        enriched[str(docket_id)] = entry
    return yaml.safe_dump(
        {
            "docs_collection": config.DOCS_COLLECTION,
            "dockets": enriched,
        },
        sort_keys=False,
        allow_unicode=True,
    )


def _load_compact_spectrum_taxonomy(code_root: Path) -> str:
    path = code_root / "taxonomy" / "spectrum_bands.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    terms = []
    for t in doc.get("terms") or []:
        entry: dict[str, Any] = {
            "band_id": t.get("id"),
            "preferred_label": t.get("preferred_label"),
            "parent": t.get("parent"),
            "min_mhz": t.get("min_mhz"),
            "max_mhz": t.get("max_mhz"),
        }
        if t.get("sub_ranges"):
            entry["sub_ranges"] = t["sub_ranges"]
        terms.append(entry)
    return json.dumps(
        {
            "facet": doc.get("facet", "spectrum_bands"),
            "version": doc.get("version"),
            "count": len(terms),
            "terms": terms,
        },
        ensure_ascii=False,
        indent=2,
    )


def _load_compact_topics_taxonomy(code_root: Path) -> str:
    path = code_root / "taxonomy" / "policy_topics.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    terms = [
        {
            "topic_id": t.get("id"),
            "preferred_label": t.get("preferred_label"),
            "parent": t.get("parent"),
            "scope_note": t.get("scope_note"),
        }
        for t in (doc.get("terms") or [])
    ]
    return json.dumps(
        {
            "facet": doc.get("facet", "policy_topics"),
            "version": doc.get("version"),
            "count": len(terms),
            "terms": terms,
        },
        ensure_ascii=False,
        indent=2,
    )


def create_mcp_server(
    *,
    research_api_url: str | None = None,
    max_response_chars: int | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
    code_root: Path | None = None,
) -> tuple[MCPServer, dict[str, httpx.AsyncClient | None]]:
    """Construct the `MCPServer` with all 17 read-only tools and 4 discovery resources."""
    base_url = (
        research_api_url
        or os.environ.get("ECFS_RESEARCH_API_URL")
        or DEFAULT_RESEARCH_API_URL
    ).rstrip("/")
    cap = (
        max_response_chars
        if max_response_chars is not None
        else int(os.environ.get("ECFS_MCP_MAX_RESPONSE_CHARS", str(DEFAULT_MAX_RESPONSE_CHARS)))
    )
    root = code_root or config.CODE_ROOT

    client_holder: dict[str, httpx.AsyncClient | None] = {"client": None}

    async def _request(
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        heavy: bool = False,
    ) -> dict[str, Any]:
        timeout_s = HEAVY_TIMEOUT_S if heavy else STANDARD_TIMEOUT_S
        client = client_holder.get("client")
        owns_client = False
        if client is None:
            client = httpx.AsyncClient(
                base_url=base_url,
                transport=http_transport,
                timeout=httpx.Timeout(STANDARD_TIMEOUT_S),
            )
            owns_client = True

        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        try:
            resp = await client.request(
                method,
                path,
                params=clean_params or None,
                json=json_body,
                timeout=timeout_s,
            )
        except httpx.TimeoutException:
            raise ToolError(
                f"Upstream ECFS Research API timed out after {int(timeout_s)}s on {method} {path}."
            )
        except httpx.HTTPError:
            raise ToolError(
                f"Upstream ECFS Research API is unreachable for {method} {path}."
            )
        finally:
            if owns_client:
                await client.aclose()

        if resp.status_code >= 400:
            detail = _extract_upstream_detail(resp)
            raise ToolError(f"Upstream API error ({resp.status_code}): {detail}")

        try:
            data = resp.json()
        except ValueError:
            raise ToolError("Upstream ECFS Research API returned non-JSON response.")

        return truncate_payload(data, max_chars=cap)

    server = MCPServer(
        name="ecfs-research",
        title="ECFS FCC Research Graph",
        description="Read-only MCP sidecar over the ECFS FCC regulatory knowledge graph and corpus.",
        instructions=SERVER_INSTRUCTIONS,
        version="1.0.0",
    )

    # -----------------------------------------------------------------------
    # Tools (16 research routes + health = 17 read-only tools)
    # -----------------------------------------------------------------------

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def ecfs_health() -> dict[str, Any]:
        """Verify ECFS Research API and Neo4j graph connectivity and return total node count."""
        return await _request("GET", "/health")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_rulemaking_dossier(key: str) -> dict[str, Any]:
        """Fetch an FCC rulemaking dossier (dockets, FR document chain, top stakeholders, counsel, siblings).

        Args:
            key: Rulemaking key, e.g. 'rin:3060-AK00' or 'fronly:<key>' (bare RIN also accepted).
        """
        return await _request("GET", f"/rulemaking/{_q(key)}/dossier")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_docket_dossier(bureau_id: str) -> dict[str, Any]:
        """Fetch an ECFS proceeding/docket overview: filing counts, top standard filers, documents, campaigns, rulemakings.

        Args:
            bureau_id: FCC docket bureau ID, e.g. '22-459' or '25-110'.
        """
        return await _request("GET", f"/docket/{_q(bureau_id)}/dossier")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_filer_profile(name: str) -> dict[str, Any]:
        """Fetch a filer's ECFS participation, counsel relationships, joint coalitions (member-everywhere), and review candidates.

        Args:
            name: Organization, company, law firm, or individual filer name.
        """
        return await _request("GET", f"/filer/{_q(name)}/profile")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_docket_positions(bureau_id: str) -> dict[str, Any]:
        """Fetch v2 extracted stance rollups across all Issues in an enriched docket.

        Args:
            bureau_id: FCC docket bureau ID (see ecfs://dockets for v2-enriched dockets).
        """
        return await _request("GET", f"/docket/{_q(bureau_id)}/positions")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_filer_positions(name: str) -> dict[str, Any]:
        """Fetch v2 extracted positions and canonical recommendations for a filer (including M&A lineage and joint coalitions).

        Args:
            name: Canonical or raw filer name.
        """
        return await _request("GET", f"/filer/{_q(name)}/positions")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_issue_landscape(issue_id: str) -> dict[str, Any]:
        """Fetch full stance distribution, canonical recommendations, and argument-type breakdown for a single v2 Issue.

        Args:
            issue_id: Docket-scoped Issue ID, e.g. '25-110:I01' or '25-322:I02'.
        """
        return await _request("GET", f"/issue/{_q(issue_id)}/landscape")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_topic_positions(topic_id: str) -> dict[str, Any]:
        """Fetch curated cross-docket Policy Topic mappings (including descendant topics) and underlying Issue positions.

        Args:
            topic_id: Certified policy topic ID from ecfs://taxonomy/topics (e.g. 'affiliate-network-relationship').
        """
        return await _request("GET", f"/topic/{_q(topic_id)}/positions")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_spectrum_term_filings(
        term_id: str,
        since: str | None = None,
        until: str | None = None,
        include_metadata: bool = False,
    ) -> dict[str, Any]:
        """Find processed ECFS filings mentioning a certified spectrum band/block term (expands descendant terms) with verbatim evidence.

        Args:
            term_id: Certified spectrum band_id from ecfs://taxonomy/spectrum (e.g. 'band-sdars-2320-2345', 'uhf-tv-470-608').
            since: Optional inclusive start date YYYY-MM-DD (filters Filing.date_received).
            until: Optional inclusive end date YYYY-MM-DD (filters Filing.date_received).
            include_metadata: Include metadata-only mentions in addition to full-text chunk mentions.
        """
        params: dict[str, Any] = {
            "since": since,
            "until": until,
            "include_metadata": str(bool(include_metadata)).lower(),
        }
        return await _request("GET", f"/spectrum/term/{_q(term_id)}/filings", params=params)

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_rule_history(section: str) -> dict[str, Any]:
        """Fetch current 47 CFR rule section text, Federal Register amendment chain (AMENDED_BY), and citing FCC documents.

        Args:
            section: 47 CFR section number, e.g. '73.3572' or '47 CFR 73.3572'.
        """
        return await _request("GET", f"/rule/{_q(section)}/history")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_filer_coalition(seed: str, community_size: int = 40) -> dict[str, Any]:
        """Run GDS Louvain co-filing community detection, PageRank, and shared-counsel analysis around a seed filer (heavy tool).

        Args:
            seed: Seed filer name.
            community_size: Maximum community members to return (1..500, default 40).
        """
        if not 1 <= community_size <= 500:
            raise ToolError("community_size must be between 1 and 500.")
        return await _request(
            "GET",
            f"/coalition/{_q(seed)}",
            params={"community_size": community_size},
            heavy=True,
        )

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def validate_cypher_query(cypher: str) -> dict[str, Any]:
        """Run the Ontology-Based Query Checker (OBQC) to validate a read-only Cypher query against the ECFS graph schema.

        Args:
            cypher: Read-only Cypher query string to validate.
        """
        return await _request("POST", "/cypher/validate", json_body={"cypher": cypher})

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_band_trajectory(band_id: str, since: str = "2016-01-01") -> dict[str, Any]:
        """Fetch longitudinal FCC policy actions, licensing philosophy signals, and 47 CFR § 2.106 allocations for a spectrum band.

        Args:
            band_id: Certified band_id from ecfs://taxonomy/spectrum (e.g. 'sub-1ghz', 'uhf-tv-470-608').
            since: Inclusive start date YYYY-MM-DD for FCC agency actions (default '2016-01-01').
        """
        return await _request(
            "GET",
            f"/band/{_q(band_id)}/trajectory",
            params={"since": since},
        )

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_filer_trajectory(name: str) -> dict[str, Any]:
        """Fetch longitudinal stance trajectory and detected stance shifts for a filer across M&A predecessors and joint coalitions.

        Args:
            name: Canonical or raw filer name.
        """
        return await _request("GET", f"/filer/{_q(name)}/trajectory")

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def search_graphrag(
        query: str,
        collection: str = "fcc_25_110_trx",
        top_k: int = 8,
        rerank: bool = True,
    ) -> dict[str, Any]:
        """Run Graph-Enhanced Vector Search (Qdrant semantic search + optional BGE rerank + Neo4j provenance hydration) (heavy tool).

        Args:
            query: Natural-language regulatory search query (min 2 chars).
            collection: Qdrant collection name (see ecfs://dockets, e.g. 'fcc_25_110_trx', 'fcc_docs_trx').
            top_k: Number of top chunks to return (1..25, default 8).
            rerank: Whether to apply the GPU BGE reranker (default True).
        """
        if not 1 <= top_k <= 25:
            raise ToolError("top_k must be between 1 and 25.")
        return await _request(
            "POST",
            "/search/graphrag",
            json_body={
                "query": query,
                "collection": collection,
                "top_k": top_k,
                "rerank": rerank,
            },
            heavy=True,
        )

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def get_docket_anchor(
        bureau_id: str,
        query: str | None = None,
        start_line: int | None = None,
        end_line: int | None = None,
        max_hits: int = 25,
    ) -> dict[str, Any]:
        """Read or search the Commission anchor document (NOI/NPRM/PN/Order) text for an enriched docket.

        Args:
            bureau_id: FCC docket bureau ID, e.g. '25-110'.
            query: Optional '|'- or ','-separated phrase search terms.
            start_line: Optional 1-based start line for reading a verbatim line window (max 400 lines).
            end_line: Optional 1-based end line when start_line is provided.
            max_hits: Maximum matching paragraph excerpts to return (default 25).
        """
        params: dict[str, Any] = {
            "query": query,
            "start_line": start_line,
            "end_line": end_line,
            "max_hits": max_hits,
        }
        return await _request("GET", f"/docket/{_q(bureau_id)}/anchor", params=params)

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    async def run_docket_topic_census(
        bureau_id: str,
        terms: list[str],
        literal_checks: list[str] | None = None,
        exclude_terms: list[str] | None = None,
        include_snippets: bool = True,
        max_filings: int = 60,
        max_snippets_per_filing: int = 2,
        max_non_support_samples: int = 20,
    ) -> dict[str, Any]:
        """Run a single-call full-docket topic census combining Qdrant full-text scan, v2 positions, spectrum mentions, and anchor hits (heavy tool).

        Args:
            bureau_id: FCC docket bureau ID, e.g. '25-110'.
            terms: 1 to 25 search phrases to count and excerpt across all filing chunks.
            literal_checks: Optional exact literal phrases (up to 15) to verify presence/counts.
            exclude_terms: Optional phrases (up to 10) to exclude matching chunks.
            include_snippets: Include per-filing verbatim excerpts (default True).
            max_filings: Maximum matched filings to return (1..200, default 60).
            max_snippets_per_filing: Snippets per matched filing (1..6, default 2).
            max_non_support_samples: Non-support v2 stance samples to include (0..60, default 20).
        """
        if not terms:
            raise ToolError("terms must contain at least one non-empty search phrase.")
        body = {
            "terms": terms,
            "literal_checks": literal_checks or [],
            "exclude_terms": exclude_terms or [],
            "include_snippets": include_snippets,
            "max_filings": max_filings,
            "max_snippets_per_filing": max_snippets_per_filing,
            "max_non_support_samples": max_non_support_samples,
        }
        return await _request(
            "POST",
            f"/docket/{_q(bureau_id)}/topic-census",
            json_body=body,
            heavy=True,
        )

    # -----------------------------------------------------------------------
    # Discovery Resources (4 static/file-backed read-only resources)
    # -----------------------------------------------------------------------

    @server.resource(
        "ecfs://contract",
        name="ecfs_agent_contract",
        title="ECFS Research Agent Contract",
        description="Read-only consumption guardrails, coverage caveats, and citation rules.",
        mime_type="text/markdown",
    )
    def read_contract() -> str:
        return (root / "docs" / "HERMES_AGENT_CONTRACT.md").read_text(encoding="utf-8")

    @server.resource(
        "ecfs://dockets",
        name="ecfs_dockets",
        title="ECFS Docket Registry",
        description="Priority and v2-enriched FCC dockets and corresponding Qdrant collection names.",
        mime_type="text/yaml",
    )
    def read_dockets() -> str:
        return _load_dockets_resource(root)

    @server.resource(
        "ecfs://taxonomy/spectrum",
        name="ecfs_spectrum_taxonomy",
        title="Certified Spectrum Band Taxonomy",
        description="Compact list of certified band_id values, preferred labels, parents, and MHz ranges.",
        mime_type="application/json",
    )
    def read_spectrum_taxonomy() -> str:
        return _load_compact_spectrum_taxonomy(root)

    @server.resource(
        "ecfs://taxonomy/topics",
        name="ecfs_topics_taxonomy",
        title="Certified Policy Topic Taxonomy",
        description="Compact list of certified topic_id values, preferred labels, parents, and scope notes.",
        mime_type="application/json",
    )
    def read_topics_taxonomy() -> str:
        return _load_compact_topics_taxonomy(root)

    return server, client_holder


def create_app(
    *,
    research_api_url: str | None = None,
    max_response_chars: int | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
    token_store: TokenStore | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    host: str | None = None,
    port: int | None = None,
    public_host: str | None = None,
    extra_allowed_hosts: list[str] | None = None,
    heavy_concurrency: int = 2,
    code_root: Path | None = None,
) -> MCPAuthMiddleware:
    """Build the complete ASGI app: Streamable HTTP MCP server wrapped in Bearer auth + rate-limit + audit middleware."""
    bind_host = host or os.environ.get("ECFS_MCP_HOST") or DEFAULT_HOST
    bind_port = port if port is not None else int(os.environ.get("ECFS_MCP_PORT", str(DEFAULT_PORT)))
    pub_host = public_host if public_host is not None else os.environ.get("ECFS_MCP_PUBLIC_HOST", "")
    base_url = (
        research_api_url
        or os.environ.get("ECFS_RESEARCH_API_URL")
        or DEFAULT_RESEARCH_API_URL
    ).rstrip("/")

    server, client_holder = create_mcp_server(
        research_api_url=base_url,
        max_response_chars=max_response_chars,
        http_transport=http_transport,
        code_root=code_root,
    )

    transport_security = _build_transport_security(
        bind_host,
        bind_port,
        public_host=pub_host,
        extra_allowed_hosts=extra_allowed_hosts,
    )

    starlette_app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        transport_security=transport_security,
        host=bind_host,
    )

    orig_lifespan = starlette_app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def combined_lifespan(s_app: Any):
        async with httpx.AsyncClient(
            base_url=base_url,
            transport=http_transport,
            timeout=httpx.Timeout(STANDARD_TIMEOUT_S),
        ) as client:
            client_holder["client"] = client
            try:
                async with orig_lifespan(s_app):
                    yield
            finally:
                client_holder["client"] = None

    starlette_app.router.lifespan_context = combined_lifespan

    return MCPAuthMiddleware(
        starlette_app,
        token_store=token_store,
        rate_limiter=rate_limiter,
        audit_logger=audit_logger,
        heavy_concurrency=heavy_concurrency,
        heavy_tools=HEAVY_TOOLS,
    )


app = create_app()

if __name__ == "__main__":
    import uvicorn

    _host = os.environ.get("ECFS_MCP_HOST", DEFAULT_HOST)
    _port = int(os.environ.get("ECFS_MCP_PORT", str(DEFAULT_PORT)))
    uvicorn.run("load.mcp_server:app", host=_host, port=_port)
