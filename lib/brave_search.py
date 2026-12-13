"""Brave Search API + zero-cost Wikipedia MediaWiki adapter (D78).

Stdlib-only client for entity-identity discovery and web/news research.
Key resolution (lazy, never at import time): $BRAVE_API_KEY, else `pass show brave_api`
(first line). Never echoes or logs credentials.

Also includes `fetch_wikipedia_text()` for zero-credit Wikipedia article text via
the official MediaWiki API (handles redirects; returns clean plain text suitable
for corporate/law-firm lineage extraction).
"""
from __future__ import annotations

import argparse
import gzip
import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BRAVE_WEB_URL = "https://api.search.brave.com/res/v1/web/search"
BRAVE_NEWS_URL = "https://api.search.brave.com/res/v1/news/search"
WIKI_API_URL = "https://en.wikipedia.org/w/api.php"
WIKI_UA = "ECFS-Knowledge-Graph/1.0 (https://github.com/Eric90403; regulatory-research)"

_KEY_LOCK = threading.Lock()
_CACHED_KEY: str | None = None
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_RETRY_CODES = {429, 500, 502, 503, 504}


def _clean_text(s: str | None) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", html.unescape(_HTML_TAG_RE.sub("", s))).strip()


def get_api_key() -> str:
    """Resolve Brave API key lazily from $BRAVE_API_KEY or `pass show brave_api`."""
    global _CACHED_KEY
    with _KEY_LOCK:
        if _CACHED_KEY:
            return _CACHED_KEY
        k = os.environ.get("BRAVE_API_KEY", "").strip()
        if not k:
            try:
                res = subprocess.run(
                    ["pass", "show", "brave_api"],
                    capture_output=True, text=True, timeout=30, check=True,
                )
                lines = res.stdout.splitlines()
                k = lines[0].strip() if lines else ""
            except Exception as exc:
                raise RuntimeError(
                    f"Brave API key unavailable (set BRAVE_API_KEY or check `pass show brave_api`): {exc}"
                ) from exc
        if not k:
            raise RuntimeError("Brave API key is empty (set BRAVE_API_KEY or check `pass show brave_api`)")
        _CACHED_KEY = k
        return k


def _read_json_response(resp) -> dict:
    raw = resp.read()
    enc = (resp.headers.get("Content-Encoding") or "").lower()
    if "gzip" in enc:
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8", errors="replace"))


def _brave_get(endpoint: str, params: dict, *, timeout: int = 30, retries: int = 4,
               api_key: str | None = None) -> dict:
    key = api_key or get_api_key()
    qs = urllib.parse.urlencode({k: v for k, v in params.items() if v not in ("", None)})
    req = urllib.request.Request(
        f"{endpoint}?{qs}",
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": key,
        },
    )
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return _read_json_response(resp)
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in _RETRY_CODES and attempt < retries - 1:
                time.sleep(min(20.0, 2.0 * (attempt + 1)))
                continue
            body = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"Brave API HTTP {exc.code}: {body}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(min(15.0, 2.0 * (attempt + 1)))
                continue
            raise RuntimeError(f"Brave API network error: {exc}") from exc
    raise RuntimeError(f"Brave API request failed: {last_err}")


def web_search(query: str, count: int = 5, *, freshness: str = "",
               timeout: int = 30, retries: int = 4,
               api_key: str | None = None) -> list[dict]:
    """Run Brave Web Search and return normalized [{url, title, description}]."""
    params = {"q": query, "count": max(1, min(int(count), 20))}
    if freshness:
        params["freshness"] = freshness
    data = _brave_get(BRAVE_WEB_URL, params, timeout=timeout, retries=retries, api_key=api_key)
    raw_results = (data.get("web") or {}).get("results") or []
    out: list[dict] = []
    for item in raw_results:
        u = item.get("url")
        if not u:
            continue
        out.append({
            "url": u,
            "title": _clean_text(item.get("title")),
            "description": _clean_text(item.get("description")),
        })
    return out


def news_search(query: str, count: int = 5, *, freshness: str = "",
                timeout: int = 30, retries: int = 4,
                api_key: str | None = None) -> list[dict]:
    """Run Brave News Search and return normalized [{url, title, description, age, page_age}]."""
    params = {"q": query, "count": max(1, min(int(count), 20))}
    if freshness:
        params["freshness"] = freshness
    data = _brave_get(BRAVE_NEWS_URL, params, timeout=timeout, retries=retries, api_key=api_key)
    raw_results = data.get("results") or []
    out: list[dict] = []
    for item in raw_results:
        u = item.get("url")
        if not u:
            continue
        out.append({
            "url": u,
            "title": _clean_text(item.get("title")),
            "description": _clean_text(item.get("description")),
            "age": item.get("age", ""),
            "page_age": item.get("page_age", ""),
        })
    return out


def wikipedia_title_from_url(url: str) -> str | None:
    """Extract the MediaWiki page title from an en.wikipedia.org/wiki/<Title> URL."""
    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower().split(":")[0]
    if host not in ("en.wikipedia.org", "en.m.wikipedia.org"):
        return None
    if not parsed.path.startswith("/wiki/"):
        return None
    raw_title = parsed.path[len("/wiki/"):].split("#")[0]
    title = urllib.parse.unquote(raw_title).strip()
    if not title or ":" in title.split("/")[0]:
        # Skip special/category/file/help namespaces (keep normal articles)
        if any(title.lower().startswith(ns) for ns in (
            "special:", "category:", "file:", "wikipedia:", "help:", "portal:", "talk:", "template:",
        )):
            return None
    return title


def fetch_wikipedia_text(url: str, *, timeout: int = 20) -> str | None:
    """Fetch plain-text article content from en.wikipedia.org via MediaWiki API (0 credits)."""
    title = wikipedia_title_from_url(url)
    if not title:
        return None
    qs = urllib.parse.urlencode({
        "action": "query",
        "prop": "extracts",
        "explaintext": "1",
        "redirects": "1",
        "format": "json",
        "titles": title,
    })
    req = urllib.request.Request(
        f"{WIKI_API_URL}?{qs}",
        headers={"Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": WIKI_UA},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = _read_json_response(resp)
    except Exception:
        return None
    pages = (data.get("query") or {}).get("pages") or {}
    for pid, page in pages.items():
        if str(pid) == "-1" or page.get("missing") is not None:
            continue
        extract = (page.get("extract") or "").strip()
        if extract:
            header = f"# {page.get('title', title)}\n\nSource: {url}\n\n"
            return header + extract + "\n"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Brave Search & Wikipedia MediaWiki CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("web", "news"):
        sp = sub.add_parser(name)
        sp.add_argument("query")
        sp.add_argument("--limit", type=int, default=5)
        sp.add_argument("--freshness", default="", help="pd|pw|pm|py")
        sp.add_argument("--json-out", default="")
    wp = sub.add_parser("wiki")
    wp.add_argument("url")
    wp.add_argument("--out", default="")
    a = ap.parse_args()

    if a.cmd == "web":
        res = web_search(a.query, count=a.limit, freshness=a.freshness)
    elif a.cmd == "news":
        res = news_search(a.query, count=a.limit, freshness=a.freshness)
    else:
        txt = fetch_wikipedia_text(a.url)
        if not txt:
            sys.exit(f"Wikipedia extract not found for {a.url}")
        if a.out:
            with open(a.out, "w") as fh:
                fh.write(txt)
            print(f"wrote {a.out} ({len(txt)} chars)")
        else:
            print(txt[:6000])
        return 0

    for item in res:
        print(f"- {item['title']}\n  {item['url']}\n  {item['description'][:180]}")
    if a.json_out:
        with open(a.json_out, "w") as fh:
            json.dump({"query": a.query, "results": res}, fh, indent=2, ensure_ascii=False)
        print(f"wrote {a.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
