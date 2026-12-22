"""Authentication, rate limiting, concurrency bounds, and audit logging for the ECFS MCP sidecar.

Security design:
- Tokens are stored as SHA-256 hex digests in a mode-0600 JSON file outside git
  (default `/mnt/data/_ECFS_/mcp_tokens.json`, override via `ECFS_MCP_TOKENS_PATH`).
- Hot-reloads token records whenever file mtime/size/inode changes so revocations
  take effect immediately without restarting `ecfs-mcp.service`.
- Raw ASGI middleware (not BaseHTTPMiddleware) so Streamable HTTP / SSE responses
  stream without buffering.
- Never logs raw bearer tokens or Authorization headers.
"""
from __future__ import annotations

import asyncio
import collections
import contextvars
import dataclasses
import datetime as dt
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from lib import config

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "ecfs_mcp_"
HEAVY_TOOLS: frozenset[str] = frozenset({
    "search_graphrag",
    "run_docket_topic_census",
    "get_filer_coalition",
})
MAX_PEEK_BODY_BYTES = 4 * 1024 * 1024  # 4 MiB, matches MCP SDK default

_RAW_TOKEN_RE = re.compile(r"(?:Bearer\s+\S+|ecfs_mcp_[A-Za-z0-9_-]+)", re.IGNORECASE)

current_token_var: contextvars.ContextVar[TokenRecord | None] = contextvars.ContextVar(
    "ecfs_mcp_current_token", default=None
)


def default_tokens_path() -> Path:
    env_val = os.environ.get("ECFS_MCP_TOKENS_PATH")
    if env_val:
        return Path(env_val)
    return config.DATA_ROOT / "mcp_tokens.json"


def default_audit_log_path() -> Path:
    log_root = os.environ.get("ECFS_LOG_ROOT")
    base = Path(log_root) if log_root else config.LOG_ROOT
    return base / "mcp-audit.jsonl"


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@dataclasses.dataclass(frozen=True)
class TokenRecord:
    token_id: str
    label: str
    sha256: str
    enabled: bool = True
    rpm: int = 60
    heavy_rpm: int = 10
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "token_id": self.token_id,
            "label": self.label,
            "sha256": self.sha256,
            "enabled": self.enabled,
            "rpm": self.rpm,
            "heavy_rpm": self.heavy_rpm,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TokenRecord:
        return cls(
            token_id=str(data["token_id"]),
            label=str(data.get("label", "")),
            sha256=str(data["sha256"]).lower(),
            enabled=bool(data.get("enabled", True)),
            rpm=max(1, int(data.get("rpm", 60))),
            heavy_rpm=max(1, int(data.get("heavy_rpm", 10))),
            created_at=str(data.get("created_at", "")),
        )


def _read_records_file(path: Path) -> list[TokenRecord]:
    if not path.is_file():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = raw.get("tokens", [])
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValueError(f"Unsupported token store format in {path}")
    return [TokenRecord.from_dict(item) for item in items]


def _write_records_atomic(path: Path, records: list[TokenRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps([r.to_dict() for r in records], indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".mcp_tokens_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def create_token(
    path: Path | None = None,
    *,
    label: str,
    rpm: int = 60,
    heavy_rpm: int = 10,
) -> tuple[str, TokenRecord]:
    """Create and persist a new Bearer token, returning `(plaintext, record)`."""
    if not label or not label.strip():
        raise ValueError("label must be non-empty")
    if rpm < 1 or heavy_rpm < 1:
        raise ValueError("rpm and heavy_rpm must be >= 1")
    store_path = path or default_tokens_path()
    records = _read_records_file(store_path)
    existing_ids = {r.token_id for r in records}
    token_id = f"tok_{secrets.token_hex(4)}"
    while token_id in existing_ids:
        token_id = f"tok_{secrets.token_hex(4)}"
    plaintext = f"{TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    record = TokenRecord(
        token_id=token_id,
        label=label.strip(),
        sha256=hash_token(plaintext),
        enabled=True,
        rpm=int(rpm),
        heavy_rpm=int(heavy_rpm),
        created_at=now_iso,
    )
    records.append(record)
    _write_records_atomic(store_path, records)
    return plaintext, record


def list_tokens(path: Path | None = None) -> list[TokenRecord]:
    store_path = path or default_tokens_path()
    return _read_records_file(store_path)


def revoke_token(token_id: str, path: Path | None = None) -> TokenRecord:
    store_path = path or default_tokens_path()
    records = _read_records_file(store_path)
    updated: list[TokenRecord] = []
    target: TokenRecord | None = None
    for rec in records:
        if rec.token_id == token_id:
            target = dataclasses.replace(rec, enabled=False)
            updated.append(target)
        else:
            updated.append(rec)
    if target is None:
        raise KeyError(f"token_id not found: {token_id}")
    _write_records_atomic(store_path, updated)
    return target


class TokenStore:
    """Hot-reloading SHA-256 token store keyed on file stat signature."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_tokens_path()
        self._stat_sig: tuple[int, int, int] | None = None
        self._records: list[TokenRecord] = []

    def _refresh_if_changed(self) -> None:
        try:
            st = self.path.stat()
        except FileNotFoundError:
            self._stat_sig = None
            self._records = []
            return
        sig = (st.st_mtime_ns, st.st_size, st.st_ino)
        if sig == self._stat_sig:
            return
        try:
            self._records = _read_records_file(self.path)
            self._stat_sig = sig
        except Exception as exc:
            logger.error("Failed to reload MCP token store %s: %s", self.path, exc)
            # Fail closed on corrupt token file rather than serving stale revoked creds.
            self._records = []
            self._stat_sig = None

    def verify(self, raw_token: str) -> TokenRecord | None:
        if not raw_token:
            return None
        self._refresh_if_changed()
        digest = hash_token(raw_token)
        matched: TokenRecord | None = None
        for rec in self._records:
            if not rec.enabled:
                continue
            if hmac.compare_digest(rec.sha256, digest):
                matched = rec
        return matched


class SlidingWindowRateLimiter:
    """In-memory per-token 60-second sliding-window rate limiter."""

    def __init__(
        self,
        *,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window_seconds = window_seconds
        self._clock = clock
        self._general: dict[str, collections.deque[float]] = {}
        self._heavy: dict[str, collections.deque[float]] = {}

    def _prune(self, dq: collections.deque[float], cutoff: float) -> None:
        while dq and dq[0] <= cutoff:
            dq.popleft()

    def check_and_record(self, token: TokenRecord, *, heavy: bool = False) -> tuple[bool, int]:
        now = self._clock()
        cutoff = now - self.window_seconds
        gen_q = self._general.setdefault(token.token_id, collections.deque())
        self._prune(gen_q, cutoff)
        if len(gen_q) >= token.rpm:
            retry_after = max(1, math.ceil(self.window_seconds - (now - gen_q[0])))
            return False, retry_after

        heavy_q = self._heavy.setdefault(token.token_id, collections.deque())
        if heavy:
            self._prune(heavy_q, cutoff)
            if len(heavy_q) >= token.heavy_rpm:
                retry_after = max(1, math.ceil(self.window_seconds - (now - heavy_q[0])))
                return False, retry_after

        gen_q.append(now)
        if heavy:
            heavy_q.append(now)
        return True, 0


def redact_secrets(text: str) -> str:
    return _RAW_TOKEN_RE.sub("[REDACTED]", text)


def summarize_arguments(arguments: Any, *, max_len: int = 240) -> str:
    if not isinstance(arguments, dict) or not arguments:
        return ""
    parts: list[str] = []
    for k in sorted(arguments):
        v = arguments[k]
        if isinstance(v, str):
            val = redact_secrets(v)
            if len(val) > 60:
                val = val[:57] + "..."
            parts.append(f"{k}={val!r}")
        elif isinstance(v, list):
            parts.append(f"{k}=list[{len(v)}]")
        elif isinstance(v, dict):
            parts.append(f"{k}=dict[{len(v)}]")
        else:
            parts.append(f"{k}={v!r}")
    summary = ", ".join(parts)
    if len(summary) > max_len:
        summary = summary[: max_len - 3] + "..."
    return summary


class AuditLogger:
    """Append-only JSONL audit logger for MCP calls."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_audit_log_path()

    def log(
        self,
        *,
        token_id: str | None,
        label: str | None,
        method: str | None,
        tool: str | None,
        args_summary: str,
        status: str,
        http_status: int,
        duration_ms: float,
        response_bytes: int,
    ) -> None:
        entry = {
            "ts": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "token_id": token_id,
            "label": label,
            "method": method,
            "tool": tool,
            "args_summary": redact_secrets(args_summary),
            "status": status,
            "http_status": http_status,
            "duration_ms": round(duration_ms, 2),
            "response_bytes": response_bytes,
        }
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError as exc:
            logger.warning("Failed to write MCP audit entry to %s: %s", self.path, exc)


def _extract_bearer(headers: list[tuple[bytes, bytes]]) -> str | None:
    for key, value in headers:
        if key.lower() == b"authorization":
            text = value.decode("latin-1").strip()
            parts = text.split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
                return parts[1].strip()
            return None
    return None


def _inspect_jsonrpc(body: bytes) -> tuple[str | None, str | None, str]:
    """Extract `(rpc_method, tool_name, args_summary)` from a JSON-RPC request body."""
    if not body:
        return None, None, ""
    try:
        payload = json.loads(body)
    except Exception:
        return None, None, ""
    if isinstance(payload, list) and payload:
        payload = payload[0]
    if not isinstance(payload, dict):
        return None, None, ""
    method = payload.get("method")
    if not isinstance(method, str):
        return None, None, ""
    params = payload.get("params")
    if method == "tools/call" and isinstance(params, dict):
        tool_name = params.get("name") if isinstance(params.get("name"), str) else None
        args_summary = summarize_arguments(params.get("arguments"))
        return method, tool_name, args_summary
    if method == "resources/read" and isinstance(params, dict):
        uri = params.get("uri")
        return method, None, summarize_arguments({"uri": uri}) if isinstance(uri, str) else ""
    return method, None, ""


async def _send_json(
    send: Callable[[dict[str, Any]], Any],
    status_code: int,
    payload: dict[str, Any],
    extra_headers: list[tuple[bytes, bytes]] | None = None,
) -> int:
    body = json.dumps(payload).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})
    return len(body)


class MCPAuthMiddleware:
    """Raw ASGI middleware enforcing /healthz liveness, Bearer auth, rate limits, heavy semaphore, and audit log."""

    def __init__(
        self,
        app: Any,
        *,
        token_store: TokenStore | None = None,
        rate_limiter: SlidingWindowRateLimiter | None = None,
        audit_logger: AuditLogger | None = None,
        heavy_concurrency: int = 2,
        heavy_tools: frozenset[str] = HEAVY_TOOLS,
    ) -> None:
        self.app = app
        self.token_store = token_store or TokenStore()
        self.rate_limiter = rate_limiter or SlidingWindowRateLimiter()
        self.audit_logger = audit_logger or AuditLogger()
        self.heavy_semaphore = asyncio.Semaphore(max(1, heavy_concurrency))
        self.heavy_tools = heavy_tools

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        http_method = scope.get("method", "GET").upper()

        # Unauthenticated liveness probe for Pangolin/Traefik (exposes zero internals).
        if path == "/healthz" and http_method in ("GET", "HEAD"):
            body = b"" if http_method == "HEAD" else b'{"ok":true}'
            headers = [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(b'{"ok":true}')).encode("ascii")),
            ]
            await send({"type": "http.response.start", "status": 200, "headers": headers})
            await send({"type": "http.response.body", "body": body, "more_body": False})
            return

        start = time.monotonic()
        raw_token = _extract_bearer(scope.get("headers") or [])
        token = self.token_store.verify(raw_token or "")
        if token is None:
            resp_bytes = await _send_json(
                send,
                401,
                {"error": "unauthorized"},
                extra_headers=[(b"www-authenticate", b"Bearer")],
            )
            self.audit_logger.log(
                token_id=None,
                label=None,
                method=http_method,
                tool=None,
                args_summary="",
                status="unauthorized",
                http_status=401,
                duration_ms=(time.monotonic() - start) * 1000.0,
                response_bytes=resp_bytes,
            )
            return

        # Buffer POST body (bounded) so we can inspect JSON-RPC method/tool before forwarding.
        rpc_method: str | None = None
        tool_name: str | None = None
        args_summary = ""
        replay_receive = receive

        if http_method == "POST":
            chunks: list[bytes] = []
            total = 0
            too_large = False
            while True:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    return
                if msg["type"] == "http.request":
                    chunk = msg.get("body", b"")
                    if chunk:
                        total += len(chunk)
                        if total > MAX_PEEK_BODY_BYTES:
                            too_large = True
                            break
                        chunks.append(chunk)
                    if not msg.get("more_body", False):
                        break
            if too_large:
                resp_bytes = await _send_json(send, 413, {"error": "request_too_large"})
                self.audit_logger.log(
                    token_id=token.token_id,
                    label=token.label,
                    method=http_method,
                    tool=None,
                    args_summary="",
                    status="payload_too_large",
                    http_status=413,
                    duration_ms=(time.monotonic() - start) * 1000.0,
                    response_bytes=resp_bytes,
                )
                return
            body_bytes = b"".join(chunks)
            rpc_method, tool_name, args_summary = _inspect_jsonrpc(body_bytes)
            delivered = False

            async def _replay_receive() -> dict[str, Any]:
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return await receive()

            replay_receive = _replay_receive

        is_heavy = bool(tool_name and tool_name in self.heavy_tools)
        allowed, retry_after = self.rate_limiter.check_and_record(token, heavy=is_heavy)
        if not allowed:
            resp_bytes = await _send_json(
                send,
                429,
                {"error": "rate_limited", "retry_after": retry_after},
                extra_headers=[(b"retry-after", str(retry_after).encode("ascii"))],
            )
            self.audit_logger.log(
                token_id=token.token_id,
                label=token.label,
                method=rpc_method or http_method,
                tool=tool_name,
                args_summary=args_summary,
                status="rate_limited",
                http_status=429,
                duration_ms=(time.monotonic() - start) * 1000.0,
                response_bytes=resp_bytes,
            )
            return

        state = scope.setdefault("state", {})
        state["mcp_token"] = token
        cv_token = current_token_var.set(token)

        http_status = 500
        response_bytes = 0
        status_label = "ok"

        async def _counting_send(message: dict[str, Any]) -> None:
            nonlocal http_status, response_bytes
            if message["type"] == "http.response.start":
                http_status = int(message.get("status", 500))
            elif message["type"] == "http.response.body":
                response_bytes += len(message.get("body", b""))
            await send(message)

        try:
            if is_heavy:
                async with self.heavy_semaphore:
                    await self.app(scope, replay_receive, _counting_send)
            else:
                await self.app(scope, replay_receive, _counting_send)
            if http_status >= 400:
                status_label = "error"
        except Exception:
            status_label = "exception"
            raise
        finally:
            current_token_var.reset(cv_token)
            self.audit_logger.log(
                token_id=token.token_id,
                label=token.label,
                method=rpc_method or http_method,
                tool=tool_name,
                args_summary=args_summary,
                status=status_label,
                http_status=http_status,
                duration_ms=(time.monotonic() - start) * 1000.0,
                response_bytes=response_bytes,
            )
