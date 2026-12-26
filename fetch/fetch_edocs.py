#!/usr/bin/env python3
"""Fetch FCC EDOCS Bureau RSS feeds, Daily Digests, ULS fileNumber searches & attachments (D91, Issue #16).

Maintains an append-only raw cache under `/mnt/data/_ECFS_/raw/edocs/` with SHA-256 manifests:
  raw/edocs/
  ├── rss/YYYY-MM-DD/
  │   ├── combined.xml
  │   ├── bureau_{WTB,SB,OET,AU,MB,EB,PSHSB}.xml
  │   └── manifest.json
  ├── daily-digest/
  │   ├── YYYY-MM-DD.html
  │   └── YYYY-MM-DD.parsed.jsonl
  ├── file-search/
  │   └── <10-digit-file-no>.html
  ├── doc-search/
  │   └── <DOC_NUMBER>.html
  ├── doc-pages/
  │   └── <guid>.html
  └── attachments/
      ├── <DOC_OR_DA_NUM>A1.{txt,pdf}
      └── manifest.json

Modes:
  --daily                         Poll Bureau RSS + /latest + trailing 3 business days Daily Digest + attachments
  --digest-date YYYY-MM-DD        Fetch a specific Daily Digest + substantive attachments (repeatable)
  --digest-range START END        Backfill business-day Daily Digests in [START, END]
  --file-number <10-digit>        Query EDOCS by ULS file number + cache attachments (repeatable)
  --file-numbers-file <path>      Batch ULS file numbers (one per line)
  --doc-number <DA/FCC/DOC-id>    Query EDOCS by DA/FCC/DOC number + cache attachments (repeatable)

Exit codes (D31 doctrine):
  0 = complete with zero errors/warnings
  2 = partial transient Akamai/rate-limit or optional-attachment warnings (non-fatal in daily ETL)
  1 = hard failure on core feed/digest/search fetches
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.edocs import (
    EDOCS_BUREAUS_DEFAULT,
    FILE_NUMBER_10_RE,
    extract_digest_date,
    is_substantive_edocs_record,
    is_valid_daily_digest_html,
    normalize_doc_number,
    parse_daily_digest_html,
    parse_edoc_full_page_html,
    parse_edocs_search_html,
    parse_rss_xml,
    sha256_bytes,
    sha256_file,
    should_fetch_pdf,
)
from lib.fetch import AkamaiDenied, FetchError, fetch_with_headers

RSS_BASE = "https://api2.fcc.gov/api/exp/v1.0.0/edocspublic/rss"
DAILY_DIGEST_BASE = "https://www.fcc.gov/edocs/daily-digest"
EDOCS_SEARCH_BASE = "https://www.fcc.gov/edocs/search-results"
EDOC_PAGE_BASE = "https://www.fcc.gov/edoc"
FCC_TZ = ZoneInfo("America/New_York")


def edocs_raw_root() -> Path:
    return config.RAW_ROOT / "edocs"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fcc_today() -> date:
    """Current business date in US Eastern Time (FCC Washington, DC)."""
    return datetime.now(FCC_TZ).date()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _atomic_write_json(path: Path, obj: Any) -> None:
    _atomic_write_bytes(
        path,
        (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"),
    )


def _load_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, AkamaiDenied):
        return True
    if isinstance(exc, FetchError):
        return exc.status in (None, 429, 500, 502, 503, 504)
    return False


def _validate_attachment_bytes(filename: str, data: bytes) -> bool:
    """Reject empty payloads and docs.fcc.gov HTML error shells masquerading as .txt/.pdf."""
    if not data:
        return False
    low = filename.lower()
    if low.endswith(".pdf"):
        return data[:5] == b"%PDF-"
    if low.endswith(".txt"):
        # No official FCC UTF-8 .txt attachment starts with <!doctype html / <html
        head = data.lstrip()[:64].lower()
        if head.startswith((b"<!doctype html", b"<html")):
            return False
        return True
    return True


def _write_parsed_jsonl(digest_dir: Path, digest_date: str, records: list[dict[str, Any]]) -> Path:
    out = digest_dir / f"{digest_date}.parsed.jsonl"
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records).encode("utf-8")
    _atomic_write_bytes(out, body)
    return out


def _trailing_business_days(anchor: date, count: int) -> list[date]:
    days: list[date] = []
    cur = anchor
    while len(days) < count:
        if cur.weekday() < 5:  # Mon..Fri
            days.append(cur)
        cur -= timedelta(days=1)
    return days


def _business_days_in_range(start: date, end: date) -> list[date]:
    if start > end:
        raise ValueError(f"start date {start} is after end date {end}")
    days: list[date] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _norm_title_key(text: str | None) -> str:
    return re.sub(r"\W+", "", (text or "").upper())[:60]


class EdocsFetcher:
    """Stateful, append-only EDOCS fetcher with SHA-256 manifest tracking."""

    def __init__(
        self,
        *,
        raw_root: Path | None = None,
        fetch_pdf: bool = False,
        all_attachments: bool = False,
        force: bool = False,
        cache_empty: bool = False,
        retries: int = 5,
    ) -> None:
        self.root = Path(raw_root) if raw_root is not None else edocs_raw_root()
        self.fetch_pdf = fetch_pdf
        self.all_attachments = all_attachments
        self.force = force
        self.cache_empty = cache_empty
        self.retries = retries
        self.transient_warnings: list[str] = []
        self.hard_errors: list[str] = []
        self.attachment_errors: list[str] = []
        self.stats: dict[str, int] = {
            "rss_feeds": 0,
            "digests_fetched": 0,
            "digests_cached": 0,
            "digests_unavailable": 0,
            "searches_fetched": 0,
            "doc_pages_fetched": 0,
            "doc_pages_cached": 0,
            "attachments_downloaded": 0,
            "attachments_cached": 0,
            "attachments_skipped": 0,
        }
        self._att_manifest_path = self.root / "attachments" / "manifest.json"
        self._att_manifest: dict[str, dict[str, Any]] = _load_json_dict(self._att_manifest_path)

    def _save_att_manifest(self) -> None:
        _atomic_write_json(self._att_manifest_path, self._att_manifest)

    def _get(
        self,
        url: str,
        *,
        accept: str = "*/*",
        raw: bool = True,
        optional_attachment: bool = False,
    ) -> bytes | None:
        try:
            body, _hdrs = fetch_with_headers(
                url,
                headers={"Accept": accept},
                retries=self.retries,
                raw=raw,
            )
            return body if isinstance(body, bytes) else body.encode("utf-8")
        except Exception as exc:
            msg = f"{url}: {exc}"
            if _is_transient_error(exc):
                self.transient_warnings.append(msg)
                print(f"WARN [transient] {msg}", flush=True)
            elif optional_attachment:
                self.attachment_errors.append(msg)
                print(f"WARN [attachment-http] {msg}", flush=True)
            else:
                self.hard_errors.append(msg)
                print(f"ERROR [http] {msg}", flush=True)
            return None

    def fetch_rss(
        self,
        bureaus: tuple[str, ...] = EDOCS_BUREAUS_DEFAULT,
        run_date: str | None = None,
    ) -> list[dict[str, Any]]:
        """Poll combined + Bureau RSS XML feeds and archive with SHA-256 manifest."""
        today = run_date or _fcc_today().isoformat()
        rss_dir = self.root / "rss" / today
        manifest_path = rss_dir / "manifest.json"
        manifest = _load_json_dict(manifest_path)
        files_meta: dict[str, Any] = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}

        targets: list[tuple[str, str, str | None]] = [
            ("combined.xml", RSS_BASE, None),
            *((f"bureau_{b}.xml", f"{RSS_BASE}/bureaus/{b}", b) for b in bureaus),
        ]

        items_by_guid: dict[str, dict[str, Any]] = {}
        for fname, url, b_hint in targets:
            data = self._get(url, accept="application/rss+xml,application/xml,text/xml,*/*")
            if data is None:
                continue
            try:
                parsed = parse_rss_xml(data, bureau_hint=b_hint)
            except Exception as exc:
                self.transient_warnings.append(f"RSS XML parse error for {url}: {exc}")
                print(f"WARN [rss-parse] {url}: {exc}", flush=True)
                continue
            dest = rss_dir / fname
            _atomic_write_bytes(dest, data)
            files_meta[fname] = {
                "url": url,
                "sha256": sha256_bytes(data),
                "bytes": len(data),
                "item_count": len(parsed),
                "fetched_at": _utc_now(),
            }
            self.stats["rss_feeds"] += 1
            for it in parsed:
                gid = it.get("edocs_id")
                if not gid:
                    continue
                existing = items_by_guid.get(gid)
                if existing is None:
                    items_by_guid[gid] = dict(it)
                else:
                    merged_b = sorted(set(existing.get("bureaus") or []) | set(it.get("bureaus") or []))
                    existing["bureaus"] = merged_b
                    if len(it.get("title") or "") > len(existing.get("title") or ""):
                        existing["title"] = it["title"]
                    if not existing.get("raw_title") and it.get("raw_title"):
                        existing["raw_title"] = it["raw_title"]

        if files_meta:
            _atomic_write_json(manifest_path, {"date": today, "updated_at": _utc_now(), "files": files_meta})
        print(f"RSS polled ({today}): {self.stats['rss_feeds']} feeds, {len(items_by_guid)} unique GUIDs", flush=True)
        return list(items_by_guid.values())

    def fetch_attachment(self, url: str | None) -> Path | None:
        """Download a docs.fcc.gov attachment into `attachments/` with SHA-256 verification."""
        if not url or "docs.fcc.gov/public/attachments/" not in url:
            return None
        filename = Path(urllib.parse.urlparse(url).path).name
        if not filename or "/" in filename or ".." in filename:
            return None
        dest = self.root / "attachments" / filename
        if dest.is_file() and dest.stat().st_size > 0 and not self.force:
            if filename not in self._att_manifest:
                self._att_manifest[filename] = {
                    "url": url,
                    "sha256": sha256_file(dest),
                    "bytes": dest.stat().st_size,
                    "fetched_at": _utc_now(),
                }
                self._save_att_manifest()
            self.stats["attachments_cached"] += 1
            return dest

        accept = "application/pdf,*/*" if filename.lower().endswith(".pdf") else "text/plain,*/*"
        data = self._get(url, accept=accept, optional_attachment=True)
        if data is None:
            return None
        if not _validate_attachment_bytes(filename, data):
            print(f"WARN [invalid-attachment] {url} returned invalid payload ({len(data)} bytes); skipped", flush=True)
            self.stats["attachments_skipped"] += 1
            return None

        _atomic_write_bytes(dest, data)
        self._att_manifest[filename] = {
            "url": url,
            "sha256": sha256_bytes(data),
            "bytes": len(data),
            "fetched_at": _utc_now(),
        }
        self._save_att_manifest()
        self.stats["attachments_downloaded"] += 1
        return dest

    def _download_record_attachments(self, records: list[dict[str, Any]], *, force_all: bool = False) -> None:
        for rec in records:
            if not (force_all or self.all_attachments or is_substantive_edocs_record(rec)):
                self.stats["attachments_skipped"] += 1
                continue
            txt_url = rec.get("txt_url")
            pdf_url = rec.get("pdf_url")
            if txt_url:
                self.fetch_attachment(txt_url)
            if pdf_url and (force_all or should_fetch_pdf(rec, force_pdf=self.fetch_pdf) or not txt_url):
                self.fetch_attachment(pdf_url)

    def fetch_daily_digest(self, target_date: date | None = None, *, refresh_latest: bool = False) -> list[dict[str, Any]]:
        """Fetch either `/latest` (target_date=None) or `/YYYY/MM/DD`, archive HTML + parsed JSONL."""
        digest_dir = self.root / "daily-digest"
        digest_dir.mkdir(parents=True, exist_ok=True)

        if target_date is not None:
            iso = target_date.isoformat()
            dest = digest_dir / f"{iso}.html"
            if dest.is_file() and dest.stat().st_size > 0 and not self.force:
                html = dest.read_text(encoding="utf-8", errors="replace")
                recs = parse_daily_digest_html(html, digest_date_hint=iso)
                _write_parsed_jsonl(digest_dir, iso, recs)
                self.stats["digests_cached"] += 1
                print(f"Daily Digest {iso}: cached ({len(recs)} items)", flush=True)
                self._download_record_attachments(recs)
                return recs
            url = f"{DAILY_DIGEST_BASE}/{target_date.year:04d}/{target_date.month:02d}/{target_date.day:02d}"
        else:
            url = f"{DAILY_DIGEST_BASE}/latest"

        data = self._get(url, accept="text/html,application/xhtml+xml,*/*")
        if data is None:
            return []
        html = data.decode("utf-8", errors="replace")
        if not is_valid_daily_digest_html(html):
            label = target_date.isoformat() if target_date else "latest"
            self.stats["digests_unavailable"] += 1
            print(f"INFO: no Daily Digest published for {label} (holiday/weekend)", flush=True)
            return []

        resolved_date = extract_digest_date(html) or (target_date.isoformat() if target_date else _fcc_today().isoformat())
        dest = digest_dir / f"{resolved_date}.html"
        if not dest.is_file() or refresh_latest or self.force:
            _atomic_write_bytes(dest, data)
            self.stats["digests_fetched"] += 1
        else:
            self.stats["digests_cached"] += 1

        recs = parse_daily_digest_html(html, digest_date_hint=resolved_date)
        _write_parsed_jsonl(digest_dir, resolved_date, recs)
        print(f"Daily Digest {resolved_date}: {len(recs)} items (addenda={sum(1 for r in recs if r['is_addenda'])})", flush=True)
        self._download_record_attachments(recs)
        return recs

    def fetch_doc_page(self, guid: str) -> dict[str, Any] | None:
        """Resolve `/edoc/<guid>` into `doc-pages/<guid>.html` (only caching valid edoc--full pages)."""
        rec, _ = self._fetch_doc_page_with_source(guid)
        return rec

    def _fetch_doc_page_with_source(self, guid: str) -> tuple[dict[str, Any] | None, bool]:
        """Return `(parsed_record, fetched_over_network)`."""
        gid = str(guid).strip()
        if not gid.isdigit():
            return None, False
        dest = self.root / "doc-pages" / f"{gid}.html"
        if dest.is_file() and dest.stat().st_size > 0 and not self.force:
            html = dest.read_text(encoding="utf-8", errors="replace")
            rec = parse_edoc_full_page_html(html, guid=gid)
            self.stats["doc_pages_cached"] += 1
            if rec:
                self._download_record_attachments([rec])
            return rec, False

        url = f"{EDOC_PAGE_BASE}/{gid}"
        data = self._get(url, accept="text/html,application/xhtml+xml,*/*")
        if data is None:
            return None, True
        html = data.decode("utf-8", errors="replace")
        if "<title>Page Not Found" in html:
            return None, True
        # Parse BEFORE caching so soft-200 Drupal maintenance/redirect shells never poison cache
        rec = parse_edoc_full_page_html(html, guid=gid)
        if rec is None:
            print(f"WARN [invalid-doc-page] {url} lacked <article class='...edoc--full'>; not cached", flush=True)
            return None, True
        _atomic_write_bytes(dest, data)
        self.stats["doc_pages_fetched"] += 1
        self._download_record_attachments([rec])
        return rec, True

    def fetch_file_number(self, file_number: str) -> list[dict[str, Any]]:
        """Deterministic lookup by 10-digit ULS file number + cache `.txt` and `.pdf`."""
        fn = file_number.strip()
        if not FILE_NUMBER_10_RE.fullmatch(fn):
            raise ValueError(f"Expected 10-digit ULS file number, got {file_number!r}")
        dest = self.root / "file-search" / f"{fn}.html"
        if dest.is_file() and dest.stat().st_size > 0 and not self.force:
            html = dest.read_text(encoding="utf-8", errors="replace")
            recs = parse_edocs_search_html(html, query_file_number=fn)
        else:
            url = f"{EDOCS_SEARCH_BASE}?t=quick&fileNumber={urllib.parse.quote(fn, safe='')}"
            data = self._get(url, accept="text/html,application/xhtml+xml,*/*")
            if data is None:
                return []
            html = data.decode("utf-8", errors="replace")
            recs = parse_edocs_search_html(html, query_file_number=fn)
            if recs or self.cache_empty:
                _atomic_write_bytes(dest, data)
                self.stats["searches_fetched"] += 1
            else:
                print(f"INFO: file-number search {fn} returned 0 results; not cached", flush=True)
        print(f"File-number search {fn}: {len(recs)} matches ({[r['doc_number'] for r in recs]})", flush=True)
        self._download_record_attachments(recs, force_all=True)
        return recs

    def fetch_doc_number(self, doc_number: str) -> list[dict[str, Any]]:
        """Deterministic lookup by DA-YY-NNN / FCC-YY-NN / DOC-NNNNNN + cache attachments."""
        norm = normalize_doc_number(doc_number)
        if not norm:
            raise ValueError(f"Invalid FCC/DA/DOC number: {doc_number!r}")
        if norm.startswith("DOC-"):
            guid = norm.split("-", 1)[1]
            rec = self.fetch_doc_page(guid)
            if rec:
                self._download_record_attachments([rec], force_all=True)
                return [rec]
            return []

        prefix, num_part = norm.split("-", 1)
        dest = self.root / "doc-search" / f"{norm}.html"
        if dest.is_file() and dest.stat().st_size > 0 and not self.force:
            html = dest.read_text(encoding="utf-8", errors="replace")
            recs = [r for r in parse_edocs_search_html(html) if r["doc_number"] == norm]
        else:
            qs = urllib.parse.urlencode({"t": "quick", "fccda": prefix.lower(), "fccdaNo": num_part})
            url = f"{EDOCS_SEARCH_BASE}?{qs}"
            data = self._get(url, accept="text/html,application/xhtml+xml,*/*")
            if data is None:
                return []
            html = data.decode("utf-8", errors="replace")
            recs = [r for r in parse_edocs_search_html(html) if r["doc_number"] == norm]
            if recs or self.cache_empty:
                _atomic_write_bytes(dest, data)
                self.stats["searches_fetched"] += 1
            else:
                print(f"INFO: doc-number search {norm} returned 0 exact matches; not cached", flush=True)
        print(f"Doc-number search {norm}: {len(recs)} exact matches", flush=True)
        self._download_record_attachments(recs, force_all=True)
        return recs

    def run_daily(
        self,
        *,
        bureaus: tuple[str, ...] = EDOCS_BUREAUS_DEFAULT,
        lookback_business_days: int = 3,
        refresh_latest: bool = False,
        max_rss_resolve: int = 15,
    ) -> None:
        """Daily pipeline: Bureau RSS + /latest + trailing business-day Daily Digests + gap resolution."""
        rss_items = self.fetch_rss(bureaus=bureaus)
        priority_set = set(bureaus)

        seen_edocs_ids: set[str] = set()
        seen_titles: set[str] = set()

        def _track(recs: list[dict[str, Any]]) -> None:
            for r in recs:
                if r.get("edocs_id"):
                    seen_edocs_ids.add(str(r["edocs_id"]))
                tk = _norm_title_key(r.get("title"))
                if tk:
                    seen_titles.add(tk)

        latest_recs = self.fetch_daily_digest(None, refresh_latest=refresh_latest)
        _track(latest_recs)

        today_et = _fcc_today()
        for day in _trailing_business_days(today_et, max(1, lookback_business_days)):
            recs = self.fetch_daily_digest(day)
            _track(recs)

        # Resolve only same-day priority-bureau RSS items not yet present in Daily Digest;
        # already-cached doc-pages do not consume network resolution slots.
        network_resolved = 0
        for item in rss_items:
            if network_resolved >= max_rss_resolve:
                break
            gid = item.get("edocs_id")
            if not gid or gid in seen_edocs_ids:
                continue
            item_bureaus = set(item.get("bureaus") or [])
            if not (item_bureaus & priority_set):
                continue
            candidate_keys = {
                _norm_title_key(item.get("raw_title")),
                _norm_title_key(item.get("title")),
            } - {""}
            if candidate_keys & seen_titles:
                continue
            t_up = (item.get("title") or "").upper()
            if any(skip in t_up for skip in ("SITE-BY-SITE", "TERMINATION PENDING", "ACCEPTED FOR FILING", "EX PARTE PRESENTATIONS")):
                continue
            _rec, fetched_net = self._fetch_doc_page_with_source(gid)
            if fetched_net:
                network_resolved += 1


def _parse_iso_date(val: str) -> date:
    try:
        return date.fromisoformat(val)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid YYYY-MM-DD date: {val!r}") from exc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--daily", action="store_true", help="Run daily Bureau RSS + trailing Daily Digest sync")
    ap.add_argument("--digest-date", action="append", default=[], type=_parse_iso_date,
                    help="Fetch Daily Digest for YYYY-MM-DD (repeatable)")
    ap.add_argument("--digest-range", nargs=2, metavar=("START", "END"), type=_parse_iso_date,
                    help="Backfill business-day Daily Digests from START to END (inclusive)")
    ap.add_argument("--file-number", action="append", default=[],
                    help="Lookup 10-digit ULS file number via EDOCS search (repeatable)")
    ap.add_argument("--file-numbers-file", type=Path,
                    help="File containing 10-digit ULS file numbers (one per line)")
    ap.add_argument("--doc-number", action="append", default=[],
                    help="Lookup DA-YY-NNN / FCC-YY-NN / DOC-NNNNNN via EDOCS (repeatable)")
    ap.add_argument("--bureaus", default=",".join(EDOCS_BUREAUS_DEFAULT),
                    help=f"Comma-separated RSS bureau codes (default: {','.join(EDOCS_BUREAUS_DEFAULT)})")
    ap.add_argument("--lookback-days", type=int, default=3,
                    help="Trailing business days for --daily Addenda lookback (default: 3)")
    ap.add_argument("--refresh-latest", action="store_true",
                    help="Overwrite today's cached /latest Daily Digest HTML if re-published")
    ap.add_argument("--fetch-pdf", action="store_true",
                    help="Also download archival .pdf for all substantive items (not only Orders/MO&Os/R&Os)")
    ap.add_argument("--all-attachments", action="store_true",
                    help="Download .txt attachments for every Daily Digest item (including routine PNs)")
    ap.add_argument("--cache-empty", action="store_true",
                    help="Cache 0-result file-search / doc-search HTML pages (off by default)")
    ap.add_argument("--force", action="store_true", help="Re-fetch even when already cached on disk")
    ap.add_argument("--max-rss-resolve", type=int, default=15,
                    help="Max pre-digest RSS GUID network resolutions during --daily (default: 15)")
    args = ap.parse_args(argv)

    file_numbers = list(args.file_number)
    if args.file_numbers_file:
        for line in args.file_numbers_file.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                file_numbers.append(s)

    if not (args.daily or args.digest_date or args.digest_range or file_numbers or args.doc_number):
        ap.error("Specify at least one mode: --daily, --digest-date, --digest-range, --file-number, or --doc-number")

    bureaus = tuple(b.strip().upper() for b in args.bureaus.split(",") if b.strip())
    fetcher = EdocsFetcher(
        fetch_pdf=args.fetch_pdf,
        all_attachments=args.all_attachments,
        force=args.force,
        cache_empty=args.cache_empty,
    )

    try:
        if args.daily:
            fetcher.run_daily(
                bureaus=bureaus,
                lookback_business_days=args.lookback_days,
                refresh_latest=args.refresh_latest,
                max_rss_resolve=args.max_rss_resolve,
            )
        for dt in args.digest_date:
            fetcher.fetch_daily_digest(dt)
        if args.digest_range:
            for dt in _business_days_in_range(args.digest_range[0], args.digest_range[1]):
                fetcher.fetch_daily_digest(dt)
        for fn in file_numbers:
            fetcher.fetch_file_number(fn)
        for dn in args.doc_number:
            fetcher.fetch_doc_number(dn)
    except Exception as exc:
        print(f"FATAL fetch_edocs: {exc}", file=sys.stderr, flush=True)
        return 1

    summary = {
        **fetcher.stats,
        "transient_warnings": len(fetcher.transient_warnings),
        "attachment_errors": len(fetcher.attachment_errors),
        "hard_errors": len(fetcher.hard_errors),
    }
    print(f"fetch_edocs summary: {json.dumps(summary)}", flush=True)
    if fetcher.hard_errors:
        print(f"fetch_edocs failed with {len(fetcher.hard_errors)} hard error(s)", file=sys.stderr, flush=True)
        return 1
    if fetcher.transient_warnings or fetcher.attachment_errors:
        print(
            f"fetch_edocs completed with {len(fetcher.transient_warnings)} transient warning(s) "
            f"and {len(fetcher.attachment_errors)} attachment warning(s)",
            flush=True,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
