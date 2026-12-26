"""Pinned fetch client for fcc.gov hosts (ECFS, docs.fcc.gov, EDOCS) and friends.

All fcc.gov hosts sit behind Akamai (NOTES.md D1): requests must carry the full
browser header set, and are best sent through curl (Python urllib gets denied
even with matching headers). Every response is checked for the Akamai
"Access Denied" shell; denial raises instead of returning a fake-200 body.

Pacing (D25, after Akamai rate-limit denials on 2026-11-28): a process-global
token bucket spaces requests out (PACE_SECONDS); Akamai denials trigger long
escalating cooldowns (AKAMAI_COOLDOWNS) respected by every caller in the
process, because the limit appears to be per-client/per-host, not per-request.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
BASE_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

PACE_SECONDS = 0.5          # min spacing between requests (≈2 req/s per process)
AKAMAI_COOLDOWNS = [60, 120, 240, 600, 900]  # escalating sleeps on denial
RATE_CAP_SLEEP = 60          # per-attempt wait on HTTP 429 (api.data.gov hourly
                             # window; keyed quota measured 500/h, D59)
RETRY_LIMIT = 16            # attempts per request — must outlast observed
                            # degradation WINDOWS (92-264 burned the old 8
                            # inside one burst; D35 addendum)
# Transient API-degradation bodies (D35): the ECFS backend intermittently
# answers VALID queries with these instead of JSON — retry, don't die.
DEGRADE_LADDER = [30, 60, 120, 240, 300]     # "Parameters incorrectly formatted"
DEGRADE_SOFT = [30, 60, 120, 300, 600]       # "Failed to get filing" (also the
                                             # legit missing-id response: short)

_lock = threading.Lock()
_next_ok = 0.0

def _pace():
    global _next_ok
    with _lock:
        now = time.monotonic()
        wait = _next_ok - now
        if wait > 0:
            time.sleep(wait)
        _next_ok = time.monotonic() + PACE_SECONDS

class FetchError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, url: str | None = None):
        message = re.sub(r"api_key=[^&\s]+", "api_key=REDACTED", message)
        super().__init__(message)
        self.status = status
        self.url = re.sub(r"api_key=[^&\s]+", "api_key=REDACTED", url) if url else url

class AkamaiDenied(FetchError):
    pass

def _degrade_sleep(body: str, degrade_hits: int) -> bool:
    """If body is a degradation text, sleep the right ladder step and return
    True (caller retries). Returns False for normal bodies."""
    if "Parameters incorrectly formatted" in body:
        time.sleep(DEGRADE_LADDER[min(degrade_hits, len(DEGRADE_LADDER) - 1)])
        return True
    if "Failed to get filing" in body:
        time.sleep(DEGRADE_SOFT[min(degrade_hits, len(DEGRADE_SOFT) - 1)])
        return True
    return False

def _curl_config_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")


def _curl_config(url: str, headers: dict[str, str]) -> bytes:
    lines = [f'url = "{_curl_config_escape(url)}"']
    for k, v in headers.items():
        lines.append(f'header = "{_curl_config_escape(f"{k}: {v}")}"')
    return ("\n".join(lines) + "\n").encode("utf-8")


def fetch(url: str, *, headers: dict | None = None, timeout: int = 90,
          retries: int = RETRY_LIMIT, backoff: float = 2.0, raw: bool = False) -> bytes | str:
    """GET url via curl with pinned headers. Paces requests; on Akamai denial
    cools down AKAMAI_COOLDOWNS[i] seconds (process-wide) before retrying;
    on ECFS degradation bodies ("Parameters incorrectly formatted" /
    "Failed to get filing") retries on the D35 ladders. Retries on
    5xx/timeouts; raises on persistent denial and hard 4xx.
    Returns bytes (raw=True) or decoded str."""
    hdr = dict(BASE_HEADERS)
    if headers:
        hdr.update(headers)
    config = _curl_config(url, hdr)
    argv = ["curl", "-s", "-m", str(timeout), "--compressed", "-L", "-w", "\\n%{http_code}",
            "-o", "/dev/stdout", "-K", "-"]
    last_err: Exception | None = None
    denial = 0
    degrade = 0
    for attempt in range(retries):
        _pace()
        proc = subprocess.run(argv, input=config, capture_output=True, text=False)
        body, sep, tail = proc.stdout.rpartition(b"\n")
        tail = tail.strip()
        status = int(tail) if sep and tail.isdigit() else None
        out = body if sep else proc.stdout
        text = out.decode("utf-8", errors="replace")
        # transient ECFS degradation (D35): valid query, degraded answer
        if (status == 200 or status == 400) and not text.lstrip().startswith(("{", "[")):
            if _degrade_sleep(text, degrade):
                degrade += 1
                last_err = FetchError(
                    f"API degradation (attempt {attempt + 1}): {text[:80]!r}", url=url)
                continue
        if status == 403 and b"Access Denied" in out:
            cooldown = AKAMAI_COOLDOWNS[min(denial, len(AKAMAI_COOLDOWNS) - 1)]
            denial += 1
            time.sleep(cooldown)
            last_err = AkamaiDenied(f"Akamai denied (attempt {attempt + 1}): {url}",
                                    status=403, url=url)
            continue
        if status is not None and 200 <= status < 300:
            return out if raw else text
        if status == 403 and b"API_KEY_MISSING" in out:
            raise FetchError("API key missing/rejected", status=403, url=url)
        if status == 429:
            time.sleep(RATE_CAP_SLEEP)
            last_err = FetchError(f"HTTP 429 rate cap (attempt {attempt + 1})",
                                 status=429, url=url)
            continue
        if status is not None and 400 <= status < 500 and status != 429:
            raise FetchError(f"HTTP {status}", status=status, url=url)
        last_err = FetchError(f"HTTP {status} (attempt {attempt + 1})", status=status, url=url)
        time.sleep(backoff * (attempt + 1))
    raise last_err or FetchError("fetch failed", url=url)

def fetch_json(url: str, **kw) -> dict | list:
    out = fetch(url, **kw)
    if not out.lstrip().startswith(("{", "[")):
        # ECFS serves some errors as HTTP 200 text bodies (e.g.
        # "Failed to get filing", "Parameters incorrectly formatted.")
        raise FetchError(f"non-JSON API response from {url}: {out[:120]!r}", url=url)
    try:
        return json.loads(out)
    except json.JSONDecodeError as e:
        raise FetchError(f"bad JSON from {url}: {out[:120]!r}", url=url) from e

def _parse_response_headers(raw_stderr: bytes) -> dict[str, str]:
    """Parse HTTP response headers dumped by curl `-D /dev/stderr` (last hop wins)."""
    headers: dict[str, str] = {}
    for line in raw_stderr.decode("latin-1", errors="replace").splitlines():
        s = line.strip()
        if s.upper().startswith("HTTP/"):
            headers.clear()
            continue
        if ":" in s:
            k, _, v = s.partition(":")
            headers[k.strip().lower()] = v.strip()
    return headers


def _honor_ratelimit(headers: dict[str, str]) -> None:
    """Conservatively back off when api2.fcc.gov / docs.fcc.gov reports low remaining quota."""
    rem_s = headers.get("x-ratelimit-remaining")
    if rem_s is None:
        return
    try:
        rem = int(rem_s)
    except ValueError:
        return
    if rem <= 2:
        reset_s = headers.get("x-ratelimit-reset", "0")
        try:
            reset = float(reset_s)
        except ValueError:
            reset = 0.0
        if reset > 1_000_000_000:
            # Unix epoch timestamp
            wait = min(max(reset - time.time(), 1.5), 30.0)
        elif 0.0 < reset <= 30.0:
            wait = reset
        else:
            wait = 2.0
        time.sleep(max(1.5, wait))


def fetch_with_headers(
    url: str,
    *,
    headers: dict | None = None,
    timeout: int = 90,
    retries: int = RETRY_LIMIT,
    backoff: float = 2.0,
    raw: bool = False,
    check_ecfs_degrade: bool = False,
) -> tuple[bytes | str, dict[str, str]]:
    """Like `fetch()`, but captures final HTTP response headers via `-D /dev/stderr`,
    guards against truncated curl transfers (`proc.returncode != 0`), and honors
    `x-ratelimit-remaining` / `x-ratelimit-reset` on api2.fcc.gov & docs.fcc.gov."""
    hdr = dict(BASE_HEADERS)
    if headers:
        hdr.update(headers)
    config = _curl_config(url, hdr)
    argv = [
        "curl", "-s", "-D", "/dev/stderr", "-m", str(timeout), "--compressed",
        "-L", "-w", "\\n%{http_code}", "-o", "/dev/stdout", "-K", "-",
    ]
    last_err: Exception | None = None
    denial = 0
    degrade = 0
    for attempt in range(retries):
        _pace()
        proc = subprocess.run(argv, input=config, capture_output=True, text=False)
        resp_headers = _parse_response_headers(proc.stderr or b"")
        if proc.returncode != 0:
            last_err = FetchError(
                f"curl failed with exit code {proc.returncode} (attempt {attempt + 1})",
                status=None,
                url=url,
            )
            time.sleep(backoff * (attempt + 1))
            continue
        body, sep, tail = proc.stdout.rpartition(b"\n")
        tail = tail.strip()
        status = int(tail) if sep and tail.isdigit() else None
        out = body if sep else proc.stdout
        text = out.decode("utf-8", errors="replace")
        if (
            check_ecfs_degrade
            and (status == 200 or status == 400)
            and len(out) < 1024
            and not text.lstrip().startswith(("{", "["))
        ):
            if _degrade_sleep(text, degrade):
                degrade += 1
                last_err = FetchError(
                    f"API degradation (attempt {attempt + 1}): {text[:80]!r}", url=url)
                continue
        if status == 403 and b"Access Denied" in out:
            cooldown = AKAMAI_COOLDOWNS[min(denial, len(AKAMAI_COOLDOWNS) - 1)]
            denial += 1
            time.sleep(cooldown)
            last_err = AkamaiDenied(f"Akamai denied (attempt {attempt + 1}): {url}",
                                    status=403, url=url)
            continue
        if status is not None and 200 <= status < 300:
            _honor_ratelimit(resp_headers)
            return (out if raw else text), resp_headers
        if status == 403 and b"API_KEY_MISSING" in out:
            raise FetchError("API key missing/rejected", status=403, url=url)
        if status == 429:
            retry_after = resp_headers.get("retry-after")
            try:
                wait = min(max(float(retry_after), 5.0), 120.0) if retry_after else RATE_CAP_SLEEP
            except ValueError:
                wait = RATE_CAP_SLEEP
            time.sleep(wait)
            last_err = FetchError(f"HTTP 429 rate cap (attempt {attempt + 1})",
                                  status=429, url=url)
            continue
        if status is not None and 400 <= status < 500 and status != 429:
            raise FetchError(f"HTTP {status}", status=status, url=url)
        last_err = FetchError(f"HTTP {status} (attempt {attempt + 1})", status=status, url=url)
        time.sleep(backoff * (attempt + 1))
    raise last_err or FetchError("fetch failed", url=url)


def save(url: str, dest: Path, **kw) -> Path:
    """fetch and write raw bytes; dest parent created. Returns dest."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(fetch(url, raw=True, **kw))
    return dest