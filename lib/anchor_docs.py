"""Anchor-document discovery & materialization for V2 issue-spine extraction (D80).

Supports four docket initiation modes:
  - fcc_rulemaking          : FCC NOI / NPRM / FNPRM (primary Commission order)
  - petition_public_notice  : Party Petition(s) for Rulemaking + FCC Public Notice
                              (e.g. MB 26-263: XGN Petition + DA-26-1000)
  - petition_only           : Party Petition(s) for Rulemaking without PN/NPRM yet
  - public_notice_only      : FCC Public Notice with no Petition or NPRM
  - manual                  : Explicit caller-supplied role:path_or_url entries
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from lib import config
from lib.fetch import save as fetch_save
from lib.normalize import is_commission_document

MIN_ANCHOR_CHARS = 200

RULEMAKING_TYPES = {
    "NPRM": "nprm",
    "FURTH NPRM": "nprm",
    "FNPRM": "nprm",
    "NOTICE OF PROPOSED RULEMAKING": "nprm",
    "FURTHER NOTICE OF PROPOSED RULEMAKING": "nprm",
    "NOI": "noi",
    "NOTICE OF INQUIRY": "noi",
}
PN_TYPES = {"PUB NOTICE", "PUBLIC NOTICE", "PN"}
RULEMAKING_PETITION_TYPES = {"PET RM", "PETITION FOR RULEMAKING"}
PETITION_TYPES = {*RULEMAKING_PETITION_TYPES, "PETITION", "PET"}

_ECFS_DOC_RE = re.compile(r"/ecfs/document/(\d+)/(\d+)", re.I)
_ADVERSARIAL_PETITION_RE = re.compile(
    r"\b(?:petition\s+to\s+deny|petition\s+for\s+stay|emergency\s+petition"
    r"|petition\s+for\s+reconsideration|application\s+for\s+review)\b",
    re.I,
)


def is_adversarial_petition(
    short: str,
    desc: str,
    *,
    filename: str | None = None,
    description: str | None = None,
    local_text: Path | None = None,
) -> bool:
    """Return True for non-PET-RM petitions whose title/text indicates an
    adversarial filing (e.g. Petition to Deny, Petition for Stay, Petition for
    Reconsideration) that can invert issue-spine stance polarity if auto-approved."""
    if short in RULEMAKING_PETITION_TYPES or desc in RULEMAKING_PETITION_TYPES:
        return False
    probe_parts = [filename or "", description or ""]
    if local_text is not None and local_text.exists():
        try:
            probe_parts.append(local_text.read_text(errors="replace")[:1500])
        except Exception:
            pass
    probe = re.sub(r"[_-]+", " ", " ".join(probe_parts))
    return bool(_ADVERSARIAL_PETITION_RE.search(probe))


def _raw_records(docket: str, raw_root: Path) -> list[dict]:
    d = raw_root / "ecfs-filings" / docket
    if not d.exists():
        return []
    by_sid: dict[str, dict] = {}
    for path in sorted(d.glob("*.jsonl")):
        for line in path.open(errors="replace"):
            try:
                rec = json.loads(line)
            except Exception:
                continue
            sid = str(rec.get("id_submission") or "")
            if sid and rec.get("express_comment") != 1:
                by_sid[sid] = rec
    return sorted(by_sid.values(), key=lambda r: str(r.get("date_submission") or ""))


def _resolve_doc_url(rec: dict) -> tuple[str | None, str | None]:
    """Prefer docs.fcc.gov PDF URLs; fall back to D50 plural /ecfs/documents/{sid}/{n}."""
    docs = rec.get("documents") or []
    for doc in docs:
        src = (doc.get("src") or "").strip()
        if src.lower().startswith(("https://docs.fcc.gov/", "http://docs.fcc.gov/")):
            return src, (doc.get("filename") or Path(src.split("?", 1)[0]).name)
    for doc in docs:
        src = (doc.get("src") or "").strip()
        m = _ECFS_DOC_RE.search(src)
        if m:
            d50_url = f"https://www.fcc.gov/ecfs/documents/{m.group(1)}/{m.group(2)}"
            fname = doc.get("filename") or f"{m.group(1)}_{m.group(2)}.pdf"
            return d50_url, fname
        if src.lower().startswith(("https://", "http://")):
            return src, (doc.get("filename") or Path(src.split("?", 1)[0]).name)
    return None, None


def _local_filing_texts(docket: str, sid: str, raw_root: Path) -> list[Path]:
    sid_dir = raw_root / "ecfs-filing-text" / docket / sid
    if not sid_dir.exists():
        return []
    return sorted(sid_dir.glob("*.txt"))


def _run_pdftotext(pdf_path: Path, txt_path: Path) -> None:
    subprocess.run(["pdftotext", "-layout", str(pdf_path), str(txt_path)], check=True)


def _ocr_fallback(pdf_path: Path) -> tuple[str, int]:
    from tools.ocr_salvage import ocr_pdf
    return ocr_pdf(pdf_path, dpi=300, psm="3")


def discover_anchors(docket: str, *, raw_root: Path | None = None) -> dict[str, Any]:
    raw_root = raw_root or config.RAW_ROOT
    records = _raw_records(docket, raw_root)

    rulemaking_hits: list[dict[str, Any]] = []
    pn_hits: list[dict[str, Any]] = []
    petition_hits: list[dict[str, Any]] = []

    for rec in records:
        st = rec.get("submissiontype") or {}
        short = (st.get("short") or "").strip().upper()
        desc = (st.get("description") or "").strip().upper()
        sid = str(rec.get("id_submission") or "")
        dt = str(rec.get("date_submission") or "")[:10]
        doc_num = (rec.get("delegated_authority_number") or "").strip()

        if is_commission_document(rec):
            url, fname = _resolve_doc_url(rec)
            role = RULEMAKING_TYPES.get(short) or RULEMAKING_TYPES.get(desc)
            if role and url:
                rulemaking_hits.append({
                    "role": role,
                    "sid": sid,
                    "doc_number": doc_num or fname,
                    "label": doc_num or fname or sid,
                    "date": dt,
                    "url": url,
                    "filename": fname,
                })
            elif (short in PN_TYPES or desc in PN_TYPES) and url:
                pn_hits.append({
                    "role": "public_notice",
                    "sid": sid,
                    "doc_number": doc_num or fname,
                    "label": doc_num or fname or sid,
                    "date": dt,
                    "url": url,
                    "filename": fname,
                })
        elif short in PETITION_TYPES or desc in PETITION_TYPES:
            txts = _local_filing_texts(docket, sid, raw_root)
            url, fname = _resolve_doc_url(rec)
            filer = ((rec.get("filers") or [{}])[0].get("name") or "Petitioner")
            adversarial = is_adversarial_petition(
                short,
                desc,
                filename=fname,
                description=str(rec.get("description") or ""),
                local_text=txts[0] if txts else None,
            )
            entry: dict[str, Any] = {
                "role": "petition",
                "sid": sid,
                "doc_number": f"sid:{sid}",
                "label": f"Petition ({filer})",
                "date": dt,
                "submission_type": short or desc,
                "adversarial": adversarial,
                "local_text": str(txts[0]) if txts else None,
                "all_local_texts": [str(p) for p in txts],
            }
            if url:
                entry["url"] = url
                entry["filename"] = fname
            petition_hits.append(entry)

    if rulemaking_hits:
        return {
            "docket": docket,
            "mode": "fcc_rulemaking",
            "has_adversarial_petitions": False,
            "documents": [rulemaking_hits[-1]],
        }
    if petition_hits and pn_hits:
        docs = [pn_hits[0], *petition_hits]
        return {
            "docket": docket,
            "mode": "petition_public_notice",
            "has_adversarial_petitions": any(d.get("adversarial") for d in docs),
            "documents": docs,
        }
    if petition_hits:
        return {
            "docket": docket,
            "mode": "petition_only",
            "has_adversarial_petitions": any(d.get("adversarial") for d in petition_hits),
            "documents": petition_hits,
        }
    if pn_hits:
        return {
            "docket": docket,
            "mode": "public_notice_only",
            "has_adversarial_petitions": False,
            "documents": [pn_hits[0]],
        }
    return {
        "docket": docket,
        "mode": "unresolved",
        "has_adversarial_petitions": False,
        "documents": [],
    }


def materialize_anchors(
    docket: str,
    *,
    out_dir: Path | None = None,
    raw_root: Path | None = None,
    overrides: list[str] | None = None,
) -> Path:
    """Download/extract anchor PDFs to text (with OCR fallback) and write anchor_manifest.json."""
    out_dir = out_dir or (config.ENRICH_ROOT / docket / "anchors")
    out_dir.mkdir(parents=True, exist_ok=True)

    if overrides:
        docs = []
        for idx, spec in enumerate(overrides, 1):
            role, target = spec.split(":", 1)
            role = role.strip().lower()
            target = target.strip()
            entry: dict[str, Any] = {"role": role, "label": f"{role}-{idx}"}
            if target.startswith(("http://", "https://")):
                entry["url"] = target
                entry["filename"] = Path(target.split("?", 1)[0]).name or f"{role}_{idx}.pdf"
            else:
                p = Path(target)
                if p.suffix.lower() == ".pdf":
                    entry["local_pdf"] = str(p)
                else:
                    entry["local_text"] = str(p)
                entry["label"] = p.stem
            docs.append(entry)
        plan: dict[str, Any] = {"docket": docket, "mode": "manual", "documents": docs}
    else:
        plan = discover_anchors(docket, raw_root=raw_root)

    if not plan["documents"]:
        raise RuntimeError(
            f"{docket}: could not auto-discover anchor documents; "
            f"supply --anchor role:path_or_url explicitly"
        )

    for idx, doc in enumerate(plan["documents"], 1):
        txt_path = out_dir / f"{idx:02d}_{doc['role']}.txt"
        if doc.get("local_text") and Path(doc["local_text"]).exists():
            all_txts = [p for p in (doc.get("all_local_texts") or [doc["local_text"]]) if Path(p).exists()]
            combined = "\n\f\n".join(Path(p).read_text(errors="replace") for p in all_txts)
            if len(combined.strip()) >= MIN_ANCHOR_CHARS:
                txt_path.write_text(combined)
                doc["text_path"] = str(txt_path)
                doc["text_chars"] = len(combined)
                continue

        pdf_path = Path(doc["local_pdf"]) if doc.get("local_pdf") else (
            out_dir / (doc.get("filename") or f"{idx:02d}_{doc['role']}.pdf")
        )
        if doc.get("url") and (not pdf_path.exists() or pdf_path.stat().st_size == 0):
            fetch_save(doc["url"], pdf_path)
        if not pdf_path.exists():
            raise RuntimeError(f"anchor PDF missing for {docket}: {doc}")

        _run_pdftotext(pdf_path, txt_path)
        extracted = txt_path.read_text(errors="replace") if txt_path.exists() else ""
        if len(extracted.strip()) < MIN_ANCHOR_CHARS:
            ocr_text, _pages = _ocr_fallback(pdf_path)
            if len(ocr_text.strip()) < MIN_ANCHOR_CHARS:
                raise RuntimeError(
                    f"anchor PDF for {docket} yielded <{MIN_ANCHOR_CHARS} chars even after OCR: {pdf_path}"
                )
            txt_path.write_text(ocr_text)
            extracted = ocr_text
            doc["salvage"] = "ocr"
        doc["pdf_path"] = str(pdf_path)
        doc["text_path"] = str(txt_path)
        doc["text_chars"] = len(extracted)

    manifest_path = out_dir / "anchor_manifest.json"
    manifest_path.write_text(json.dumps(plan, indent=2))
    return manifest_path
