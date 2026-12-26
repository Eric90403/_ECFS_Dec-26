"""Offline unit tests for the ECFS MCP sidecar (auth, token CLI, tools, resources, rate limits, truncation, audit)."""
from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from lib.mcp_auth import (
    AuditLogger,
    SlidingWindowRateLimiter,
    TokenStore,
    create_token,
    list_tokens,
    revoke_token,
)
from load.mcp_server import create_app, create_mcp_server, truncate_payload
from tools import mcp_tokens

EXPECTED_TOOLS = {
    "ecfs_health",
    "get_rulemaking_dossier",
    "get_docket_dossier",
    "get_filer_profile",
    "get_docket_positions",
    "get_filer_positions",
    "get_issue_landscape",
    "get_topic_positions",
    "get_spectrum_term_filings",
    "get_rule_history",
    "get_filer_coalition",
    "validate_cypher_query",
    "get_band_trajectory",
    "get_filer_trajectory",
    "search_graphrag",
    "get_docket_anchor",
    "run_docket_topic_census",
    "search_edocs_documents",
    "get_edocs_document",
}

EXPECTED_RESOURCES = {
    "ecfs://contract",
    "ecfs://dockets",
    "ecfs://taxonomy/spectrum",
    "ecfs://taxonomy/topics",
}

MCP_ACCEPT = "application/json, text/event-stream"


def _parse_mcp_response(resp) -> dict[str, Any]:
    """Parse either plain JSON or SSE (`data: {...}`) MCP Streamable HTTP responses."""
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload:
                    return json.loads(payload)
        raise AssertionError(f"No JSON-RPC data event found in SSE stream: {resp.text!r}")
    return resp.json()


def _rpc(
    client: TestClient,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    token: str | None = None,
    req_id: int = 1,
    headers: dict[str, str] | None = None,
):
    req_headers = {
        "Content-Type": "application/json",
        "Accept": MCP_ACCEPT,
    }
    if token is not None:
        req_headers["Authorization"] = f"Bearer {token}"
    if headers:
        req_headers.update(headers)
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        body["params"] = params
    return client.post("/mcp", json=body, headers=req_headers)


def _make_mock_app(
    tmp_path: Path,
    handler,
    *,
    rpm: int = 60,
    heavy_rpm: int = 10,
    max_response_chars: int = 48000,
    public_host: str = "",
    heavy_concurrency: int = 2,
    clock=None,
):
    tokens_path = tmp_path / "mcp_tokens.json"
    audit_path = tmp_path / "mcp-audit.jsonl"
    raw_token, rec = create_token(tokens_path, label="test-user", rpm=rpm, heavy_rpm=heavy_rpm)
    store = TokenStore(tokens_path)
    limiter = SlidingWindowRateLimiter(clock=clock) if clock else SlidingWindowRateLimiter()
    audit = AuditLogger(audit_path)
    transport = httpx.MockTransport(handler)
    app = create_app(
        research_api_url="http://mock-research.local",
        max_response_chars=max_response_chars,
        http_transport=transport,
        token_store=store,
        rate_limiter=limiter,
        audit_logger=audit,
        public_host=public_host,
        heavy_concurrency=heavy_concurrency,
    )
    return app, raw_token, rec, tokens_path, audit_path


# ---------------------------------------------------------------------------
# 1. Tool & Resource Registration
# ---------------------------------------------------------------------------


def test_all_19_tools_registered_with_readonly_annotations_and_schemas():
    server, _ = create_mcp_server()
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert names == EXPECTED_TOOLS
    assert len(tools) == 19
    for tool in tools:
        assert tool.description and len(tool.description.strip()) > 10, f"empty description on {tool.name}"
        assert isinstance(tool.input_schema, dict)
        assert tool.input_schema.get("type") == "object"
        assert tool.annotations is not None, f"missing annotations on {tool.name}"
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert tool.annotations.idempotent_hint is True
        assert tool.annotations.open_world_hint is False


def test_all_4_resources_registered_and_readable(tmp_path: Path):
    app, raw_token, _, _, _ = _make_mock_app(
        tmp_path, lambda req: httpx.Response(200, json={"ok": True})
    )
    with TestClient(app, base_url="http://127.0.0.1:8006") as client:
        r = _rpc(client, "resources/list", token=raw_token)
        assert r.status_code == 200
        data = _parse_mcp_response(r)
        uris = {res["uri"] for res in data["result"]["resources"]}
        assert uris == EXPECTED_RESOURCES

        # Read each resource and verify meaningful content
        r_contract = _parse_mcp_response(
            _rpc(client, "resources/read", {"uri": "ecfs://contract"}, token=raw_token)
        )
        assert "Hermes Research Agent Contract" in r_contract["result"]["contents"][0]["text"]

        r_dockets = _parse_mcp_response(
            _rpc(client, "resources/read", {"uri": "ecfs://dockets"}, token=raw_token)
        )
        dockets_text = r_dockets["result"]["contents"][0]["text"]
        assert "25-110" in dockets_text
        assert "qdrant_collection: fcc_25_110_trx" in dockets_text
        assert "docs_collection: fcc_docs_trx" in dockets_text

        r_spec = _parse_mcp_response(
            _rpc(client, "resources/read", {"uri": "ecfs://taxonomy/spectrum"}, token=raw_token)
        )
        spec_json = json.loads(r_spec["result"]["contents"][0]["text"])
        band_ids = {t["band_id"] for t in spec_json["terms"]}
        assert "uhf-tv-470-608" in band_ids
        assert "band-sdars-2320-2345" in band_ids

        r_topics = _parse_mcp_response(
            _rpc(client, "resources/read", {"uri": "ecfs://taxonomy/topics"}, token=raw_token)
        )
        topics_json = json.loads(r_topics["result"]["contents"][0]["text"])
        topic_ids = {t["topic_id"] for t in topics_json["terms"]}
        assert "affiliate-network-relationship" in topic_ids


# ---------------------------------------------------------------------------
# 2. Path URL-Encoding & Request Forwarding
# ---------------------------------------------------------------------------


def test_path_url_encoding_and_route_forwarding(tmp_path: Path):
    seen: list[tuple[str, str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.raw_path.decode("ascii"), request.content))
        return httpx.Response(200, json={"ok": True, "path": request.url.raw_path.decode("ascii")})

    app, raw_token, _, _, _ = _make_mock_app(tmp_path, handler)

    with TestClient(app, base_url="http://127.0.0.1:8006") as client:
        calls = [
            ("get_filer_profile", {"name": "National Association of Broadcasters"}),
            ("get_filer_positions", {"name": "AT&T / BellSouth"}),
            ("get_rulemaking_dossier", {"key": "rin:3060-AK00"}),
            ("get_issue_landscape", {"issue_id": "25-322:I02"}),
            ("get_rule_history", {"section": "73.3572"}),
            (
                "get_spectrum_term_filings",
                {"term_id": "band-sdars-2320-2345", "since": "2025-12-19", "include_metadata": True},
            ),
            ("validate_cypher_query", {"cypher": "MATCH (p:Proceeding) RETURN p LIMIT 1"}),
            (
                "run_docket_topic_census",
                {"bureau_id": "25-110", "terms": ["BPS"], "max_filings": 10},
            ),
            (
                "search_edocs_documents",
                {"file_number": "0011022019", "bureau": "WTB", "include_excerpt": True},
            ),
            (
                "get_edocs_document",
                {"doc_number": "DA-25-535", "include_excerpt": True},
            ),
        ]
        for idx, (tool_name, args) in enumerate(calls, 1):
            r = _rpc(client, "tools/call", {"name": tool_name, "arguments": args}, token=raw_token, req_id=idx)
            assert r.status_code == 200
            payload = _parse_mcp_response(r)
            assert payload["result"].get("isError") is not True

        # Blank doc_number raises clean MCP ToolError before hitting FastAPI 307 redirect
        r_blank = _rpc(
            client,
            "tools/call",
            {"name": "get_edocs_document", "arguments": {"doc_number": "   "}},
            token=raw_token,
            req_id=99,
        )
        assert r_blank.status_code == 200
        err_body = _parse_mcp_response(r_blank)
        assert err_body["result"]["isError"] is True
        assert "non-empty" in err_body["result"]["content"][0]["text"]

    raw_paths = [p for _, p, _ in seen]
    assert len(raw_paths) == 10
    assert raw_paths[0] == "/filer/National%20Association%20of%20Broadcasters/profile"
    assert raw_paths[1] == "/filer/AT%26T%20%2F%20BellSouth/positions"
    assert raw_paths[2] == "/rulemaking/rin%3A3060-AK00/dossier"
    assert raw_paths[3] == "/issue/25-322%3AI02/landscape"
    assert raw_paths[4] == "/rule/73.3572/history"
    assert raw_paths[5].startswith("/spectrum/term/band-sdars-2320-2345/filings?")
    assert "since=2025-12-19" in raw_paths[5]
    assert "include_metadata=true" in raw_paths[5]
    assert seen[6][0] == "POST" and seen[6][1] == "/cypher/validate"
    assert json.loads(seen[6][2]) == {"cypher": "MATCH (p:Proceeding) RETURN p LIMIT 1"}
    assert seen[7][0] == "POST" and seen[7][1] == "/docket/25-110/topic-census"
    assert json.loads(seen[7][2])["terms"] == ["BPS"]
    assert raw_paths[8].startswith("/documents/edocs?")
    assert "file_number=0011022019" in raw_paths[8]
    assert "bureau=WTB" in raw_paths[8]
    assert "include_excerpt=true" in raw_paths[8]
    assert raw_paths[9].startswith("/documents/edocs/DA-25-535?")
    assert "include_excerpt=true" in raw_paths[9]


# ---------------------------------------------------------------------------
# 3. Auth Middleware & Hot Reload Revocation
# ---------------------------------------------------------------------------


def test_auth_healthz_bearer_and_instant_revocation(tmp_path: Path):
    app, raw_token, rec, tokens_path, audit_path = _make_mock_app(
        tmp_path, lambda req: httpx.Response(200, json={"ok": True, "nodes": 42})
    )

    with TestClient(app, base_url="http://127.0.0.1:8006") as client:
        # Unauthenticated liveness probe returns 200 without internals
        hz = client.get("/healthz")
        assert hz.status_code == 200
        assert hz.json() == {"ok": True}

        # Missing token -> 401 + WWW-Authenticate: Bearer
        r_missing = _rpc(client, "tools/list", token=None)
        assert r_missing.status_code == 401
        assert r_missing.headers.get("www-authenticate") == "Bearer"

        # Wrong token -> 401
        r_bad = _rpc(client, "tools/list", token="ecfs_mcp_not_a_real_token")
        assert r_bad.status_code == 401

        # Valid token -> 200
        r_ok = _rpc(client, "tools/call", {"name": "ecfs_health", "arguments": {}}, token=raw_token)
        assert r_ok.status_code == 200
        body = _parse_mcp_response(r_ok)
        assert body["result"].get("isError") is not True

        # Revoke token on disk -> immediately rejected on next request (hot reload)
        revoke_token(rec.token_id, tokens_path)
        r_revoked = _rpc(client, "tools/list", token=raw_token)
        assert r_revoked.status_code == 401

    # Audit log checks: entries exist, fields present, ZERO raw bearer tokens
    audit_text = audit_path.read_text(encoding="utf-8")
    assert raw_token not in audit_text
    assert "ecfs_mcp_not_a_real_token" not in audit_text
    entries = [json.loads(line) for line in audit_text.splitlines() if line.strip()]
    assert len(entries) >= 4
    tool_entries = [e for e in entries if e["tool"] == "ecfs_health"]
    assert len(tool_entries) == 1
    assert tool_entries[0]["token_id"] == rec.token_id
    assert tool_entries[0]["duration_ms"] >= 0
    assert tool_entries[0]["response_bytes"] > 0


# ---------------------------------------------------------------------------
# 4. Rate Limiting & Heavy Concurrency Semaphore
# ---------------------------------------------------------------------------


def test_rate_limiter_rpm_and_heavy_rpm(tmp_path: Path):
    now = [1000.0]

    def clock():
        return now[0]

    app, raw_token, _, _, _ = _make_mock_app(
        tmp_path,
        lambda req: httpx.Response(200, json={"ok": True, "results": []}),
        rpm=4,
        heavy_rpm=2,
        clock=clock,
    )

    with TestClient(app, base_url="http://127.0.0.1:8006") as client:
        # 2 heavy calls succeed
        for i in range(2):
            r = _rpc(
                client,
                "tools/call",
                {"name": "search_graphrag", "arguments": {"query": "spectrum"}},
                token=raw_token,
                req_id=i + 1,
            )
            assert r.status_code == 200

        # 3rd heavy call hits heavy_rpm=2 -> 429 + Retry-After
        r_heavy_429 = _rpc(
            client,
            "tools/call",
            {"name": "search_graphrag", "arguments": {"query": "spectrum"}},
            token=raw_token,
            req_id=3,
        )
        assert r_heavy_429.status_code == 429
        assert int(r_heavy_429.headers["retry-after"]) >= 1

        # 2 light calls succeed (bringing total rpm to 4)
        for i in range(2):
            r = _rpc(client, "tools/list", token=raw_token, req_id=10 + i)
            assert r.status_code == 200

        # 5th call hits general rpm=4 -> 429
        r_gen_429 = _rpc(client, "tools/list", token=raw_token, req_id=12)
        assert r_gen_429.status_code == 429

        # Advance clock past 60s window -> allowed again
        now[0] += 61.0
        r_after = _rpc(client, "tools/list", token=raw_token, req_id=13)
        assert r_after.status_code == 200


def test_heavy_semaphore_bounds_concurrency(tmp_path: Path):
    in_flight = 0
    max_in_flight = 0

    async def slow_handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.08)
        in_flight -= 1
        return httpx.Response(200, json={"ok": True, "results": []})

    app, raw_token, _, _, _ = _make_mock_app(
        tmp_path,
        slow_handler,
        rpm=50,
        heavy_rpm=50,
        heavy_concurrency=2,
    )

    async def run_concurrent():
        async with app.app.router.lifespan_context(app.app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8006") as client:
                body = {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "search_graphrag", "arguments": {"query": "broadcast"}},
                }
                headers = {
                    "Authorization": f"Bearer {raw_token}",
                    "Accept": MCP_ACCEPT,
                }
                responses = await asyncio.gather(
                    *(client.post("/mcp", json=body, headers=headers) for _ in range(5))
                )
                assert all(r.status_code == 200 for r in responses)

    asyncio.run(run_concurrent())
    assert max_in_flight == 2


# ---------------------------------------------------------------------------
# 5. Deterministic JSON-Safe Truncation
# ---------------------------------------------------------------------------


def test_truncation_flat_and_nested_lists_remain_valid_json():
    big_flat = {
        "filer": "NAB",
        "positions": [{"issue_id": f"25-110:I{i:02d}", "text": "x" * 200} for i in range(100)],
    }
    trimmed = truncate_payload(big_flat, max_chars=2500)
    serialized = json.dumps(trimmed, ensure_ascii=False, separators=(",", ":"))
    assert len(serialized) <= 2500
    assert trimmed["_truncated"] is True
    assert trimmed["_truncated_field"] == "positions"
    assert trimmed["_total_items"] == 100
    assert 0 < trimmed["_returned_items"] < 100
    assert len(trimmed["positions"]) == trimmed["_returned_items"]
    assert "_hint" in trimmed

    big_nested = {
        "term": {"term_id": "uhf-tv-470-608"},
        "dockets": [
            {
                "docket": "25-110",
                "filings": [{"submission_id": f"sid_{i}", "span": "y" * 250} for i in range(40)],
            },
            {
                "docket": "26-263",
                "filings": [{"submission_id": f"sid_b_{i}", "span": "z" * 250} for i in range(40)],
            },
        ],
    }
    trimmed_nested = truncate_payload(big_nested, max_chars=3000)
    serialized_nested = json.dumps(trimmed_nested, ensure_ascii=False, separators=(",", ":"))
    assert len(serialized_nested) <= 3000
    assert trimmed_nested["_truncated"] is True
    assert trimmed_nested["_truncated_field"] == "dockets.filings"
    assert trimmed_nested["_total_items"] == 80
    assert 0 < trimmed_nested["_returned_items"] < 80


def test_truncation_multiple_large_lists_scales_proportionally_without_wiping_first():
    """Regression for get_filer_trajectory where both positions and stance_shifts exceed cap."""
    big_multi = {
        "filer": {"norm_key": "NAB", "canonical_name": "National Association of Broadcasters"},
        "predecessors": [],
        "positions": [
            {"issue_id": f"25-110:I{i:02d}", "recommendation": "p" * 180}
            for i in range(60)
        ],
        "stance_shifts": [
            {"issue_id": f"25-110:I{i:02d}", "sequence": [{"stance": "support", "note": "s" * 200}]}
            for i in range(50)
        ],
    }
    trimmed = truncate_payload(big_multi, max_chars=4000)
    serialized = json.dumps(trimmed, ensure_ascii=False, separators=(",", ":"))
    assert len(serialized) <= 4000
    assert trimmed["_truncated"] is True
    # Neither list should be silently wiped to [] while the other keeps items
    assert len(trimmed["positions"]) > 0
    assert len(trimmed["stance_shifts"]) > 0
    by_field = {f["field"]: f for f in trimmed["_truncated_fields"]}
    assert "positions" in by_field
    assert "stance_shifts" in by_field
    assert by_field["positions"]["total_items"] == 60
    assert by_field["positions"]["returned_items"] == len(trimmed["positions"])
    assert by_field["stance_shifts"]["total_items"] == 50
    assert by_field["stance_shifts"]["returned_items"] == len(trimmed["stance_shifts"])


def test_docket_filter_forwarded_on_big_payload_tools(tmp_path: Path):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.raw_path.decode("ascii"))
        return httpx.Response(200, json={"ok": True})

    app, raw_token, _, _, _ = _make_mock_app(tmp_path, handler)
    with TestClient(app, base_url="http://127.0.0.1:8006") as client:
        for idx, (tool_name, args) in enumerate(
            [
                ("get_filer_positions", {"name": "NAB", "docket": "25-110"}),
                ("get_filer_trajectory", {"name": "NAB", "docket": "25-110"}),
                ("get_spectrum_term_filings", {"term_id": "uhf-tv-470-608", "docket": "26-263"}),
            ],
            1,
        ):
            r = _rpc(client, "tools/call", {"name": tool_name, "arguments": args}, token=raw_token, req_id=idx)
            assert r.status_code == 200
            assert _parse_mcp_response(r)["result"].get("isError") is not True

    assert seen[0] == "/filer/NAB/positions?docket=25-110"
    assert seen[1] == "/filer/NAB/trajectory?docket=25-110"
    assert "docket=26-263" in seen[2]


# ---------------------------------------------------------------------------
# 6. Upstream Error & Timeout Mapping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status_code,detail",
    [
        (404, "docket 99-999 not found"),
        (422, "community_size must be between 1 and 500"),
        (503, "Embedding service unavailable"),
    ],
)
def test_upstream_http_errors_map_to_mcp_tool_errors(tmp_path: Path, status_code: int, detail: str):
    app, raw_token, _, _, _ = _make_mock_app(
        tmp_path, lambda req: httpx.Response(status_code, json={"detail": detail})
    )
    with TestClient(app, base_url="http://127.0.0.1:8006") as client:
        r = _rpc(
            client,
            "tools/call",
            {"name": "get_docket_dossier", "arguments": {"bureau_id": "99-999"}},
            token=raw_token,
        )
        assert r.status_code == 200
        body = _parse_mcp_response(r)
        assert body["result"]["isError"] is True
        err_text = body["result"]["content"][0]["text"]
        assert str(status_code) in err_text
        assert detail in err_text
        assert "Traceback" not in err_text


def test_upstream_timeout_maps_to_clean_mcp_tool_error(tmp_path: Path):
    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    app, raw_token, _, _, _ = _make_mock_app(tmp_path, timeout_handler)
    with TestClient(app, base_url="http://127.0.0.1:8006") as client:
        r = _rpc(
            client,
            "tools/call",
            {"name": "ecfs_health", "arguments": {}},
            token=raw_token,
        )
        assert r.status_code == 200
        body = _parse_mcp_response(r)
        assert body["result"]["isError"] is True
        err_text = body["result"]["content"][0]["text"]
        assert "timed out" in err_text.lower()
        assert "Traceback" not in err_text


# ---------------------------------------------------------------------------
# 7. TransportSecuritySettings (DNS Rebinding / Public Host Header)
# ---------------------------------------------------------------------------


def test_transport_security_allows_configured_public_host_and_rejects_evil_host(tmp_path: Path):
    app, raw_token, _, _, _ = _make_mock_app(
        tmp_path,
        lambda req: httpx.Response(200, json={"ok": True}),
        public_host="mcp.example.org",
    )
    with TestClient(app, base_url="http://127.0.0.1:8006") as client:
        r_pub = _rpc(client, "tools/list", token=raw_token, headers={"Host": "mcp.example.org"})
        assert r_pub.status_code == 200

        r_evil = _rpc(client, "tools/list", token=raw_token, headers={"Host": "evil.attacker.invalid"})
        assert r_evil.status_code in (403, 421)


# ---------------------------------------------------------------------------
# 8. Token CLI Lifecycle & 0600 File Permissions
# ---------------------------------------------------------------------------


def test_token_cli_create_list_revoke_and_permissions(tmp_path: Path, capsys):
    store_path = tmp_path / "tokens.json"

    rc = mcp_tokens.main(["--path", str(store_path), "create", "--label", "alice-external", "--rpm", "45", "--heavy-rpm", "5"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "token_id:" in out
    assert "token:" in out
    token_id = next(line.split()[-1] for line in out.splitlines() if line.startswith("token_id:"))
    plaintext = next(line.split()[-1] for line in out.splitlines() if line.startswith("token:"))
    assert plaintext.startswith("ecfs_mcp_")

    # Verify file mode is 0600 and plaintext is NOT stored on disk
    mode = stat.S_IMODE(os.stat(store_path).st_mode)
    assert mode == 0o600
    raw_disk = store_path.read_text(encoding="utf-8")
    assert plaintext not in raw_disk

    # list never prints hashes or plaintext
    rc = mcp_tokens.main(["--path", str(store_path), "list"])
    assert rc == 0
    list_out = capsys.readouterr().out
    assert token_id in list_out
    assert "alice-external" in list_out
    assert plaintext not in list_out
    records = list_tokens(store_path)
    assert records[0].sha256 not in list_out
    assert records[0].rpm == 45
    assert records[0].heavy_rpm == 5

    # revoke disables token and preserves 0600
    rc = mcp_tokens.main(["--path", str(store_path), "revoke", token_id])
    assert rc == 0
    assert stat.S_IMODE(os.stat(store_path).st_mode) == 0o600
    assert list_tokens(store_path)[0].enabled is False


def test_token_cli_direct_script_invocation(tmp_path: Path):
    import subprocess, sys

    store_path = tmp_path / "script_tokens.json"
    script = Path(__file__).resolve().parent.parent / "tools" / "mcp_tokens.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--path", str(store_path), "list"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "No tokens found" in proc.stdout
