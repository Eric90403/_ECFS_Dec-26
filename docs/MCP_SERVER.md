# ECFS Read-Only MCP Server (`:8006`)

`load/mcp_server.py` exposes the ECFS Research API (`load/research_api.py`, `:8005`) over the **Model Context Protocol (MCP)** using **Streamable HTTP** (`stateless_http=True`, path `/mcp`).

---

## 1. Architecture

```text
MCP Clients (Hermes, Claude Code, Cursor, VS Code, mcp-remote)
   │  HTTPS + Authorization: Bearer <token>
   ▼
Optional Reverse Proxy / Tunnel (TLS termination, edge rate limits)
   │  http://127.0.0.1:8006/mcp
   ▼
ECFS MCP Sidecar (load/mcp_server.py — ecfs-mcp.service, :8006)
   │  Bearer auth → per-token rate limit → heavy semaphore → JSONL audit → httpx
   ▼
ECFS Research API (load/research_api.py — ecfs-research.service, :8005)
   │  Read-only Neo4j (:7687), Qdrant (:6333), Embed (:8003), Rerank (:8004)
```

- **Thin HTTP sidecar:** Wraps `:8005` rather than importing database drivers directly, preserving `load/research_api.py` as the single source of truth and keeping `NEO4J_PASSWORD` and write permissions isolated from `:8006`.
- **Stateless Streamable HTTP:** Uses `stateless_http=True` so requests survive reverse-proxy reconnects without in-memory session affinity.
- **Strictly read-only:** Every tool declares `ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)`.

---

## 2. Security Model

- **Unauthenticated liveness probe:** `GET /healthz` returns `200 {"ok": true}` with no internal state or graph counts for reverse-proxy health checks.
- **Hashed per-user Bearer tokens (`lib/mcp_auth.py`, `tools/mcp_tokens.py`):**
  - Every request to `/mcp` requires `Authorization: Bearer <token>`.
  - Plaintext tokens (`ecfs_mcp_<32-byte urlsafe>`) are printed once at mint time; only SHA-256 digests are persisted to `/mnt/data/_ECFS_/mcp_tokens.json` (mode `0600`, configurable via `ECFS_MCP_TOKENS_PATH`).
  - Comparisons use `hmac.compare_digest`. The store hot-reloads on file stat changes so token revocations take effect immediately without restarting `ecfs-mcp.service`.
  - Missing, invalid, or revoked tokens return `401 Unauthorized` with `WWW-Authenticate: Bearer`.
- **Per-token rate limits & concurrency bounds:**
  - Sliding 60-second window per `token_id`: defaults `60 req/min` overall and `10 req/min` for heavy tools (`search_graphrag`, `run_docket_topic_census`, `get_filer_coalition`), returning `429 Too Many Requests` + `Retry-After`.
  - Global `asyncio.Semaphore(2)` bounds concurrent heavy-tool execution so external traffic cannot saturate GPU inference or Neo4j GDS memory.
- **DNS-rebinding protection:** Configures MCP `TransportSecuritySettings` to allow only loopback hosts (`127.0.0.1`, `localhost`) plus `ECFS_MCP_PUBLIC_HOST` when set.
- **Deterministic payload cap:** Responses larger than `ECFS_MCP_MAX_RESPONSE_CHARS` (default `48000`) are cleanly trimmed on their largest list field(s) while remaining valid JSON — scaling competing large lists proportionally when multiple lists exceed the cap so no field is silently emptied — with `_truncated`, `_truncated_field`, `_truncated_fields`, `_total_items`, `_returned_items`, and `_hint` metadata. Big-payload tools (`get_filer_positions`, `get_filer_trajectory`, `get_spectrum_term_filings`) also accept an optional `docket` filter to drill into prolific filers or broad spectrum bands without truncation.
- **Audit logging:** Appends JSONL entries (`ts`, `token_id`, `label`, `method`, `tool`, `args_summary`, `status`, `http_status`, `duration_ms`, `response_bytes`) to `$ECFS_LOG_ROOT/mcp-audit.jsonl` (default `/mnt/data/_ECFS_/logs/mcp-audit.jsonl`). Raw Bearer tokens and `Authorization` headers are never logged.

---

## 3. Exposed Tools (19) & Discovery Resources (4)

### Tools

| Tool | Upstream `:8005` Route | Heavy? |
|---|---|---|
| `ecfs_health` | `GET /health` | No |
| `get_rulemaking_dossier` | `GET /rulemaking/{key}/dossier` | No |
| `get_docket_dossier` | `GET /docket/{bureau_id}/dossier` | No |
| `get_filer_profile` | `GET /filer/{name}/profile` | No |
| `get_docket_positions` | `GET /docket/{bureau_id}/positions` | No |
| `get_filer_positions` | `GET /filer/{name}/positions` | No |
| `get_issue_landscape` | `GET /issue/{issue_id}/landscape` | No |
| `get_topic_positions` | `GET /topic/{topic_id}/positions` | No |
| `get_spectrum_term_filings` | `GET /spectrum/term/{term_id}/filings` | No |
| `get_rule_history` | `GET /rule/{section}/history` | No |
| `get_filer_coalition` | `GET /coalition/{seed}` | **Yes** |
| `validate_cypher_query` | `POST /cypher/validate` | No |
| `get_band_trajectory` | `GET /band/{band_id}/trajectory` | No |
| `get_filer_trajectory` | `GET /filer/{name}/trajectory` | No |
| `search_graphrag` | `POST /search/graphrag` | **Yes** |
| `get_docket_anchor` | `GET /docket/{bureau_id}/anchor` | No |
| `run_docket_topic_census` | `POST /docket/{bureau_id}/topic-census` | **Yes** |
| `search_edocs_documents` | `GET /documents/edocs` | No |
| `get_edocs_document` | `GET /documents/edocs/{doc_number}` | No |

### Discovery Resources

| URI | Source | Purpose |
|---|---|---|
| `ecfs://contract` | `docs/HERMES_AGENT_CONTRACT.md` | Citation rules, coverage caveats, and read-only guardrails |
| `ecfs://dockets` | `dockets.yaml` (enriched at read time) | Enriched dockets with computed `qdrant_collection` names and `docs_collection` |
| `ecfs://taxonomy/spectrum` | `taxonomy/spectrum_bands.yaml` | Compact list of certified `band_id` terms and MHz bounds |
| `ecfs://taxonomy/topics` | `taxonomy/policy_topics.yaml` | Compact list of certified `topic_id` terms and scope notes |

---

## 4. Operator CLI & Service Commands

### Token management (`tools/mcp_tokens.py`)

```bash
# Mint a per-user token (prints plaintext once to stdout)
venv/bin/python tools/mcp_tokens.py create --label alice-external --rpm 60 --heavy-rpm 10

# List token metadata (never prints hashes or secrets)
venv/bin/python tools/mcp_tokens.py list

# Revoke a token immediately (hot-reloaded without restarting the service)
venv/bin/python tools/mcp_tokens.py revoke tok_a1b2c3d4
```

### Local run & systemd service

```bash
# Run interactively on loopback
venv/bin/uvicorn load.mcp_server:app --host 127.0.0.1 --port 8006

# Manage user systemd service
systemctl --user status ecfs-mcp.service
systemctl --user restart ecfs-mcp.service
journalctl --user -u ecfs-mcp.service -f

# Tail JSONL audit log
tail -f /mnt/data/_ECFS_/logs/mcp-audit.jsonl
```

Example user systemd unit (`~/.config/systemd/user/ecfs-mcp.service`):

```ini
[Unit]
Description=ECFS Read-Only MCP Server (Streamable HTTP, :8006)
After=ecfs-research.service
Wants=ecfs-research.service

[Service]
Type=simple
ExecStart=/path/to/_ECFS_/venv/bin/uvicorn load.mcp_server:app --host 127.0.0.1 --port 8006
WorkingDirectory=/path/to/_ECFS_
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

### Configuration (`.env`, non-secret only)

- `ECFS_MCP_HOST` (default `127.0.0.1`)
- `ECFS_MCP_PORT` (default `8006`)
- `ECFS_MCP_PUBLIC_HOST` (optional external hostname, e.g. `mcp.<domain>`, added to DNS-rebinding allowlist)
- `ECFS_MCP_TOKENS_PATH` (default `/mnt/data/_ECFS_/mcp_tokens.json`)
- `ECFS_MCP_MAX_RESPONSE_CHARS` (default `48000`)
- `ECFS_RESEARCH_API_URL` (default `http://127.0.0.1:8005`)

### Reverse Proxy / Tunnel Deployment Notes

When exposing `:8006` behind a TLS-terminating reverse proxy or WireGuard tunnel (e.g., Traefik, Caddy, Nginx, or Pangolin):

- **DNS-rebinding allowlist:** Set `ECFS_MCP_PUBLIC_HOST=mcp.<domain>` in `.env` and restart `ecfs-mcp.service`, otherwise the MCP SDK rejects proxied `Host` headers with `403`/`421`.
- **Disable proxy SSO on `/mcp`:** Programmatic MCP clients authenticate via `Authorization: Bearer <token>`, not browser cookies. Redirecting unauthenticated requests to an HTML SSO login page breaks MCP clients; let `ecfs-mcp.service` enforce Bearer auth (`401` + `WWW-Authenticate: Bearer`).
- **Plain HTTP upstream over loopback/tunnel:** Terminate TLS at the edge proxy and forward **HTTP** (not HTTPS) to `http://127.0.0.1:8006`. Forwarding HTTPS to `uvicorn` triggers `Invalid HTTP request received` (`500`).
- **Health probe path:** Point proxy health checks at `/healthz` (`200 {"ok": true}` without auth), not `/` or `/mcp` (which return `401`).
- **Avoid CDN buffering:** Use DNS-only (unproxied) records so the reverse proxy terminates Let's Encrypt TLS directly and streams SSE / Streamable HTTP responses without proxy buffering or idle-timeout interference.

---

## 5. Client Configuration Examples

Replace `https://mcp.<domain>/mcp` with your deployment URL (or `http://127.0.0.1:8006/mcp` locally) and `<token>` with your issued Bearer token (or a secret-reference variable where supported).

### Hermes (`~/.hermes/config.yaml`)

Store your Bearer token as `ECFS_MCP_TOKEN` in Hermes secret storage and reference it in the header:

```yaml
mcp_servers:
  ecfs:
    url: "https://mcp.<domain>/mcp"
    headers:
      Authorization: "Bearer ${ECFS_MCP_TOKEN}"
```

### Claude Code

```bash
claude mcp add --transport http ecfs https://mcp.<domain>/mcp \
  --header "Authorization: Bearer <token>"
```

### Cursor / VS Code (`mcp.json`)

```json
{
  "mcpServers": {
    "ecfs": {
      "url": "https://mcp.<domain>/mcp",
      "headers": {
        "Authorization": "Bearer <token>"
      }
    }
  }
}
```

### Claude Desktop (via `mcp-remote`)

```json
{
  "mcpServers": {
    "ecfs": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://mcp.<domain>/mcp",
        "--header",
        "Authorization: Bearer <token>"
      ]
    }
  }
}
```

---

## 6. Verification

```bash
# Offline unit tests (mocked :8005, no Neo4j/Qdrant required)
venv/bin/python -m pytest tests/test_mcp_server.py -q

# Live MCP protocol smoke tests against running :8006 -> :8005
venv/bin/python -m pytest tests/test_mcp_service.py -q
```
