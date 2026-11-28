"""Pinned fetch client for fcc.gov hosts (ECFS, docs.fcc.gov, EDOCS) and friends.

All fcc.gov hosts sit behind Akamai (NOTES.md D1): requests must carry the full
browser header set, and are best sent through curl (Python urllib gets denied
even with matching headers). Every response is checked for the Akamai
"Access Denied" shell; denial raises instead of returning a fake-200 body.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
BASE_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

class FetchError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, url: str | None = None):
        super().__init__(message)
        self.status = status
        self.url = url

class AkamaiDenied(FetchError):
    pass

def fetch(url: str, *, headers: dict | None = None, timeout: int = 90,
          retries: int = 4, backoff: float = 2.0, raw: bool = False) -> bytes | str:
    """GET url via curl with pinned headers. Retries on 5xx/timeouts; raises on
    Akamai denial and persistent 4xx. Returns bytes (raw=True) or decoded str."""
    hdr = dict(BASE_HEADERS)
    if headers:
        hdr.update(headers)
    argv = ["curl", "-s", "-m", str(timeout), "--compressed", "-w", "\\n%{http_code}",
            "-L", url, "-o", "/dev/stdout"]
    for k, v in hdr.items():
        argv.insert(-2, "-H")
        argv.insert(-2, f"{k}: {v}")
    last_err: Exception | None = None
    for attempt in range(retries):
        proc = subprocess.run(argv, capture_output=True, text=False)
        body, sep, tail = proc.stdout.rpartition(b"\n")
        tail = tail.strip()
        status = int(tail) if sep and tail.isdigit() else None
        out = body if sep else proc.stdout
        if status == 403 and b"Access Denied" in out:
            raise AkamaiDenied(f"Akamai denied: {url}", status=403, url=url)
        if status is not None and 200 <= status < 300:
            return out if raw else out.decode("utf-8", errors="replace")
        if status == 403 and b"API_KEY_MISSING" in out:
            raise FetchError("API key missing/rejected", status=403, url=url)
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

def save(url: str, dest: Path, **kw) -> Path:
    """fetch and write raw bytes; dest parent created. Returns dest."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(fetch(url, raw=True, **kw))
    return dest
