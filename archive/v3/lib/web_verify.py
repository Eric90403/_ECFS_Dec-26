"""Safe, opt-in web verification tool for entity-resolution candidates.

The resolution agent may propose a canonical name/type and an official source URL.
This module verifies that URL against an allowlist, fetches it, and checks that
the canonical name appears. It never auto-asserts a web-only identity; it returns
`verified_web` or `needs_review` with evidence.

A search adapter is intentionally pluggable: set ECFS_SEARCH_URL to a trusted
search endpoint that returns JSON results; otherwise no general web search is
performed.
"""
from __future__ import annotations

import html
import json
import os
import re
import urllib.parse
import urllib.request
from urllib.error import URLError

ALLOWED_DOMAINS = {
    "fcc.gov", "ntia.gov", "dot.gov", "faa.gov", "itu.int", "icao.int",
    "wi-fi.org", "plumconsulting.co.uk", "nextnav.com", "gpsinnovation.org",
    "ieee.org", "3gpp.org", "gsma.com", "loRa-alliance.org", "lora-alliance.org",
    "z-wavealliance.org", "wi-sun.org", "rainrfid.org", "cbp.gov",
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def _domain(url: str) -> str:
    try:
        host = urllib.parse.urlparse(url).netloc.lower()
        return host.split(":")[0]
    except Exception:
        return ""


def _allowed(url: str) -> bool:
    host = _domain(url)
    return any(host == d or host.endswith("." + d) for d in ALLOWED_DOMAINS)


def verify(name: str, entity_type: str = "", url: str | None = None,
           timeout: int = 10) -> dict:
    """Return {status, url, evidence, reason}."""
    if not url:
        return {"status": "needs_review", "url": None,
                "reason": "no source URL supplied"}
    if not _allowed(url):
        return {"status": "needs_review", "url": url,
                "reason": f"domain not allowlisted: {_domain(url)}"}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ECFS-doc-graph/0.1"})
        raw = urllib.request.urlopen(req, timeout=timeout).read(400_000)
        text = html.unescape(re.sub(r"<[^>]+>", " ", raw.decode("utf-8", "replace")))
        text = re.sub(r"\s+", " ", text)
    except (URLError, Exception) as exc:  # noqa: BLE001
        return {"status": "needs_review", "url": url,
                "reason": f"fetch failed: {type(exc).__name__}"}
    tokens = [t for t in re.findall(r"[a-z0-9]+", _norm(name)) if len(t) > 2]
    if not tokens:
        return {"status": "needs_review", "url": url, "reason": "empty name"}
    low = _norm(text)
    hits = [t for t in tokens if t in low]
    ratio = len(hits) / len(tokens)
    idx = low.find(tokens[0])
    snippet = text[max(0, idx - 80):idx + 180] if idx >= 0 else text[:260]
    if ratio >= 0.8:
        return {"status": "verified_web", "url": url,
                "evidence": snippet, "reason": f"{len(hits)}/{len(tokens)} name tokens found"}
    return {"status": "needs_review", "url": url,
            "evidence": snippet, "reason": f"only {len(hits)}/{len(tokens)} name tokens found"}


def search(query: str, limit: int = 5) -> list[dict]:
    """Optional trusted search adapter. Returns [] unless ECFS_SEARCH_URL is set."""
    base = os.environ.get("ECFS_SEARCH_URL", "").strip()
    if not base:
        return []
    url = base + ("&" if "?" in base else "?") + urllib.parse.urlencode(
        {"q": query, "format": "json", "limit": limit})
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ECFS-doc-graph/0.1"})
        data = json.loads(urllib.request.urlopen(req, timeout=15).read())
        results = data.get("results") if isinstance(data, dict) else data
        return [{"title": r.get("title"), "url": r.get("url")}
                for r in (results or []) if isinstance(r, dict)][:limit]
    except Exception:  # noqa: BLE001
        return []


if __name__ == "__main__":
    import sys
    name = sys.argv[1] if len(sys.argv) > 1 else "Federal Communications Commission"
    url = sys.argv[2] if len(sys.argv) > 2 else "https://www.fcc.gov/about"
    print(json.dumps(verify(name, "Organization", url), indent=2))