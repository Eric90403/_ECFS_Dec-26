#!/usr/bin/env python3
"""Find serial RF-health document dumpers across raw ECFS dockets.

Reads pre-conversion raw records (filers, pages, document filenames), adds
optional content/extraction evidence when those dockets are already enriched,
scores filers for serial dumping + RF-health topic, and optionally asks the
local LLM to adjudicate candidate clusters.

Usage:
    venv/bin/python tools/scan_rf_health_nuts.py --dockets 16-142 --with-chunks
    venv/bin/python tools/scan_rf_health_nuts.py --llm --out-dir /tmp/scan
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import difflib
import hashlib
import json
import os
import re
import statistics
import sys
import threading
import time

import yaml
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import chat, parse_json
from lib.normalize import normalize_name
from lib.rf_health_filter import iter_raw_standard_records, record_filer_names

RF_HEALTH_RE = re.compile(
    r"(?i)(?:\brfr\b|\bemf\b|\bemr\b|electro-?magnetic|microwave|"
    r"radio[-\s]*frequenc|wireless\s+radiation|cell\s+tower|cell\s+phone|"
    r"cellular\s+(?:phone|telephone|tower|radiation)|mobile\s+phone|"
    r"millimeter[-\s]*wave|mmwave|health\s+effects?|biological\s+effects?|"
    r"non-?ionizing|brain\s+tumou?r|cancer|\bdna\b|exposure\s+guideline|"
    r"safety\s+guideline|radiation|emf\s+injury|electromagnetic\s+hypersensitivity,"
    r"rf\s+radiation|emf\s+exposure|emf\s+safety)"
)
TOPIC_RE = re.compile(
    r"(?i)(?:ATSC\s*3\.0|ATSC\s*1\.0|Next\s*Gen\s*TV|nextgen\s*tv|simulcast(?:ing)?|"
    r"broadcast(?:er|ing|s)?|television|MVPD|tuner|multicast|channel\s+sharing)"
)

LLM_PROMPT_VERSION = "rf-health-nut-v1"
LLM_SYSTEM = (
    "You classify FCC ECFS filer clusters for a reusable ingestion exclusion list. "
    "Return strict JSON only."
)
LLM_PROMPT = """Classify the filer cluster below for an exclusion list.

Category definition:
- rf_health_nut: a SERIAL document dumper who repeatedly submits off-topic
  radiofrequency/EMF/wireless-health material, typically huge appended studies,
  court rulings, news articles, injury affidavits, or safety claims, regardless
  of the docket's actual subject.
- other_serial_dumper: serial/huge document dumper, but not predominantly RF-health.
- legitimate: on-topic policy/technical commenter or ordinary public commenter;
  legitimate RF/technical discussion in a relevant proceeding is NOT a target.
- unclear: evidence is insufficient or contradictory.

Evidence may include raw filer variants, filing/page/attachment totals, repeated
filenames, RF-health filename hits, content keyword ratios, extraction collapse
signals, and short excerpts. Use only the evidence provided.

Return ONLY:
{{"label":"rf_health_nut|other_serial_dumper|legitimate|unclear",
  "confidence":0.0,
  "evidence":["short factual reasons"],
  "rationale":"one concise sentence"}}

Dossier:
{dossier}
"""


@dataclass
class Thresholds:
    large_pages: int = 100
    serial_pages: int = 1000
    serial_filings: int = 20
    near_name_ratio: float = 0.90


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "cluster"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def discover_dockets(raw_root: Path) -> list[str]:
    root = raw_root / "ecfs-filings"
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def _load_manifest_stats(path: Path) -> dict[str, dict]:
    """Latest manifest row stats per SID (summed across attachments)."""
    if not path.exists():
        return {}
    latest: dict[tuple[str, str], dict] = {}
    for line in path.open(encoding="utf-8", errors="replace"):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        sid = str(row.get("sid") or "")
        if not sid:
            continue
        latest[(sid, str(row.get("n") or "1"))] = row
    out: dict[str, dict] = {}
    for (sid, _n), row in latest.items():
        cur = out.setdefault(sid, {"pages": 0, "chars": 0, "attachments": 0})
        cur["pages"] += int(row.get("pages") or 0)
        cur["chars"] += int(row.get("text_chars") or 0)
        cur["attachments"] += 1
    return out


def _load_extraction_stats(enrich_root: Path, docket: str) -> dict[str, dict]:
    """Per-SID extraction collapse stats if enrichment exists for the docket."""
    d = enrich_root / docket
    issues_path = d / "issues.json"
    ext_dir = d / "extractions"
    if not issues_path.exists() or not ext_dir.exists():
        return {}
    try:
        issue_count = len(json.loads(issues_path.read_text()))
    except Exception:
        return {}
    if issue_count < 10:
        return {}
    out: dict[str, dict] = {}
    for path in ext_dir.glob("*.json"):
        if not path.stem.isdigit():
            continue
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        positions = data.get("positions") or []
        stances = collections.Counter(
            p.get("stance") for p in positions if isinstance(p, dict))
        total = max(1, len(positions))
        out[path.stem] = {
            "positions": len(positions),
            "all_issues_oppose": bool(
                len(positions) >= issue_count
                and stances.get("oppose", 0) / total >= 0.95),
        }
    return out


def _load_content_stats(chunks_root: Path, docket: str) -> dict[str, dict]:
    """RF vs topic signal and short excerpts keyed by normalized filer name."""
    path = chunks_root / docket / "chunks.jsonl"
    if not path.exists():
        return {}
    out: dict[str, dict] = {}
    for line in path.open(encoding="utf-8", errors="replace"):
        if not line.strip():
            continue
        try:
            chunk = json.loads(line)
        except json.JSONDecodeError:
            continue
        filer = chunk.get("filer") or ""
        key = normalize_name(filer)
        if not key:
            continue
        text = chunk.get("text") or ""
        rf_hits = len(RF_HEALTH_RE.findall(text))
        topic_hits = len(TOPIC_RE.findall(text))
        rec = out.setdefault(key, {
            "chunks": 0, "chars": 0, "rf_hits": 0, "topic_hits": 0,
            "rf_dominant_chunks": 0, "snippets": [],
        })
        rec["chunks"] += 1
        rec["chars"] += len(text)
        rec["rf_hits"] += rf_hits
        rec["topic_hits"] += topic_hits
        if rf_hits >= 2 and rf_hits > topic_hits:
            rec["rf_dominant_chunks"] += 1
            if len(rec["snippets"]) < 3:
                rec["snippets"].append(" ".join(text.split())[:500])
    return out


def _new_accum(norm: str) -> dict:
    return {
        "normalized_keys": {norm},
        "raw_variants": set(),
        "raw_name_counts": collections.Counter(),
        "near_variant_merges": [],
        "dockets": set(),
        "filings": 0,
        "attachments": 0,
        "pages_total": 0,
        "pages": [],
        "multi_attachment_filings": 0,
        "large_pages_filings": 0,
        "rf_filename_docs": 0,
        "rf_filename_filings": 0,
        "filename_counts": collections.Counter(),
        "sample_filings": [],
        "types": collections.Counter(),
        "date_min": None,
        "date_max": None,
        "extracted_filings": 0,
        "all_issues_oppose_filings": 0,
        "latest_files": [],
    }


def _merge_accum(dst: dict, src: dict) -> None:
    for key in ("normalized_keys", "raw_variants", "dockets"):
        dst[key].update(src[key])
    for key in ("filings", "attachments", "pages_total",
                "multi_attachment_filings", "large_pages_filings",
                "rf_filename_docs", "rf_filename_filings",
                "extracted_filings", "all_issues_oppose_filings"):
        dst[key] += src[key]
    dst["pages"].extend(src["pages"])
    dst["filename_counts"].update(src["filename_counts"])
    dst["types"].update(src["types"])
    dst["raw_name_counts"].update(src["raw_name_counts"])
    dst["near_variant_merges"].extend(src.get("near_variant_merges", []))
    if src.get("_content"):
        cur = dst.setdefault("_content", {})
        for key in ("chunks", "chars", "rf_hits", "topic_hits", "rf_dominant_chunks"):
            cur[key] = cur.get(key, 0) + src["_content"].get(key, 0)
        cur["snippets"] = (cur.get("snippets", []) + src["_content"].get("snippets", []))[:3]
    for sample in src["sample_filings"]:
        if len(dst["sample_filings"]) < 10:
            dst["sample_filings"].append(sample)
    if src["date_min"] and (not dst["date_min"] or src["date_min"] < dst["date_min"]):
        dst["date_min"] = src["date_min"]
    if src["date_max"] and (not dst["date_max"] or src["date_max"] > dst["date_max"]):
        dst["date_max"] = src["date_max"]


def _finalize(norm: str, raw: dict, content: dict[str, dict] | None,
              thresholds: Thresholds) -> dict:
    content = content or {}
    cinfo = raw.get("_content") or content.get(norm, {})
    pages_list = raw["pages"] or [0]
    filings = raw["filings"]
    pages_total = raw["pages_total"]
    pages_max = max(pages_list) if pages_list else 0
    attachments = max(1, raw["attachments"])
    rf_docs = raw["rf_filename_docs"]
    rf_filings = raw["rf_filename_filings"]
    dup_occ = sum(c - 1 for c in raw["filename_counts"].values() if c > 1)
    content_chunks = cinfo.get("chunks", 0)
    rf_hits = cinfo.get("rf_hits", 0)
    topic_hits = cinfo.get("topic_hits", 0)
    rf_dom = cinfo.get("rf_dominant_chunks", 0)
    content_rf_share = round(rf_dom / max(1, content_chunks), 3)
    content_hit_share = round(rf_hits / max(1, rf_hits + topic_hits), 3)

    dump_score = 0
    if filings >= thresholds.serial_filings and pages_total >= thresholds.serial_pages:
        dump_score += 2
    if filings >= 5 and raw["large_pages_filings"] >= 2:
        dump_score += 2
    if pages_total >= 2 * thresholds.serial_pages:
        dump_score += 2
    if filings >= 3 and pages_max >= 5 * thresholds.large_pages:
        dump_score += 2
    if raw["multi_attachment_filings"] >= 10 and pages_total >= thresholds.serial_pages:
        dump_score += 1
    if (attachments >= 8 and raw["multi_attachment_filings"] >= 1
            and attachments / max(1, filings) >= 2):
        dump_score += 2
    if attachments >= 20 and raw["multi_attachment_filings"] >= 2:
        dump_score += 1
    if dup_occ >= 10:
        dump_score += 1
    if filings >= 100:
        dump_score += 1
    if pages_total >= 10 * thresholds.serial_pages:
        dump_score += 2

    serial = dump_score >= 2
    rf_filename_signal = (
        (rf_docs >= 2 and rf_filings >= 2)
        or (rf_docs >= 1 and serial and rf_docs / attachments >= 0.25)
    )
    content_signal = (
        rf_dom >= 2
        or (content_chunks >= 5 and content_rf_share >= 0.15)
        or (content_chunks >= 5 and content_hit_share >= 0.30)
    )
    rf_signal = rf_filename_signal or content_signal

    if serial and rf_signal:
        bucket = "rf_health_nut_candidate"
    elif serial:
        bucket = "other_serial_dumper_candidate"
    else:
        bucket = "clear"

    return {
        "id": _slugify(norm),
        "canonical_name": (raw["raw_name_counts"].most_common(1)[0][0]
                           if raw["raw_name_counts"] else norm),
        "normalized_keys": sorted(raw["normalized_keys"]),
        "raw_variants": sorted(raw["raw_variants"]),
        "dockets": sorted(raw["dockets"]),
        "docket_count": len(raw["dockets"]),
        "filings": filings,
        "attachments": raw["attachments"],
        "pages_total": pages_total,
        "pages_max": pages_max,
        "pages_median": statistics.median(pages_list),
        "multi_attachment_filings": raw["multi_attachment_filings"],
        "large_pages_filings": raw["large_pages_filings"],
        "large_pages_threshold": thresholds.large_pages,
        "rf_filename_docs": rf_docs,
        "rf_filename_filings": rf_filings,
        "rf_filename_share": round(rf_docs / attachments, 3),
        "duplicate_filename_occurrences": dup_occ,
        "unique_filenames": len(raw["filename_counts"]),
        "content_chunks": content_chunks,
        "content_chars": cinfo.get("chars", 0),
        "content_rf_hits": rf_hits,
        "content_topic_hits": topic_hits,
        "content_rf_dominant_chunks": rf_dom,
        "content_rf_share": content_rf_share,
        "content_hit_share": content_hit_share,
        "content_snippets": cinfo.get("snippets", []),
        "extracted_filings": raw["extracted_filings"],
        "all_issues_oppose_filings": raw["all_issues_oppose_filings"],
        "dump_score": dump_score,
        "serial": serial,
        "rf_signal": rf_signal,
        "bucket": bucket,
        "types": dict(raw["types"]),
        "date_min": raw["date_min"],
        "date_max": raw["date_max"],
        "sample_filings": raw["sample_filings"][:10],
        "top_filenames": [
            {"filename": name, "count": count}
            for name, count in raw["filename_counts"].most_common(20)
        ],
        "near_variant_merges": list(raw.get("near_variant_merges", [])),
        "llm": None,
    }


def _near_variant_match(a: str, b: str, min_ratio: float) -> bool:
    if a == b:
        return False
    ta, tb = a.split(), b.split()
    if ta and tb and len(ta) != len(tb):
        return _name_contains(a, b) or _name_contains(b, a)
    if len(ta) != len(tb) or not ta or len(ta) < 2 or ta[-1] != tb[-1]:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= min_ratio


def _name_contains(haystack: str, needle: str) -> bool:
    ht, nt = haystack.split(), needle.split()
    if not nt or len(nt) > len(ht):
        return False
    for i in range(len(ht) - len(nt) + 1):
        if ht[i:i + len(nt)] == nt:
            return True
    return False


def _collect_groups(dockets: list[str], raw_root: Path, text_root: Path,
                    chunks_root: Path, enrich_root: Path,
                    thresholds: Thresholds, *, with_chunks: bool,
                    with_extractions: bool) -> dict[str, dict]:
    groups: dict[str, dict] = {}
    for docket in dockets:
        manifest = _load_manifest_stats(text_root / docket / "manifest.jsonl")
        extstats = (_load_extraction_stats(enrich_root, docket)
                    if with_extractions else {})
        for sid, record in iter_raw_standard_records(docket, raw_root=raw_root):
            names = record_filer_names(record)
            if not names:
                continue
            docs = record.get("documents") or []
            filenames = []
            rf_doc_count = 0
            for doc in docs:
                if not isinstance(doc, dict):
                    continue
                fn = doc.get("filename") or ""
                desc = doc.get("description") or ""
                label = fn or desc
                if label:
                    filenames.append(label)
                if RF_HEALTH_RE.search(fn) or RF_HEALTH_RE.search(desc):
                    rf_doc_count += 1
            mstats = manifest.get(sid) or {}
            raw_pages = int(record.get("total_page_count") or 0)
            pages = max(raw_pages, int(mstats.get("pages") or 0))
            attachments = len(docs) or int(mstats.get("attachments") or 0)
            date = record.get("date_received") or record.get("date_submission")
            sub_type = (record.get("submissiontype") or {}).get("short") or ""
            ext = extstats.get(sid) or {}

            by_norm: dict[str, set[str]] = {}
            for name in names:
                norm = normalize_name(name)
                if norm:
                    by_norm.setdefault(norm, set()).add(name)
            for norm, raw_names in by_norm.items():
                g = groups.setdefault(norm, _new_accum(norm))
                g["raw_variants"].update(raw_names)
                g["raw_name_counts"].update(raw_names)
                g["dockets"].add(docket)
                g["filings"] += 1
                g["attachments"] += attachments
                g["pages_total"] += pages
                g["pages"].append(pages)
                if attachments > 1:
                    g["multi_attachment_filings"] += 1
                if pages >= thresholds.large_pages:
                    g["large_pages_filings"] += 1
                g["rf_filename_docs"] += rf_doc_count
                if rf_doc_count:
                    g["rf_filename_filings"] += 1
                for fn in filenames:
                    g["filename_counts"][fn] += 1
                if sub_type:
                    g["types"][sub_type] += 1
                if date:
                    if not g["date_min"] or date < g["date_min"]:
                        g["date_min"] = date
                    if not g["date_max"] or date > g["date_max"]:
                        g["date_max"] = date
                if ext:
                    g["extracted_filings"] += 1
                    if ext.get("all_issues_oppose"):
                        g["all_issues_oppose_filings"] += 1
                if len(g["sample_filings"]) < 10:
                    g["sample_filings"].append({
                        "docket": docket,
                        "sid": sid,
                        "type": sub_type,
                        "date": date,
                        "pages": pages,
                        "attachments": attachments,
                        "filenames": filenames[:8],
                    })
        if with_chunks:
            content = _load_content_stats(chunks_root, docket)
            for norm, cinfo in content.items():
                if norm in groups:
                    # Content is applied in finalize from this dict; stash it.
                    groups[norm].setdefault("_content", {})
                    cur = groups[norm]["_content"]
                    cur["chunks"] = cur.get("chunks", 0) + cinfo["chunks"]
                    cur["chars"] = cur.get("chars", 0) + cinfo["chars"]
                    cur["rf_hits"] = cur.get("rf_hits", 0) + cinfo["rf_hits"]
                    cur["topic_hits"] = cur.get("topic_hits", 0) + cinfo["topic_hits"]
                    cur["rf_dominant_chunks"] = (
                        cur.get("rf_dominant_chunks", 0) + cinfo["rf_dominant_chunks"])
                    cur["snippets"] = (cur.get("snippets", []) + cinfo["snippets"])[:3]
    return groups


def _merge_near_variants(groups: dict[str, dict], content: dict[str, dict] | None,
                         thresholds: Thresholds) -> dict[str, dict]:
    prelim = {
        norm: _finalize(norm, raw, content, thresholds)
        for norm, raw in groups.items()
    }
    absorbed: set[str] = set()
    ordered = sorted(
        (norm for norm, c in prelim.items()
         if c["bucket"] == "rf_health_nut_candidate"),
        key=lambda n: -prelim[n]["filings"])
    for norm in ordered:
        if norm in absorbed:
            continue
        for other, other_cluster in prelim.items():
            if other == norm or other in absorbed:
                continue
            if other_cluster["bucket"] not in {
                    "clear", "rf_health_nut_candidate"}:
                continue
            if other_cluster["filings"] > prelim[norm]["filings"]:
                continue
            if not _near_variant_match(norm, other, thresholds.near_name_ratio):
                continue
            # Only fold a near-name spelling into a candidate when that spelling
            # itself carries RF evidence; this keeps common-name collisions out.
            if not (other_cluster["rf_filename_docs"] >= 1
                    or other_cluster["content_rf_dominant_chunks"] >= 1):
                continue
            _merge_accum(groups[norm], groups[other])
            groups[norm].setdefault("near_variant_merges", []).append({
                "absorbed_key": other,
                "ratio": round(difflib.SequenceMatcher(None, norm, other).ratio(), 3),
            })
            absorbed.add(other)
    # Cooperation/role variants (e.g. "Outreach Director at CA Brain Tumor
    # Assn." filing the same document set as the named dumper) do not share a
    # normalized name. Merge candidate clusters that share a strong filename
    # overlap into the larger cluster.
    absorbed2: set[str] = set()
    remaining = sorted(
        (n for n in prelim if n not in absorbed),
        key=lambda n: -prelim[n]["filings"])
    for norm in remaining:
        if norm in absorbed2:
            continue
        if prelim[norm]["bucket"] != "rf_health_nut_candidate":
            continue
        base_files = set(groups[norm]["filename_counts"])
        if not base_files:
            continue
        for other in remaining:
            if other == norm or other in absorbed2 or other in absorbed:
                continue
            if prelim[other]["bucket"] != "rf_health_nut_candidate":
                continue
            other_files = set(groups[other]["filename_counts"])
            if not other_files:
                continue
            shared = len(base_files & other_files)
            smaller = min(len(base_files), len(other_files))
            if shared >= 3 and shared / max(1, smaller) >= 0.5:
                _merge_accum(groups[norm], groups[other])
                groups[norm].setdefault("near_variant_merges", []).append({
                    "absorbed_key": other,
                    "basis": "shared_filenames",
                    "shared_filenames": shared,
                })
                absorbed2.add(other)
                base_files = set(groups[norm]["filename_counts"])
    absorbed |= absorbed2
    for other in absorbed:
        groups.pop(other, None)
    return groups


def _cluster_content(groups: dict[str, dict]) -> dict[str, dict]:
    return {k: v.get("_content", {}) for k, v in groups.items() if v.get("_content")}


def scan(dockets: list[str], *, raw_root: Path | None = None,
         text_root: Path | None = None, chunks_root: Path | None = None,
         enrich_root: Path | None = None, thresholds: Thresholds | None = None,
         with_chunks: bool = False, with_extractions: bool = False) -> dict:
    raw_root = raw_root or config.RAW_ROOT
    text_root = text_root or (raw_root / "ecfs-filing-text")
    chunks_root = chunks_root or (config.DATA_ROOT / "chunks")
    enrich_root = enrich_root or config.ENRICH_ROOT
    thresholds = thresholds or Thresholds()
    groups = _collect_groups(
        dockets, raw_root, text_root, chunks_root, enrich_root, thresholds,
        with_chunks=with_chunks, with_extractions=with_extractions)
    content = _cluster_content(groups)
    groups = _merge_near_variants(groups, content, thresholds)
    clusters = [_finalize(norm, raw, content, thresholds)
                for norm, raw in groups.items()]
    clusters.sort(key=lambda c: (
        0 if c["bucket"] == "rf_health_nut_candidate" else
        1 if c["bucket"] == "other_serial_dumper_candidate" else 2,
        -c["pages_total"], -c["filings"], c["canonical_name"]))
    candidates = [c for c in clusters if c["bucket"] != "clear"]
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dockets_scanned": dockets,
        "thresholds": thresholds.__dict__,
        "counts": {
            "dockets": len(dockets),
            "filer_clusters": len(clusters),
            "candidates": len(candidates),
            "rf_health_nut_candidates": sum(
                1 for c in candidates if c["bucket"] == "rf_health_nut_candidate"),
            "other_serial_dumper_candidates": sum(
                1 for c in candidates if c["bucket"] == "other_serial_dumper_candidate"),
        },
        "candidates": candidates,
    }


def build_dossier(cluster: dict) -> dict:
    return {
        "canonical_name": cluster["canonical_name"],
        "raw_variants": cluster["raw_variants"],
        "dockets": cluster["dockets"][:30],
        "docket_count": cluster["docket_count"],
        "filings": cluster["filings"],
        "attachments": cluster["attachments"],
        "pages_total": cluster["pages_total"],
        "pages_max": cluster["pages_max"],
        "pages_median": cluster["pages_median"],
        "multi_attachment_filings": cluster["multi_attachment_filings"],
        "large_pages_filings": cluster["large_pages_filings"],
        "rf_filename_docs": cluster["rf_filename_docs"],
        "rf_filename_filings": cluster["rf_filename_filings"],
        "rf_filename_share": cluster["rf_filename_share"],
        "duplicate_filename_occurrences": cluster["duplicate_filename_occurrences"],
        "content_chunks": cluster["content_chunks"],
        "content_rf_share": cluster["content_rf_share"],
        "content_hit_share": cluster["content_hit_share"],
        "all_issues_oppose_filings": cluster["all_issues_oppose_filings"],
        "top_filenames": cluster["top_filenames"][:20],
        "sample_filings": [
            {**sample, "filenames": sample["filenames"][:5]}
            for sample in cluster["sample_filings"][:6]
        ],
        "content_snippets": cluster["content_snippets"][:3],
        "dump_score": cluster["dump_score"],
    }


def _llm_result_valid(obj: dict) -> bool:
    return (
        isinstance(obj, dict)
        and obj.get("label") in {
            "rf_health_nut", "other_serial_dumper", "legitimate", "unclear"}
        and isinstance(obj.get("confidence"), (int, float))
        and 0.0 <= float(obj["confidence"]) <= 1.0
        and isinstance(obj.get("evidence"), list)
    )


def _adjudicate_one(cluster: dict, cache: dict, cache_path: Path,
                    lock: threading.Lock) -> dict:
    dossier = build_dossier(cluster)
    dossier_json = json.dumps(dossier, sort_keys=True)
    key = hashlib.sha256(
        (LLM_PROMPT_VERSION + "\n" + dossier_json).encode()).hexdigest()
    with lock:
        cached = cache.get(key)
    if cached is not None:
        return dict(cached, cached=True)
    prompt = LLM_PROMPT.format(dossier=dossier_json)
    messages = [
        {"role": "system", "content": LLM_SYSTEM},
        {"role": "user", "content": prompt},
    ]
    exc = None
    for thinking in (False, True):
        try:
            response = chat(messages, max_tokens=1200,
                            thinking=thinking, temperature=0.0)
            obj = parse_json(response.get("content") or "")
            if _llm_result_valid(obj):
                result = {
                    "label": obj["label"],
                    "confidence": round(float(obj["confidence"]), 3),
                    "evidence": [str(x)[:300] for x in obj["evidence"][:8]],
                    "rationale": str(obj.get("rationale") or "")[:500],
                    "thinking": thinking,
                    "prompt_version": LLM_PROMPT_VERSION,
                    "cached": False,
                }
                with lock:
                    cache[key] = result
                    _atomic_write(cache_path, json.dumps(cache, indent=1))
                return result
            exc = ValueError("LLM JSON failed schema")
        except Exception as err:
            exc = err
    return {
        "label": "unclear",
        "confidence": 0.0,
        "evidence": [],
        "rationale": f"adjudication failed: {exc}",
        "thinking": False,
        "prompt_version": LLM_PROMPT_VERSION,
        "cached": False,
    }


def run_llm_adjudication(scan_result: dict, out_dir: Path, *,
                         max_inflight: int = 4) -> None:
    cache_path = out_dir / "llm_cache.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    lock = threading.Lock()
    candidates = [c for c in (scan_result.get("candidates") or [])
                  if c.get("bucket") == "rf_health_nut_candidate"]
    if not candidates:
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, max_inflight)) as pool:
        futures = {
            pool.submit(_adjudicate_one, c, cache, cache_path, lock): c
            for c in candidates
        }
        for i, future in enumerate(concurrent.futures.as_completed(futures), 1):
            cluster = futures[future]
            cluster["llm"] = future.result()
            label = cluster["llm"]["label"]
            conf = cluster["llm"]["confidence"]
            print(
                f"  [{i}/{len(candidates)}] {cluster['canonical_name']}: "
                f"{label} ({conf:.2f})", flush=True)


def _llm_confirmed(cluster: dict, min_confidence: float = 0.75) -> bool:
    llm = cluster.get("llm") or {}
    return llm.get("label") == "rf_health_nut" and float(
        llm.get("confidence") or 0.0) >= min_confidence


def write_collection(path: Path, scan_result: dict, *,
                     confirm_deterministic: bool = False,
                     min_confidence: float = 0.75) -> int:
    existing = {}
    if path.exists():
        try:
            old = yaml.safe_load(path.read_text()) or {}
            for c in old.get("clusters") or []:
                if isinstance(c, dict) and c.get("id"):
                    existing[c["id"]] = c
        except Exception:
            existing = {}
    clusters = []
    for c in scan_result.get("candidates") or []:
        if c["bucket"] != "rf_health_nut_candidate":
            continue
        if _llm_confirmed(c, min_confidence):
            status = "confirmed"
        elif confirm_deterministic:
            status = "confirmed"
        else:
            status = "proposed"
        evidence_bits = [
            f"{c['filings']} filings / {c['pages_total']} pages across "
            f"{c['docket_count']} docket(s)",
            f"{c['rf_filename_docs']} RF-health filename hit(s)",
        ]
        llm = c.get("llm") or {}
        if llm.get("label"):
            evidence_bits.append(
                f"LLM: {llm['label']} conf={llm.get('confidence')} "
                f"({llm.get('rationale', '')[:300]})")
        prev = existing.get(c["id"]) or {}
        merged_variants = sorted(set(c["raw_variants"])
                                 | set(prev.get("raw_variants") or []))
        merged_keys = sorted(set(c["normalized_keys"])
                              | set(prev.get("normalized_keys") or []))
        contains_norms = list(prev.get("contains_norms") or [])
        entry = {
            "id": c["id"],
            "canonical_name": c["canonical_name"],
            "status": status,
            "normalized_keys": merged_keys,
            "raw_variants": merged_variants,
            "evidence": "; ".join(evidence_bits),
        }
        if contains_norms:
            entry["contains_norms"] = contains_norms
        clusters.append(entry)
    data = {
        "version": 1,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "description": (
            "Confirmed serial RF-health document dumpers excluded before "
            "PDF/text/markdown conversion. Versioned global retention policy; "
            "separate from entity aliases."),
        "clusters": clusters,
    }
    _atomic_write(path, yaml.safe_dump(data, sort_keys=False))
    return sum(1 for c in clusters if c["status"] == "confirmed")


def write_review(out_dir: Path, scan_result: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write(out_dir / "scan.json", json.dumps(scan_result, indent=1))
    candidates = scan_result.get("candidates") or []
    lines = [
        "# RF-health-nut candidate review",
        "",
        f"Generated: {scan_result.get('generated_at')}",
        f"Dockets scanned: {scan_result['counts']['dockets']}",
        f"Filer clusters: {scan_result['counts']['filer_clusters']}",
        f"Candidates: {scan_result['counts']['candidates']}",
        "",
        "| bucket | name | dockets | filings | pages | max p | RF files | dup names | LLM |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for c in candidates:
        llm = c.get("llm") or {}
        llm_s = (f"{llm.get('label')} ({llm.get('confidence')})"
                 if llm else "-")
        lines.append(
            f"| {c['bucket']} | {c['canonical_name']} | {c['docket_count']} | "
            f"{c['filings']} | {c['pages_total']} | {c['pages_max']} | "
            f"{c['rf_filename_docs']} | {c['duplicate_filename_occurrences']} | "
            f"{llm_s} |")
    _atomic_write(out_dir / "review.md", "\n".join(lines) + "\n")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dockets", nargs="*", default=None,
                    help="docket ids; default all raw/ecfs-filings/*")
    ap.add_argument("--out-dir", type=Path,
                    default=config.DATA_ROOT / "reports" / "rf-health-nuts" / "latest")
    ap.add_argument("--with-chunks", action="store_true",
                    help="include existing chunks keyword/excerpt evidence")
    ap.add_argument("--with-extractions", action="store_true",
                    help="include extraction collapse evidence")
    ap.add_argument("--llm", action="store_true",
                    help="adjudicate candidate clusters with :8011")
    ap.add_argument("--max-inflight", type=int, default=4)
    ap.add_argument("--write-collection", type=Path, default=None,
                    help="write YAML collection path (proposed/confirmed)")
    ap.add_argument("--confirm-deterministic", action="store_true",
                    help="mark deterministic RF candidates confirmed even without LLM")
    ap.add_argument("--min-confidence", type=float, default=0.75)
    ap.add_argument("--large-pages", type=int, default=Thresholds.large_pages)
    ap.add_argument("--serial-pages", type=int, default=Thresholds.serial_pages)
    ap.add_argument("--serial-filings", type=int, default=Thresholds.serial_filings)
    ap.add_argument("--near-name-ratio", type=float,
                    default=Thresholds.near_name_ratio)
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    dockets = args.dockets or discover_dockets(config.RAW_ROOT)
    thresholds = Thresholds(
        large_pages=args.large_pages,
        serial_pages=args.serial_pages,
        serial_filings=args.serial_filings,
        near_name_ratio=args.near_name_ratio,
    )
    t0 = time.monotonic()
    result = scan(
        dockets, thresholds=thresholds, with_chunks=args.with_chunks,
        with_extractions=args.with_extractions)
    print(
        f"scanned {result['counts']['dockets']} dockets / "
        f"{result['counts']['filer_clusters']} filer clusters -> "
        f"{result['counts']['candidates']} candidates "
        f"({result['counts']['rf_health_nut_candidates']} RF-health, "
        f"{result['counts']['other_serial_dumper_candidates']} other) in "
        f"{time.monotonic() - t0:.1f}s", flush=True)
    rf_candidates = [c for c in result["candidates"]
                     if c.get("bucket") == "rf_health_nut_candidate"]
    if args.llm and rf_candidates:
        print(f"adjudicating {len(rf_candidates)} RF-health candidate(s) via "
              f"{config.LLM_URL}", flush=True)
        run_llm_adjudication(result, args.out_dir,
                             max_inflight=args.max_inflight)
    write_review(args.out_dir, result)
    if args.write_collection:
        n = write_collection(
            args.write_collection, result,
            confirm_deterministic=args.confirm_deterministic,
            min_confidence=args.min_confidence)
        print(f"wrote {args.write_collection} ({n} confirmed)", flush=True)
    print(f"review -> {args.out_dir / 'review.md'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
