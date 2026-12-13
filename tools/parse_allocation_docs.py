"""Parse FCC OET Allocation Table (fcctable.docx) and Allocation History File (fahf.docx).

Inputs (under /mnt/data/_ECFS_/raw/allocations/):
  - fcctable.docx  -> Tables 0..60 (47 CFR § 2.106 US Federal & Non-Federal band slices)
  - fahf.docx      -> FCC Allocation History File (longitudinal § 2.106 amendment records)

Outputs (under /mnt/data/_ECFS_/raw/allocations/parsed/):
  - us_allocations_2_106.jsonl   (one row per US Federal / Non-Federal band slice)
  - allocation_history.jsonl     (one row per FCC Allocation Table amendment action)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS}

UNIT_HEADER_RE = re.compile(
    r"Table of Frequency Allocations.*?(kHz|MHz|GHz)", re.I
)
PAGE_RE = re.compile(r"Page\s+(\d+)", re.I)

# Frequency range line at start of a Federal / Non-Federal cell
FREQ_RANGE_RE = re.compile(
    r"^(?P<lo>\d+(?:\.\d+)?)\s*[-–]\s*(?P<hi>\d+(?:\.\d+)?)(?:\s*(?P<unit>kHz|MHz|GHz))?$"
)
BELOW_RE = re.compile(r"^Below\s+(?P<hi>\d+(?:\.\d+)?)(?:\s*(?P<unit>kHz|MHz|GHz))?$", re.I)
ABOVE_RE = re.compile(r"^Above\s+(?P<lo>\d+(?:\.\d+)?)(?:\s*(?P<unit>kHz|MHz|GHz))?$", re.I)

FOOTNOTE_TOKEN_RE = re.compile(
    r"\b(?:5\.\d+[A-Z]{0,2}|US\d+[A-Z]{0,2}|NG\d+[A-Z]{0,2}|G\d+[A-Z]{0,2})\b"
)
RULE_PART_RE = re.compile(r"\((\d{1,3})([A-Z]?)\)")
DOCKET_NUM_RE = re.compile(r"\b(\d{2,3}-\d{1,4})\b")


def to_mhz(val: float, unit: str) -> float:
    u = unit.lower()
    if u == "khz":
        return round(val / 1000.0, 9)
    if u == "ghz":
        return round(val * 1000.0, 6)
    return round(val, 6)


def _cell_lines(tc: ET.Element) -> list[str]:
    lines = []
    for p in tc.findall(".//w:p", NS):
        txt = " ".join("".join(p.itertext()).split())
        if txt:
            lines.append(txt)
    return lines


def _parse_freq_header(line: str, default_unit: str) -> tuple[float | None, float | None, str, str] | None:
    """Return (min_mhz, max_mhz, unit, raw_label) if line is a frequency band header."""
    s = line.replace("\u00a0", " ").strip()
    # Strip trailing footnote tokens if any stuck on same line
    m = FREQ_RANGE_RE.match(s)
    if m:
        unit = m.group("unit") or default_unit
        lo = float(m.group("lo"))
        hi = float(m.group("hi"))
        return to_mhz(lo, unit), to_mhz(hi, unit), unit, f"{m.group('lo')}-{m.group('hi')} {unit}"
    m = BELOW_RE.match(s)
    if m:
        unit = m.group("unit") or default_unit
        hi = float(m.group("hi"))
        return 0.0, to_mhz(hi, unit), unit, f"Below {m.group('hi')} {unit}"
    m = ABOVE_RE.match(s)
    if m:
        unit = m.group("unit") or default_unit
        lo = float(m.group("lo"))
        return to_mhz(lo, unit), None, unit, f"Above {m.group('lo')} {unit}"
    return None


def _is_footnote_only_line(line: str) -> bool:
    stripped = FOOTNOTE_TOKEN_RE.sub("", line)
    stripped = re.sub(r"[\s,;()]+", "", stripped)
    return stripped == ""


def _parse_service_lines(lines: list[str]) -> tuple[list[dict], list[str]]:
    """Parse allocation service lines & standalone footnotes from a US Table cell block.

    Per 47 CFR § 2.105(d):
      - ALL CAPS service name -> status = 'primary'
      - Title/lowercase service name -> status = 'secondary'
    """
    # First merge wrapped continuation lines (hyphenated splits, multi-line ITU service names,
    # and parenthetical / 'except ...' qualifiers).
    merged: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if _is_footnote_only_line(line):
            merged.append(line)
            continue
        if merged and not _is_footnote_only_line(merged[-1]):
            prev = merged[-1]
            prev_u = prev.upper()
            line_u = line.upper()
            if prev.endswith("-"):
                merged[-1] = f"{prev}{line}"
                continue
            if (
                prev_u in ("AERONAUTICAL", "MARITIME", "LAND", "SPACE", "RADIO")
                or prev_u.endswith("AND TIME")
                or line.startswith("(")
                or line.startswith("except ")
                or line_u.startswith("SIGNAL-SATELLITE")
                or line_u.startswith("SIGNAL ")
                or line_u == "SIGNAL"
                or line.startswith("mobile-satellite")
                or line.startswith("mobile")
                or line.startswith("service")
                or line.startswith("and ")
                or line.startswith("or ")
                or line.startswith("satellite")
                or line.startswith("to-")
                or line.startswith("space")
                or (prev.count("(") > prev.count(")"))
            ):
                merged[-1] = f"{prev} {line}"
                continue
        merged.append(line)

    allocations: list[dict] = []
    band_footnotes: list[str] = []

    for line in merged:
        if _is_footnote_only_line(line):
            for fn in FOOTNOTE_TOKEN_RE.findall(line):
                if fn not in band_footnotes:
                    band_footnotes.append(fn)
            continue

        low = line.lower()
        if (
            low.startswith("(not allocated")
            or low == "not allocated"
            or "see previous page" in low
            or "see next page" in low
            or re.search(r"\d{6,}", line)
        ):
            # Still harvest any footnotes glued onto Word anchor artifacts
            for fn in FOOTNOTE_TOKEN_RE.findall(line):
                if fn not in band_footnotes:
                    band_footnotes.append(fn)
            continue

        inline_fns = FOOTNOTE_TOKEN_RE.findall(line)
        clean = FOOTNOTE_TOKEN_RE.sub("", line)
        clean = " ".join(clean.split()).strip(" ,;")
        if not clean:
            continue

        # Extract core service name (before '(' or 'except') to test PRIMARY vs secondary casing
        core = re.split(r"\(|except\b", clean, maxsplit=1)[0].strip()
        letters = [ch for ch in core if ch.isalpha()]
        if not letters:
            continue
        status = "primary" if all(ch.isupper() for ch in letters) else "secondary"

        # Separate qualifier if present
        qual = None
        if "(" in clean or "except" in clean:
            idx_p = clean.find("(")
            idx_e = clean.find("except")
            idxs = [i for i in (idx_p, idx_e) if i >= 0]
            if idxs:
                cut = min(idxs)
                qual = clean[cut:].strip()
                core = clean[:cut].strip()

        canonical = core.upper()
        SERVICE_FIXUPS = {
            "EARTH EXPLORATIONS-SATELLITE": "EARTH EXPLORATION-SATELLITE",
            "AERONAUTICAL RADIONAVI-GATION": "AERONAUTICAL RADIONAVIGATION",
            "RADIODETERMINATION-SATEL-LITE": "RADIODETERMINATION-SATELLITE",
        }
        canonical = SERVICE_FIXUPS.get(canonical, canonical)

        allocations.append({
            "service": canonical,
            "service_raw": core,
            "status": status,
            "qualifier": qual,
            "footnotes": inline_fns,
        })

    return allocations, band_footnotes


def _parse_rule_parts(lines: list[str]) -> list[dict]:
    out = []
    seen = set()
    for line in lines:
        matches = RULE_PART_RE.findall(line)
        if not matches:
            continue
        for part_num, subpart in matches:
            key = (part_num, subpart)
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "part": part_num,
                "subpart": subpart or None,
                "label": line,
            })
    return out


def _row_cells_norm_x(tr: ET.Element) -> tuple[int, list[tuple[float, float, str | None, list[str]]]]:
    """Return (total_width, [(f0, f1, vMerge, lines), ...]) normalized to [0.0..1.0].

    Handles both Word `pct` (sum=5000) and `dxa` (sum~13680 twips) cell widths.
    """
    raw: list[tuple[int, str | None, list[str]]] = []
    tot = 0
    for tc in tr.findall("w:tc", NS):
        tcPr = tc.find("w:tcPr", NS)
        w = 0
        vm = None
        if tcPr is not None:
            tcW = tcPr.find("w:tcW", NS)
            if tcW is not None:
                w = int(tcW.attrib.get(f"{{{W_NS}}}w", "0"))
            vme = tcPr.find("w:vMerge", NS)
            if vme is not None:
                vm = vme.attrib.get(f"{{{W_NS}}}val", "cont")
        raw.append((w, vm, _cell_lines(tc)))
        tot += w
    if tot <= 0:
        return 0, []
    x = 0.0
    out: list[tuple[float, float, str | None, list[str]]] = []
    for w, vm, lines in raw:
        f0 = x / tot
        f1 = (x + w) / tot
        out.append((f0, f1, vm, lines))
        x += w
    return tot, out


def parse_fcctable_docx(docx_path: Path) -> list[dict]:
    """Parse all US Federal & Non-Federal band slices from FCC OET fcctable.docx.

    Uses normalized [0.0..1.0] <w:tcW> X-coordinates calibrated from each page's
    'Federal Table' / 'Non-Federal Table' / 'FCC Rule Part(s)' header row so
    tables with variable Word tblGrid counts (3..10) and pct/dxa widths parse cleanly.
    """
    with zipfile.ZipFile(docx_path) as z:
        root = ET.fromstring(z.read("word/document.xml"))

    tbls = root.findall(".//w:tbl", NS)
    current_unit = "kHz"
    current_page: int | None = None
    # Calibrated fractional X boundaries [0..1] updated on every header table
    us_x0, fed_x1, nonfed_x1 = 0.50, 0.67, 0.85
    tol = 0.025

    fed_blocks: list[dict] = []
    nonfed_blocks: list[dict] = []

    active_fed: dict | None = None
    active_nonfed: dict | None = None
    seen_alloc_table = False

    for ti, tbl in enumerate(tbls):
        rows = tbl.findall("w:tr", NS)
        if not rows:
            continue
        _r0_w, r0_cells = _row_cells_norm_x(rows[0])
        r0_text = " ".join(" ".join(c[3]) for c in r0_cells)

        # Footnote sub-tables start after Page 67 (T61: "13 360-13 410 kHz" / "Table 2 to paragraph")
        if seen_alloc_table and (
            r0_text.startswith("13 360")
            or r0_text.startswith("13\u00a0360")
            or "Table 2 to paragraph" in r0_text
        ):
            break

        if "Table of Frequency Allocations" in r0_text:
            seen_alloc_table = True

        for ri, tr in enumerate(rows):
            tot_w, cells = _row_cells_norm_x(tr)
            if tot_w <= 0:
                continue
            row_text = " ".join(" ".join(c[3]) for c in cells)

            # Page header row: unit + page number
            if "Table of Frequency Allocations" in row_text:
                um = UNIT_HEADER_RE.search(row_text)
                if um:
                    current_unit = um.group(1)
                pm = PAGE_RE.search(row_text)
                if pm:
                    current_page = int(pm.group(1))
                continue

            # Column sub-header row: calibrate exact Federal / Non-Federal / Rule Part X bounds
            if "Federal Table" in row_text and "Non-Federal Table" in row_text:
                for x0, x1, _vm, lines in cells:
                    joined = " ".join(lines)
                    if "Non-Federal Table" in joined:
                        fed_x1 = x0
                        nonfed_x1 = x1
                    elif "Federal Table" in joined:
                        us_x0 = x0
                        fed_x1 = x1
                continue
            if "International Table" in row_text or "Region 1 Table" in row_text:
                continue

            # Classify cells in this row into shared_us, federal, non_federal, rule_parts
            shared_cell = None
            fed_cell = None
            nonfed_cell = None
            rp_lines: list[str] = []

            for x0, x1, vm, lines in cells:
                if x1 <= us_x0 + tol:
                    continue  # International Table (Regions 1/2/3)
                if x0 >= nonfed_x1 - tol:
                    rp_lines.extend(lines)
                elif x0 <= fed_x1 - tol and x1 >= fed_x1 + tol:
                    shared_cell = (vm, lines)
                elif x1 <= fed_x1 + tol:
                    fed_cell = (vm, lines)
                else:
                    nonfed_cell = (vm, lines)

            if shared_cell is not None:
                _vm, lines = shared_cell
                if lines:
                    fh = _parse_freq_header(lines[0], current_unit)
                    if fh:
                        min_mhz, max_mhz, unit, label = fh
                        blk_f = {
                            "table": "federal",
                            "shared_us_cell": True,
                            "min_mhz": min_mhz,
                            "max_mhz": max_mhz,
                            "unit": unit,
                            "band_label": label,
                            "raw_lines": list(lines[1:]),
                            "rule_part_lines": list(rp_lines),
                            "page": current_page,
                            "table_idx": ti,
                        }
                        blk_nf = {
                            "table": "non_federal",
                            "shared_us_cell": True,
                            "min_mhz": min_mhz,
                            "max_mhz": max_mhz,
                            "unit": unit,
                            "band_label": label,
                            "raw_lines": list(lines[1:]),
                            "rule_part_lines": list(rp_lines),
                            "page": current_page,
                            "table_idx": ti,
                        }
                        fed_blocks.append(blk_f)
                        nonfed_blocks.append(blk_nf)
                        active_fed = blk_f
                        active_nonfed = blk_nf
                    else:
                        if active_fed is not None:
                            active_fed["raw_lines"].extend(lines)
                            active_fed["rule_part_lines"].extend(rp_lines)
                        if active_nonfed is not None:
                            active_nonfed["raw_lines"].extend(lines)
                            active_nonfed["rule_part_lines"].extend(rp_lines)
                elif rp_lines:
                    if active_nonfed is not None:
                        active_nonfed["rule_part_lines"].extend(rp_lines)
                    if active_fed is not None:
                        active_fed["rule_part_lines"].extend(rp_lines)
                continue

            if fed_cell is not None:
                _vm, lines = fed_cell
                if lines:
                    fh = _parse_freq_header(lines[0], current_unit)
                    if fh:
                        min_mhz, max_mhz, unit, label = fh
                        blk_f = {
                            "table": "federal",
                            "shared_us_cell": False,
                            "min_mhz": min_mhz,
                            "max_mhz": max_mhz,
                            "unit": unit,
                            "band_label": label,
                            "raw_lines": list(lines[1:]),
                            "rule_part_lines": [],
                            "page": current_page,
                            "table_idx": ti,
                        }
                        fed_blocks.append(blk_f)
                        active_fed = blk_f
                    elif active_fed is not None:
                        active_fed["raw_lines"].extend(lines)

            if nonfed_cell is not None:
                _vm, lines = nonfed_cell
                if lines:
                    fh = _parse_freq_header(lines[0], current_unit)
                    if fh:
                        min_mhz, max_mhz, unit, label = fh
                        blk_nf = {
                            "table": "non_federal",
                            "shared_us_cell": False,
                            "min_mhz": min_mhz,
                            "max_mhz": max_mhz,
                            "unit": unit,
                            "band_label": label,
                            "raw_lines": list(lines[1:]),
                            "rule_part_lines": list(rp_lines),
                            "page": current_page,
                            "table_idx": ti,
                        }
                        nonfed_blocks.append(blk_nf)
                        active_nonfed = blk_nf
                    elif active_nonfed is not None:
                        active_nonfed["raw_lines"].extend(lines)
                        active_nonfed["rule_part_lines"].extend(rp_lines)
                elif rp_lines and active_nonfed is not None:
                    active_nonfed["rule_part_lines"].extend(rp_lines)

    # Finalize structured allocations on every block
    results: list[dict] = []
    for blk in fed_blocks + nonfed_blocks:
        allocs, fns = _parse_service_lines(blk["raw_lines"])
        all_fns = list(fns)
        for a in allocs:
            for fn in a["footnotes"]:
                if fn not in all_fns:
                    all_fns.append(fn)
        results.append({
            "table": blk["table"],
            "shared_us_cell": blk["shared_us_cell"],
            "band_label": blk["band_label"],
            "min_mhz": blk["min_mhz"],
            "max_mhz": blk["max_mhz"],
            "unit": blk["unit"],
            "allocations": allocs,
            "footnotes": all_fns,
            "fcc_rule_parts": _parse_rule_parts(blk["rule_part_lines"]),
            "page": blk["page"],
            "table_idx": blk["table_idx"],
        })

    results.sort(key=lambda r: (r["min_mhz"] if r["min_mhz"] is not None else 1e12, r["table"]))
    return results


FR_CITE_RE = re.compile(r"\b(\d{2})\s+(?:Fed\.\s*Reg\.|FR)\s+(\d{3,6})\b")
FCC_DOC_RE = re.compile(r"\b((?:FCC|DA)[-\s]\d{2}-\d+[A-Z0-9]*)\b")
CLASSIC_ENTRY_RE = re.compile(r"^\(\d+\)\s*(?P<title>.+?)(?::\s*Word\s*\|\s*Acrobat.*)?$")
EDITION_HDR_RE = re.compile(r"^[A-Z]\.\s+Amendments to the\b|^[IVX]+\s+Amendments to the\b")


def parse_fahf_docx(docx_path: Path) -> list[dict]:
    """Parse FCC Allocation History File (fahf.docx) across both modern & classic eras."""
    with zipfile.ZipFile(docx_path) as z:
        root = ET.fromstring(z.read("word/document.xml"))

    paras = []
    for p in root.findall(".//w:p", NS):
        txt = " ".join("".join(p.itertext()).split())
        if txt:
            paras.append(txt)

    FIELD_MAP = {
        "Full Title:": "full_title",
        "Bureau(s):": "bureaus",
        "Released:": "released_date",
        "Adopted Date:": "adopted_date",
        "Docket/RM:": "docket_raw",
        "DA/FCC #:": "fcc_doc_number",
        "Document Citation:": "fr_citation",
        "Document Number:": "fr_document_number",
        "Publication Date:": "publication_date",
        "Federal Register Citation:": "fr_citation_full",
    }

    records: list[dict] = []
    # Find end of Table of Contents: first body "Full Title:" or first "Amendments to the" after TOC
    body_start = 0
    for idx, txt in enumerate(paras):
        if txt.startswith("Full Title:"):
            body_start = max(0, idx - 3)
            break

    cur: dict | None = None
    cur_mode: str | None = None  # "modern" or "classic"
    current_edition: str | None = None

    def flush_cur() -> None:
        nonlocal cur
        if not cur:
            return
        if cur_mode == "classic":
            blob = " ".join(cur.pop("_lines", []))
            cur["summary"] = blob[:1500] or None
            cur["dockets"] = sorted(set(DOCKET_NUM_RE.findall(blob)))
            fcc_hits = FCC_DOC_RE.findall(blob)
            if fcc_hits and not cur["fcc_doc_number"]:
                cur["fcc_doc_number"] = fcc_hits[0].replace(" ", "-")
            fr_hits = FR_CITE_RE.findall(blob)
            if fr_hits and not cur["fr_citation"]:
                cur["fr_citation"] = f"{fr_hits[0][0]} FR {fr_hits[0][1]}"
            cur["footnotes_mentioned"] = sorted(set(FOOTNOTE_TOKEN_RE.findall(blob)))
        else:
            blob = (cur.get("summary") or "") + " " + (cur.get("full_title") or "")
            cur["footnotes_mentioned"] = sorted(set(FOOTNOTE_TOKEN_RE.findall(blob)))
        if cur.get("full_title") or cur.get("fr_document_number") or cur.get("fr_citation"):
            records.append(cur)
        cur = None

    for i in range(body_start, len(paras)):
        txt = paras[i]

        if EDITION_HDR_RE.match(txt):
            flush_cur()
            current_edition = txt
            cur_mode = None
            continue

        # Modern metadata block
        if txt.startswith("Full Title:"):
            flush_cur()
            cur_mode = "modern"
            summary_lines = []
            for back in range(max(body_start, i - 3), i):
                prev = paras[back]
                if not any(prev.startswith(k) for k in FIELD_MAP) and not EDITION_HDR_RE.match(prev):
                    summary_lines.append(prev)
            cur = {
                "era": "modern",
                "edition": current_edition,
                "full_title": txt[len("Full Title:"):].strip(),
                "summary": " ".join(summary_lines)[:1500] or None,
                "bureaus": None,
                "released_date": None,
                "adopted_date": None,
                "docket_raw": None,
                "dockets": [],
                "fcc_doc_number": None,
                "fr_citation": None,
                "fr_document_number": None,
                "publication_date": None,
            }
            continue

        # Modern field lines
        if cur_mode == "modern" and cur is not None:
            matched = False
            for prefix, key in FIELD_MAP.items():
                if txt.startswith(prefix):
                    val = txt[len(prefix):].strip()
                    if key == "fr_citation_full":
                        if not cur["fr_citation"]:
                            cur["fr_citation"] = val
                    else:
                        cur[key] = val or None
                    if key == "docket_raw" and val:
                        cur["dockets"] = sorted(set(DOCKET_NUM_RE.findall(val)))
                    matched = True
                    break
            if matched:
                continue

        # Classic numbered entry: "(1) 3.5 GHz Band R&O...: Word | Acrobat"
        cm = CLASSIC_ENTRY_RE.match(txt)
        if cm and ("Word" in txt or "Acrobat" in txt or len(cm.group("title")) >= 8):
            flush_cur()
            cur_mode = "classic"
            cur = {
                "era": "classic",
                "edition": current_edition,
                "full_title": cm.group("title").strip(),
                "summary": None,
                "bureaus": None,
                "released_date": None,
                "adopted_date": None,
                "docket_raw": None,
                "dockets": [],
                "fcc_doc_number": None,
                "fr_citation": None,
                "fr_document_number": None,
                "publication_date": None,
                "_lines": [],
            }
            continue

        if cur_mode == "classic" and cur is not None:
            cur["_lines"].append(txt)

    flush_cur()

    deduped = []
    seen = set()
    for r in records:
        k = (r.get("fr_document_number"), r.get("fr_citation"), r.get("full_title"))
        if k not in seen:
            seen.add(k)
            deduped.append(r)
    return deduped


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--in-dir",
        type=Path,
        default=config.RAW_ROOT / "allocations",
        help="Directory containing fcctable.docx and fahf.docx",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=config.RAW_ROOT / "allocations" / "parsed",
        help="Output directory for parsed JSONL files",
    )
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    fcctable = args.in_dir / "fcctable.docx"
    if fcctable.exists():
        slices = parse_fcctable_docx(fcctable)
        out_f = args.out_dir / "us_allocations_2_106.jsonl"
        with out_f.open("w", encoding="utf-8") as fh:
            for s in slices:
                fh.write(json.dumps(s, ensure_ascii=False) + "\n")
        fed_n = sum(1 for s in slices if s["table"] == "federal")
        nf_n = sum(1 for s in slices if s["table"] == "non_federal")
        print(f"fcctable.docx -> {len(slices)} US band slices ({fed_n} federal, {nf_n} non_federal) -> {out_f}")

        # Quick spot-check of 470-608 MHz UHF TV band
        print("\n=== Spot-check: 470-698 MHz (Non-Federal) ===")
        for s in slices:
            if s["table"] == "non_federal" and s["min_mhz"] is not None and 470 <= s["min_mhz"] < 698:
                svcs = [f"{a['service']}({a['status'][0].upper()})" for a in s["allocations"]]
                parts = [f"{p['part']}{p['subpart'] or ''}" for p in s["fcc_rule_parts"]]
                print(f"  {s['band_label']:18s} | svcs={svcs} | fns={s['footnotes']} | parts={parts}")

    fahf = args.in_dir / "fahf.docx"
    if fahf.exists():
        hist = parse_fahf_docx(fahf)
        out_h = args.out_dir / "allocation_history.jsonl"
        with out_h.open("w", encoding="utf-8") as fh:
            for r in hist:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        with_fr = sum(1 for r in hist if r.get("fr_document_number"))
        print(f"\nfahf.docx -> {len(hist)} amendment records ({with_fr} with FR document_number) -> {out_h}")


if __name__ == "__main__":
    main()
