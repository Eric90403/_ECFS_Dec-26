#!/usr/bin/env python3
"""Offline-replayable Neo4j loader for FCC EDOCS / Bureau RSS / Daily Digest cache (D91, Issue #16).

Reads ONLY from `/mnt/data/_ECFS_/raw/edocs/` (zero network calls; strictly offline-replayable).
Non-destructively enriches existing docketed `:Document` nodes (`doc_source='ecfs'`) by
normalized `doc_number` so zero duplicate `:Document` nodes are ever created, and creates
canonical `doc_source='edocs'` `:Document` nodes for docket-less bureau releases.

Edges created:
  - (:Document)-[:ISSUED_BY {source:'edocs'}]->(:Bureau)
  - (:Document)-[:IN_PROCEEDING {source:'edocs'}]->(:Proceeding)  # explicit (Dkt No ...) / Docket/RM ONLY
  - (:Document)-[:TOUCHES_BAND {method, confidence, evidence_span, review_status}]->(:SpectrumBand)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.edocs import (
    EDOCS_DOC_NUMBER_RE,
    ISO_DATE_RE,
    SECTION_BREAK_RE,
    SUBSTANTIVE_FCC_TYPES,
    bureau_neo4j_spec,
    document_key_for,
    edocs_id_from_doc_number,
    extract_file_numbers_from_txt,
    map_edocs_doc_type,
    normalize_doc_number,
    parse_daily_digest_html,
    parse_edoc_full_page_html,
    parse_edocs_search_html,
    parse_rss_xml,
    sha256_file,
)
from lib.graph import driver, run
from lib.spectrum_match import SpectrumMatcher

DOCKET_STRICT_RE = re.compile(r"^\d{2}-\d{1,4}$")


def _clean_doc_type(raw: str | None) -> str:
    s = (raw or "").strip()
    if not s:
        return "Order"
    low = s.lower()
    if low in ("memorandum opinion and order", "mo&o"):
        return "MO&O"
    if low == "order":
        return "Order"
    if low in ("public notice", "pub notice", "pn"):
        return "Public Notice"
    if low == "notice of inquiry":
        return "Notice of Inquiry"
    if low == "report and order":
        return "R&O"
    return s


def _source_rank(kind: str | None) -> int:
    return {
        "edocs_search": 3,
        "doc_page": 2,
        "daily_digest": 1,
    }.get(kind or "", 0)


def _merge_record(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """Deterministically merge two parsed records for the same normalized doc_number."""
    out = dict(base)

    # Prefer richer mixed-case title from search/doc_page over ALL-CAPS Daily Digest title
    b_title = (base.get("title") or "").strip()
    i_title = (incoming.get("title") or "").strip()
    if i_title:
        if not b_title:
            out["title"] = i_title
        elif _source_rank(incoming.get("source_kind")) > _source_rank(base.get("source_kind")):
            out["title"] = i_title
        elif _source_rank(incoming.get("source_kind")) == _source_rank(base.get("source_kind")) and len(i_title) > len(b_title):
            out["title"] = i_title

    b_syn = (base.get("synopsis") or "").strip()
    i_syn = (incoming.get("synopsis") or "").strip()
    if i_syn and (not b_syn or len(i_syn) > len(b_syn)):
        out["synopsis"] = i_syn

    # Specific doc_type wins over generic "Order"/"OTHER"
    b_dt = _clean_doc_type(base.get("doc_type_raw"))
    i_dt = _clean_doc_type(incoming.get("doc_type_raw"))
    generic = {"Order", "OTHER", ""}
    if i_dt not in generic and (b_dt in generic or _source_rank(incoming.get("source_kind")) >= _source_rank(base.get("source_kind"))):
        out["doc_type_raw"] = i_dt
    else:
        out["doc_type_raw"] = b_dt

    # Dates: higher-ranked authoritative sources (edocs_search / doc_page <time>)
    # override Daily Digest fallback dates; otherwise fill blanks.
    incoming_higher = _source_rank(incoming.get("source_kind")) > _source_rank(base.get("source_kind"))
    for k in ("adopted_date", "released_date"):
        if incoming.get(k) and (not out.get(k) or incoming_higher):
            out[k] = incoming[k]
    if not out.get("digest_date") and incoming.get("digest_date"):
        out["digest_date"] = incoming["digest_date"]

    # Unions
    bureaus = set(base.get("bureaus") or []) | set(incoming.get("bureaus") or [])
    if len(bureaus) > 1 and "FCC" in bureaus:
        bureaus.discard("FCC")
    out["bureaus"] = sorted(bureaus) or ["FCC"]

    out["dockets"] = sorted(
        {d for d in (list(base.get("dockets") or []) + list(incoming.get("dockets") or [])) if DOCKET_STRICT_RE.fullmatch(d)}
    )
    out["file_numbers"] = sorted(set(base.get("file_numbers") or []) | set(incoming.get("file_numbers") or []))

    # Scalar enrichment fields
    for k in ("edocs_id", "report_number", "citation", "pdf_url", "txt_url", "docx_url"):
        if not out.get(k) and incoming.get(k):
            out[k] = incoming[k]

    # Prefer canonical fcc.gov/document/ or /edoc/ URL over raw docs.fcc.gov attachment URL
    i_url = incoming.get("url")
    b_url = base.get("url")
    if i_url and (not b_url or ("www.fcc.gov/" in i_url and "www.fcc.gov/" not in b_url)):
        out["url"] = i_url

    if _source_rank(incoming.get("source_kind")) > _source_rank(base.get("source_kind")):
        out["source_kind"] = incoming.get("source_kind")
    if not out.get("section") and incoming.get("section"):
        out["section"] = incoming["section"]

    fcc_dt, fcc_dt_id, fcc_dt_rule = map_edocs_doc_type(
        out.get("doc_type_raw"),
        title=out.get("title") or "",
        section=out.get("section") or "",
    )
    out["fcc_doc_type"] = fcc_dt
    out["fcc_doc_type_id"] = fcc_dt_id
    out["fcc_doc_type_rule"] = fcc_dt_rule
    return out


def _resolve_attachment_file(
    att_dir: Path,
    url: str | None,
    doc_number: str,
    ext: str,
) -> Path | None:
    candidates: list[Path] = []
    if url and "/" in url:
        fname = url.rsplit("/", 1)[-1]
        if fname and ".." not in fname:
            candidates.append(att_dir / fname)
    candidates.append(att_dir / f"{doc_number}A1.{ext}")
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 0:
            return cand.resolve()
    return None


def _extract_header_for_band_match(text: str) -> str:
    """Return caption + paragraph 1 only (never WTB application tables or discussion footnotes)."""
    if not text or re.search(r"Purpose\s*File Number", text, re.I):
        return ""
    out: list[str] = []
    for line in text.splitlines()[:35]:
        if SECTION_BREAK_RE.match(line):
            break
        out.append(line)
    return "\n".join(out)


def collect_edocs_records(
    raw_root: Path | None = None,
    *,
    match_bands: bool = True,
) -> list[dict[str, Any]]:
    """Read raw EDOCS cache files offline and return merged, attachment-verified records."""
    root = Path(raw_root) if raw_root is not None else (config.RAW_ROOT / "edocs")
    if not root.is_dir():
        return []

    by_doc_num: dict[str, dict[str, Any]] = {}

    def _ingest(rec: dict[str, Any]) -> None:
        dn = normalize_doc_number(rec.get("doc_number"))
        if not dn:
            return
        rec = dict(rec)
        rec["doc_number"] = dn
        rec["doc_type_raw"] = _clean_doc_type(rec.get("doc_type_raw"))
        rec["edocs_id"] = rec.get("edocs_id") or edocs_id_from_doc_number(dn)
        rec["document_key"] = document_key_for(dn, rec.get("edocs_id"))
        rec["dockets"] = sorted(
            {d for d in (rec.get("dockets") or []) if DOCKET_STRICT_RE.fullmatch(str(d))}
        )
        if dn in by_doc_num:
            by_doc_num[dn] = _merge_record(by_doc_num[dn], rec)
        else:
            fcc_dt, fcc_dt_id, fcc_dt_rule = map_edocs_doc_type(
                rec["doc_type_raw"],
                title=rec.get("title") or "",
                section=rec.get("section") or "",
            )
            rec["fcc_doc_type"] = fcc_dt
            rec["fcc_doc_type_id"] = fcc_dt_id
            rec["fcc_doc_type_rule"] = fcc_dt_rule
            by_doc_num[dn] = rec

    # 1. Daily Digest HTMLs (primary rich spine)
    dd_dir = root / "daily-digest"
    if dd_dir.is_dir():
        for html_path in sorted(dd_dir.glob("*.html")):
            hint = html_path.stem if ISO_DATE_RE.fullmatch(html_path.stem) else None
            html = html_path.read_text(encoding="utf-8", errors="replace")
            for rec in parse_daily_digest_html(html, digest_date_hint=hint):
                _ingest(rec)

    # 2. ULS file-number search HTMLs
    fs_dir = root / "file-search"
    if fs_dir.is_dir():
        for html_path in sorted(fs_dir.glob("*.html")):
            html = html_path.read_text(encoding="utf-8", errors="replace")
            for rec in parse_edocs_search_html(html, query_file_number=html_path.stem):
                _ingest(rec)

    # 3. Direct doc-number search HTMLs
    ds_dir = root / "doc-search"
    if ds_dir.is_dir():
        for html_path in sorted(ds_dir.glob("*.html")):
            target_dn = normalize_doc_number(html_path.stem)
            html = html_path.read_text(encoding="utf-8", errors="replace")
            for rec in parse_edocs_search_html(html):
                if target_dn and rec["doc_number"] != target_dn:
                    continue
                _ingest(rec)

    # 4. Canonical /edoc/<guid> full pages
    dp_dir = root / "doc-pages"
    if dp_dir.is_dir():
        for html_path in sorted(dp_dir.glob("*.html")):
            html = html_path.read_text(encoding="utf-8", errors="replace")
            rec = parse_edoc_full_page_html(html, guid=html_path.stem)
            if rec:
                _ingest(rec)

    # 5. Bureau RSS XMLs — supplement bureau tags by edocs_id
    rss_bureaus_by_guid: dict[str, set[str]] = {}
    rss_root = root / "rss"
    if rss_root.is_dir():
        for day_dir in sorted(p for p in rss_root.iterdir() if p.is_dir()):
            for xml_path in sorted(day_dir.glob("bureau_*.xml")):
                b_hint = xml_path.stem.removeprefix("bureau_")
                try:
                    items = parse_rss_xml(xml_path.read_bytes(), bureau_hint=b_hint)
                except Exception:
                    continue
                for it in items:
                    gid = it.get("edocs_id")
                    if gid and it.get("bureaus"):
                        rss_bureaus_by_guid.setdefault(str(gid), set()).update(it["bureaus"])

    # 6. Attachments + manifest SHA-256 verification + deterministic .txt file-number & band matching
    att_dir = root / "attachments"
    att_manifest: dict[str, Any] = {}
    manifest_path = att_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                att_manifest = loaded
        except Exception:
            att_manifest = {}

    matcher = SpectrumMatcher() if match_bands else None

    final_records: list[dict[str, Any]] = []
    for dn in sorted(by_doc_num):
        rec = by_doc_num[dn]
        if not EDOCS_DOC_NUMBER_RE.fullmatch(dn):
            continue
        released = rec.get("released_date") or rec.get("digest_date")
        if not released or not ISO_DATE_RE.fullmatch(str(released)):
            continue
        rec["released_date"] = str(released)

        # Supplement bureaus from RSS GUID match
        gid = rec.get("edocs_id")
        if gid and str(gid) in rss_bureaus_by_guid:
            bset = set(rec.get("bureaus") or []) | rss_bureaus_by_guid[str(gid)]
            if len(bset) > 1 and "FCC" in bset:
                bset.discard("FCC")
            rec["bureaus"] = sorted(bset)

        if not rec.get("bureaus"):
            rec["bureaus"] = ["FCC"]

        # Resolve cached .txt and .pdf attachments
        txt_path = _resolve_attachment_file(att_dir, rec.get("txt_url"), dn, "txt") if att_dir.is_dir() else None
        pdf_path = _resolve_attachment_file(att_dir, rec.get("pdf_url"), dn, "pdf") if att_dir.is_dir() else None

        rec["local_txt_path"] = str(txt_path) if txt_path else None
        rec["local_pdf_path"] = str(pdf_path) if pdf_path else None

        # Verify manifest SHA-256 against disk bytes (loud failure on corruption)
        def _verified_sha(p: Path) -> str:
            actual = sha256_file(p)
            m_entry = att_manifest.get(p.name)
            if isinstance(m_entry, dict) and m_entry.get("sha256") and m_entry["sha256"] != actual:
                raise ValueError(
                    f"SHA-256 mismatch on cached attachment {p}: manifest={m_entry['sha256']} disk={actual}"
                )
            return actual

        primary_sha: str | None = None
        if txt_path is not None:
            primary_sha = _verified_sha(txt_path)
            if pdf_path is not None:
                _verified_sha(pdf_path)
        elif pdf_path is not None:
            primary_sha = _verified_sha(pdf_path)
        rec["attachment_sha256"] = primary_sha

        # Deterministic file_number extraction + optional W19-compliant band matching from cached .txt
        txt_body = ""
        if txt_path is not None:
            txt_body = txt_path.read_text(encoding="utf-8", errors="replace")
            extracted_fns = extract_file_numbers_from_txt(txt_body)
            if extracted_fns:
                rec["file_numbers"] = sorted(set(rec.get("file_numbers") or []) | set(extracted_fns))

        band_edges: list[dict[str, Any]] = []
        if matcher is not None and rec.get("fcc_doc_type") in SUBSTANTIVE_FCC_TYPES:
            header_blob = "\n".join(
                part for part in (
                    rec.get("title") or "",
                    rec.get("synopsis") or "",
                    _extract_header_for_band_match(txt_body),
                )
                if part
            )
            seen_b: set[str] = set()
            for m in matcher.match_text(header_blob):
                tid = m["term_id"]
                if tid in seen_b:
                    continue
                # Guard bare "PCS" against company names ("PCS Partners, L.P.") and
                # Narrowband PCS (901-941 MHz, distinct from Broadband PCS 1850-1995 MHz).
                if tid == "band-pcs" and m["method"] == "synonym_alias":
                    mt = (m.get("matched_text") or "").strip().lower()
                    ev = (m.get("evidence_span") or "").lower()
                    if mt == "pcs" and (
                        "narrowband pcs" in ev
                        or re.search(r"\bpcs\s+(?:partners|corp|inc|llc|l\.p\.)\b", ev)
                    ):
                        continue
                seen_b.add(tid)
                band_edges.append({
                    "band_id": tid,
                    "method": f"edocs_{m['method']}",
                    "confidence": m["confidence"],
                    "evidence_span": m["evidence_span"],
                    "review_status": "heuristic",
                })
        rec["band_matches"] = band_edges

        final_records.append(rec)

    return final_records


def _ensure_indexes(session) -> None:
    session.execute_write(
        lambda tx: tx.run(
            "CREATE INDEX doc_number_idx IF NOT EXISTS FOR (d:Document) ON (d.doc_number)"
        )
    )
    session.execute_write(
        lambda tx: tx.run(
            "CREATE INDEX doc_source_idx IF NOT EXISTS FOR (d:Document) ON (d.doc_source)"
        )
    )


def _fetch_existing_doc_map() -> tuple[dict[str, str], dict[str, str]]:
    """Fetch existing ECFS/EDOCS Document keys deterministically (two-pass).

    Pass 1 registers explicit `d.doc_number` matches (`ORDER BY d.document_key ASC`).
    Pass 2 fills `fcc:<doc_number>` fallbacks ONLY when no node already carries that
    explicit `doc_number` (prevents non-deterministic collisions on WORKSPACE_DOC pairs).
    """
    rows = run(
        "MATCH (d:Document) WHERE d.doc_source IN ['ecfs', 'edocs'] "
        "RETURN d.document_key AS k, d.doc_number AS dn "
        "ORDER BY d.document_key ASC"
    )
    by_doc_num: dict[str, str] = {}
    by_key: dict[str, str] = {}
    fcc_fallbacks: list[tuple[str, str]] = []
    for r in rows:
        k = r["k"]
        if not k:
            continue
        by_key[k] = k
        dn = normalize_doc_number(r["dn"])
        if dn:
            by_doc_num.setdefault(dn, k)
        elif k.startswith("fcc:"):
            dn_from_key = normalize_doc_number(k.removeprefix("fcc:"))
            if dn_from_key:
                fcc_fallbacks.append((dn_from_key, k))
    for dn_from_key, k in fcc_fallbacks:
        by_doc_num.setdefault(dn_from_key, k)
    return by_doc_num, by_key


def load_edocs_records(
    records: list[dict[str, Any]],
    *,
    match_bands: bool = True,
) -> dict[str, int]:
    """Idempotently MERGE EDOCS records into Neo4j with zero duplicate Document nodes.

    - Owned `doc_source='edocs'` nodes refresh all EDOCS-owned properties and reconcile
      `{source:'edocs'}` edges cleanly on offline replay.
    - Existing `doc_source='ecfs'` nodes are enriched non-destructively in place.
    """
    if not records:
        return {"records": 0, "created": 0, "enriched": 0, "issued_by": 0, "in_proceeding": 0, "touches_band": 0}

    by_doc_num, by_key = _fetch_existing_doc_map()

    bureau_specs: dict[str, dict[str, str]] = {}
    doc_rows: list[dict[str, Any]] = []
    issued_edges: list[dict[str, str]] = []
    proc_edges: list[dict[str, str]] = []
    band_edges: list[dict[str, Any]] = []
    created_est = 0
    enriched_est = 0

    for rec in records:
        dn = rec["doc_number"]
        edocs_id = rec.get("edocs_id")
        target_key = (
            by_doc_num.get(dn)
            or (by_key.get(f"edocs:{edocs_id}") if edocs_id else None)
            or by_key.get(rec["document_key"])
            or rec["document_key"]
        )
        if target_key in by_key:
            enriched_est += 1
        else:
            created_est += 1
            by_key[target_key] = target_key
            by_doc_num[dn] = target_key

        doc_rows.append({
            "target_key": target_key,
            "doc_number": dn,
            "edocs_id": edocs_id,
            "title": rec.get("title") or dn,
            "synopsis": rec.get("synopsis"),
            "doc_type": rec.get("doc_type_raw") or "Order",
            "fcc_doc_type": rec.get("fcc_doc_type"),
            "fcc_doc_type_id": rec.get("fcc_doc_type_id"),
            "fcc_doc_type_rule": rec.get("fcc_doc_type_rule"),
            "adopted_date": rec.get("adopted_date"),
            "released_date": rec["released_date"],
            "digest_date": rec.get("digest_date"),
            "file_numbers": sorted(set(rec.get("file_numbers") or [])),
            "report_number": rec.get("report_number"),
            "citation": rec.get("citation"),
            "url": rec.get("url"),
            "pdf_url": rec.get("pdf_url"),
            "txt_url": rec.get("txt_url"),
            "local_txt_path": rec.get("local_txt_path"),
            "local_pdf_path": rec.get("local_pdf_path"),
            "attachment_sha256": rec.get("attachment_sha256"),
        })

        for b_edocs in rec.get("bureaus") or ["FCC"]:
            neo_code, b_name, canonical_edocs = bureau_neo4j_spec(b_edocs)
            bureau_specs[neo_code] = {
                "code": neo_code,
                "name": b_name,
                "edocs_bureau_code": canonical_edocs,
            }
            issued_edges.append({"k": target_key, "bureau_code": neo_code})

        # Explicit-only primary-source dockets (Principle 6)
        for dk in rec.get("dockets") or []:
            if DOCKET_STRICT_RE.fullmatch(dk):
                proc_edges.append({"k": target_key, "docket": dk})

        for bm in rec.get("band_matches") or []:
            band_edges.append({"k": target_key, **bm})

    with driver().session() as s:
        _ensure_indexes(s)

        # 1. Ensure Bureau nodes carry edocs_bureau_code without duplicating canonical nodes
        if bureau_specs:
            s.execute_write(
                lambda tx: tx.run(
                    """
                    UNWIND $rows AS row
                    MERGE (b:Bureau {code: row.code})
                    SET b.name = coalesce(b.name, row.name),
                        b.edocs_bureau_code = coalesce(b.edocs_bureau_code, row.edocs_bureau_code)
                    """,
                    rows=list(bureau_specs.values()),
                )
            )

        # 2. Non-destructive MERGE of Document nodes (owned doc_source='edocs' nodes refresh cleanly)
        for i in range(0, len(doc_rows), 500):
            batch = doc_rows[i : i + 500]
            s.execute_write(
                lambda tx, rows=batch: tx.run(
                    """
                    UNWIND $rows AS row
                    MERGE (d:Document {document_key: row.target_key})
                    ON CREATE SET
                        d.doc_source = 'edocs',
                        d.date = row.released_date,
                        d.title = row.title,
                        d.doc_type = row.doc_type
                    SET d.doc_number = row.doc_number,
                        d.edocs_id = CASE
                            WHEN d.doc_source = 'edocs' THEN row.edocs_id
                            ELSE coalesce(row.edocs_id, d.edocs_id)
                        END,
                        d.edocs_enriched = true,
                        d.adopted_date = CASE
                            WHEN d.doc_source = 'edocs' THEN row.adopted_date
                            ELSE coalesce(row.adopted_date, d.adopted_date)
                        END,
                        d.released_date = CASE
                            WHEN d.doc_source = 'edocs' THEN row.released_date
                            ELSE coalesce(row.released_date, d.released_date)
                        END,
                        d.digest_date = CASE
                            WHEN d.doc_source = 'edocs' THEN row.digest_date
                            ELSE coalesce(row.digest_date, d.digest_date)
                        END,
                        d.date = CASE
                            WHEN d.doc_source = 'edocs' THEN row.released_date
                            ELSE coalesce(d.date, row.released_date)
                        END,
                        d.title = CASE
                            WHEN d.doc_source = 'edocs' THEN row.title
                            WHEN d.title IS NULL OR trim(d.title) = ''
                                 OR d.title =~ '.*\\.(pdf|PDF|txt|TXT|docx|DOCX)$'
                                 OR d.title = row.doc_number
                            THEN row.title
                            ELSE d.title
                        END,
                        d.doc_type = CASE
                            WHEN d.doc_source = 'edocs' THEN row.doc_type
                            WHEN d.doc_type IS NULL OR trim(d.doc_type) = ''
                                 OR toUpper(d.doc_type) = 'OTHER'
                            THEN row.doc_type
                            ELSE d.doc_type
                        END,
                        d.fcc_doc_type = CASE
                            WHEN d.doc_source = 'edocs' THEN row.fcc_doc_type
                            ELSE coalesce(d.fcc_doc_type, row.fcc_doc_type)
                        END,
                        d.fcc_doc_type_id = CASE
                            WHEN d.doc_source = 'edocs' THEN row.fcc_doc_type_id
                            ELSE coalesce(d.fcc_doc_type_id, row.fcc_doc_type_id)
                        END,
                        d.fcc_doc_type_rule = CASE
                            WHEN d.doc_source = 'edocs' THEN row.fcc_doc_type_rule
                            ELSE coalesce(d.fcc_doc_type_rule, row.fcc_doc_type_rule)
                        END,
                        d.synopsis = CASE
                            WHEN d.doc_source = 'edocs' THEN row.synopsis
                            ELSE coalesce(row.synopsis, d.synopsis)
                        END,
                        d.report_number = CASE
                            WHEN d.doc_source = 'edocs' THEN row.report_number
                            ELSE coalesce(row.report_number, d.report_number)
                        END,
                        d.citation = CASE
                            WHEN d.doc_source = 'edocs' THEN row.citation
                            ELSE coalesce(d.citation, row.citation)
                        END,
                        d.url = CASE
                            WHEN d.doc_source = 'edocs' THEN row.url
                            ELSE coalesce(d.url, row.url)
                        END,
                        d.pdf_url = CASE
                            WHEN d.doc_source = 'edocs' THEN row.pdf_url
                            ELSE coalesce(row.pdf_url, d.pdf_url)
                        END,
                        d.txt_url = CASE
                            WHEN d.doc_source = 'edocs' THEN row.txt_url
                            ELSE coalesce(row.txt_url, d.txt_url)
                        END,
                        d.local_txt_path = CASE
                            WHEN d.doc_source = 'edocs' THEN row.local_txt_path
                            ELSE coalesce(row.local_txt_path, d.local_txt_path)
                        END,
                        d.local_pdf_path = CASE
                            WHEN d.doc_source = 'edocs' THEN row.local_pdf_path
                            ELSE coalesce(row.local_pdf_path, d.local_pdf_path)
                        END,
                        d.attachment_sha256 = CASE
                            WHEN d.doc_source = 'edocs' THEN row.attachment_sha256
                            ELSE coalesce(row.attachment_sha256, d.attachment_sha256)
                        END,
                        d.file_numbers = CASE
                            WHEN d.doc_source = 'edocs' THEN row.file_numbers
                            ELSE reduce(
                                acc = [],
                                x IN coalesce(d.file_numbers, []) + row.file_numbers |
                                CASE WHEN x IS NOT NULL AND NOT x IN acc THEN acc + x ELSE acc END
                            )
                        END
                    """,
                    rows=rows,
                )
            )

        loaded_keys = [r["target_key"] for r in doc_rows]

        # 3. Reconcile & MERGE (:Document)-[:ISSUED_BY {source:'edocs'}]->(:Bureau)
        s.execute_write(
            lambda tx, keys=loaded_keys: tx.run(
                """
                UNWIND $keys AS k
                MATCH (:Document {document_key: k})-[r:ISSUED_BY {source: 'edocs'}]->()
                DELETE r
                """,
                keys=keys,
            )
        )
        for i in range(0, len(issued_edges), 500):
            batch = issued_edges[i : i + 500]
            s.execute_write(
                lambda tx, edges=batch: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (d:Document {document_key: e.k}), (b:Bureau {code: e.bureau_code})
                    MERGE (d)-[r:ISSUED_BY]->(b)
                    SET r.source = 'edocs'
                    """,
                    edges=edges,
                )
            )

        # 4. Reconcile (on owned edocs nodes) & MERGE explicit-only (:Document)-[:IN_PROCEEDING]->(:Proceeding)
        s.execute_write(
            lambda tx, keys=loaded_keys: tx.run(
                """
                UNWIND $keys AS k
                MATCH (:Document {document_key: k, doc_source: 'edocs'})-[r:IN_PROCEEDING {source: 'edocs'}]->()
                DELETE r
                """,
                keys=keys,
            )
        )
        for i in range(0, len(proc_edges), 500):
            batch = proc_edges[i : i + 500]
            s.execute_write(
                lambda tx, edges=batch: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (d:Document {document_key: e.k})
                    MERGE (p:Proceeding {bureau_id: e.docket})
                    MERGE (d)-[r:IN_PROCEEDING]->(p)
                    ON CREATE SET r.source = 'edocs'
                    """,
                    edges=edges,
                )
            )

        # 5. W19-compliant (:Document)-[:TOUCHES_BAND]->(:SpectrumBand)
        #    Only reconcile heuristic edocs_* edges when match_bands=True (--no-bands leaves existing edges intact)
        if match_bands:
            s.execute_write(
                lambda tx, keys=loaded_keys: tx.run(
                    """
                    UNWIND $keys AS k
                    MATCH (:Document {document_key: k})-[r:TOUCHES_BAND {review_status: 'heuristic'}]->()
                    WHERE r.method STARTS WITH 'edocs_'
                    DELETE r
                    """,
                    keys=keys,
                )
            )
            for i in range(0, len(band_edges), 500):
                batch = band_edges[i : i + 500]
                s.execute_write(
                    lambda tx, edges=batch: tx.run(
                        """
                        UNWIND $edges AS e
                        MATCH (d:Document {document_key: e.k}), (b:SpectrumBand {band_id: e.band_id})
                        MERGE (d)-[r:TOUCHES_BAND]->(b)
                        ON CREATE SET r.method = e.method,
                                      r.confidence = e.confidence,
                                      r.evidence_span = e.evidence_span,
                                      r.review_status = e.review_status
                        """,
                        edges=edges,
                    )
                )

    return {
        "records": len(doc_rows),
        "created": created_est,
        "enriched": enriched_est,
        "issued_by": len(issued_edges),
        "in_proceeding": len(proc_edges),
        "touches_band": len(band_edges),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw-root", type=Path, help="Override raw EDOCS cache directory (default: RAW_ROOT/edocs)")
    ap.add_argument("--no-bands", action="store_true", help="Skip SpectrumMatcher TOUCHES_BAND tagging")
    ap.add_argument("--dry-run", action="store_true", help="Parse and print summary without writing to Neo4j")
    args = ap.parse_args(argv)

    records = collect_edocs_records(raw_root=args.raw_root, match_bands=not args.no_bands)
    if args.dry_run:
        print(f"dry-run: collected {len(records)} EDOCS records")
        for r in records[:20]:
            print(
                f"  {r['doc_number']:12s} | {r['released_date']} | {r['bureaus']} | "
                f"{r['doc_type_raw']} ({r['fcc_doc_type']}) | dkts={r['dockets']} | "
                f"fns={len(r['file_numbers'])} | txt={bool(r['local_txt_path'])}"
            )
        return 0

    stats = load_edocs_records(records, match_bands=not args.no_bands)
    live_edocs = run("MATCH (d:Document {doc_source:'edocs'}) RETURN count(d) AS c")[0]["c"]
    live_enriched = run("MATCH (d:Document {edocs_enriched:true}) RETURN count(d) AS c")[0]["c"]
    live_issued = run("MATCH ()-[r:ISSUED_BY]->() RETURN count(r) AS c")[0]["c"]
    print(
        f"load_edocs complete: {json.dumps(stats)}\n"
        f"  live Document(doc_source='edocs')  : {live_edocs}\n"
        f"  live Document(edocs_enriched=true) : {live_enriched}\n"
        f"  live ISSUED_BY edges               : {live_issued}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
