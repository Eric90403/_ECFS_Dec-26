"""Live MCP protocol smoke tests against running ecfs-mcp.service (:8006) -> ecfs-research.service (:8005)."""
from __future__ import annotations

import asyncio
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from lib.mcp_auth import (
    _read_records_file,
    _write_records_atomic,
    create_token,
    default_tokens_path,
)

MCP_BASE = os.environ.get("ECFS_MCP_TEST_URL", "http://127.0.0.1:8006")
MCP_ENDPOINT = f"{MCP_BASE.rstrip('/')}/mcp"


@pytest.fixture(scope="module")
def live_bearer_token() -> str:
    """Use ECFS_MCP_TEST_TOKEN if set, else mint and clean up an ephemeral local test token."""
    env_tok = os.environ.get("ECFS_MCP_TEST_TOKEN")
    if env_tok:
        yield env_tok
        return

    store_path: Path = default_tokens_path()
    existed_before = store_path.exists()
    plaintext, rec = create_token(store_path, label="pytest-smoke-ephemeral", rpm=120, heavy_rpm=30)
    try:
        yield plaintext
    finally:
        if store_path.exists():
            remaining = [r for r in _read_records_file(store_path) if r.token_id != rec.token_id]
            if not remaining and not existed_before:
                store_path.unlink(missing_ok=True)
            else:
                _write_records_atomic(store_path, remaining)


def _extract_tool_json(result) -> dict:
    assert not result.is_error, f"Unexpected MCP tool error: {result.content}"
    if result.structured_content is not None:
        return result.structured_content
    text = result.content[0].text
    return json.loads(text)


def test_live_healthz_and_unauthenticated_401():
    with urllib.request.urlopen(f"{MCP_BASE}/healthz", timeout=10) as resp:
        assert resp.status == 200
        assert json.loads(resp.read().decode()) == {"ok": True}

    req = urllib.request.Request(
        MCP_ENDPOINT,
        data=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(req, timeout=10)
    assert exc_info.value.code == 401


def test_live_mcp_protocol_end_to_end(live_bearer_token: str):
    async def _run():
        http_client = create_mcp_http_client(
            headers={"Authorization": f"Bearer {live_bearer_token}"}
        )
        async with http_client:
            async with streamable_http_client(MCP_ENDPOINT, http_client=http_client) as (
                read_stream,
                write_stream,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    init = await session.initialize()
                    assert init.server_info.name == "ecfs-research"

                    tools_res = await session.list_tools()
                    assert len(tools_res.tools) == 19

                    resources_res = await session.list_resources()
                    assert len(resources_res.resources) == 4

                    # 1. ecfs_health
                    health = _extract_tool_json(await session.call_tool("ecfs_health", {}))
                    assert health["ok"] is True and health["nodes"] > 0

                    # 2. get_docket_dossier
                    dossier = _extract_tool_json(
                        await session.call_tool("get_docket_dossier", {"bureau_id": "22-459"})
                    )
                    assert dossier["docket"] == "22-459"

                    # 3. get_spectrum_term_filings
                    spec = _extract_tool_json(
                        await session.call_tool(
                            "get_spectrum_term_filings",
                            {"term_id": "band-sdars-2320-2345", "since": "2025-12-19"},
                        )
                    )
                    assert spec["term"]["term_id"] == "band-sdars-2320-2345"
                    assert spec["summary"]["filings"] > 0

                    # 4. validate_cypher_query
                    obqc = _extract_tool_json(
                        await session.call_tool(
                            "validate_cypher_query",
                            {"cypher": "MATCH (p:Proceeding) RETURN p.bureau_id LIMIT 1"},
                        )
                    )
                    assert obqc["valid"] is True

                    # 5. get_docket_anchor
                    anchor = _extract_tool_json(
                        await session.call_tool(
                            "get_docket_anchor",
                            {"bureau_id": "25-110", "query": "BPS"},
                        )
                    )
                    assert anchor["anchor_file"] == "noi.txt"
                    assert len(anchor["query_hits"]) >= 1

                    # 6. run_docket_topic_census
                    census = _extract_tool_json(
                        await session.call_tool(
                            "run_docket_topic_census",
                            {"bureau_id": "25-110", "terms": ["BPS"], "max_filings": 10},
                        )
                    )
                    assert census["docket"] == "25-110"
                    assert census["corpus_stats"]["total_chunks"] > 0

                    # 7. search_edocs_documents & get_edocs_document
                    edocs_search = _extract_tool_json(
                        await session.call_tool(
                            "search_edocs_documents",
                            {"file_number": "0011022019", "include_excerpt": True},
                        )
                    )
                    assert edocs_search["count"] >= 1
                    assert edocs_search["documents"][0]["doc_number"] == "DA-25-535"
                    assert "IT IS ORDERED" in (edocs_search["documents"][0]["excerpt"] or "")

                    edocs_single = _extract_tool_json(
                        await session.call_tool(
                            "get_edocs_document",
                            {"doc_number": "DA-25-535"},
                        )
                    )
                    assert edocs_single["document_key"] == "fcc:DA-25-535"
                    assert edocs_single["bureaus"] == ["WTB"]

                    # 8. Clean MCP tool error on upstream 404
                    err_res = await session.call_tool("get_docket_dossier", {"bureau_id": "99-999"})
                    assert err_res.is_error is True
                    assert "404" in err_res.content[0].text

    asyncio.run(_run())
