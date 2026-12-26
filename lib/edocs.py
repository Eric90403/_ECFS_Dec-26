"""Deterministic FCC EDOCS / Bureau RSS / Daily Digest parser & normalizer (D91, Issue #16).

Pure, offline, stdlib-only module shared across:
  - `fetch/fetch_edocs.py`
  - `load/load_edocs.py`
  - `load/research_api.py`
  - `tools/validate_graph.py`

Principles preserved:
  - Zero network calls.
  - Explicit primary-source docket extraction only (`(Dkt No ...)` or EDOCS `Docket/RM:`).
    Never fabricate Proceeding dockets from ULS file numbers or free-text titles.
  - Deterministic doc_number normalization (`DA-YY-NNN`, `FCC-YY-NN`, `DOC-NNNNNN`).
  - Certified W6 `fcc_doc_type` vocabulary (`taxonomy/fr_doc_types.yaml`).
"""
from __future__ import annotations

import hashlib
import html as html_lib
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

# Canonical W23 document number format
EDOCS_DOC_NUMBER_RE = re.compile(r"^(DA|FCC|DOC)-(\d{2}-\d+|\d+)$")
FILE_NUMBER_10_RE = re.compile(r"^\d{10}$")
DOCKET_TOKEN_RE = re.compile(r"\b(\d{2}-\d{1,4})\b")
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Priority RSS bureaus (polled in --daily)
EDOCS_BUREAUS_DEFAULT: tuple[str, ...] = (
    "WTB", "SB", "OET", "AU", "MB", "EB", "PSHSB",
)
PRIORITY_BUREAUS: frozenset[str] = frozenset(EDOCS_BUREAUS_DEFAULT)
RADAR_PRIORITY_BUREAUS: tuple[str, ...] = ("WTB", "SB", "OET", "AU")

# Substantive W6 fcc_doc_type codes (aligned with load_agency_signals.py & radar_digest.py)
SUBSTANTIVE_FCC_TYPES: frozenset[str] = frozenset({
    "R&O", "NPRM", "FNPRM", "NOI", "MO&O / Recon", "PN",
})

# Canonical EDOCS bureau code -> (Neo4j Bureau.code, display name, canonical edocs_bureau_code)
EDOCS_BUREAU_MAP: dict[str, tuple[str, str, str]] = {
    "WTB": ("WTB", "Wireless Telecommunications Bureau", "WTB"),
    "WT": ("WTB", "Wireless Telecommunications Bureau", "WTB"),
    "SB": ("SB", "Space Bureau", "SB"),
    "OET": ("OET", "Office of Engineering & Technology", "OET"),
    "ET": ("OET", "Office of Engineering & Technology", "OET"),
    "AU": ("AU", "Auctions", "AU"),
    "MB": ("MB", "Media Bureau", "MB"),
    "EB": ("EB", "Enforcement Bureau", "EB"),
    "PSHSB": ("PSHSB", "Public Safety & Homeland Security Bureau", "PSHSB"),
    "PS": ("PSHSB", "Public Safety & Homeland Security Bureau", "PSHSB"),
    "OEA": ("OEA", "Office of Economics And Analytics", "OEA"),
    "OIA": ("OIA", "Office of International Affairs", "OIA"),
    "WCB": ("WC", "Wireline Competition Bureau", "WCB"),
    "WC": ("WC", "Wireline Competition Bureau", "WCB"),
    "CGB": ("CGB", "Consumer and Governmental Affairs Bureau", "CGB"),
    "CG": ("CGB", "Consumer and Governmental Affairs Bureau", "CGB"),
    "OGC": ("GC", "Office of General Counsel", "OGC"),
    "GC": ("GC", "Office of General Counsel", "OGC"),
    "OMD": ("OMD", "Office of Managing Director", "OMD"),
    "MD": ("OMD", "Office of Managing Director", "OMD"),
    "OMR": ("MR", "Office of Media Relations", "OMR"),
    "MR": ("MR", "Office of Media Relations", "OMR"),
    "OCBO": ("CB", "Office of Communications Business Opportunities", "OCBO"),
    "CB": ("CB", "Office of Communications Business Opportunities", "OCBO"),
    "OLA": ("OL", "Office of Legislative Affairs", "OLA"),
    "OL": ("OL", "Office of Legislative Affairs", "OLA"),
    "IB": ("IB", "International Bureau", "IB"),
    "FCC": ("FCC", "Federal Communications Commission", "FCC"),
    "OS": ("OS", "Office of the Secretary", "OS"),
    "OIG": ("OIG", "Office of Inspector General", "OIG"),
    "OALJ": ("OALJ", "Office of Administrative Law Judges", "OALJ"),
    "OWD": ("OWD", "Office of Workplace Diversity", "OWD"),
    "OCR": ("OCR", "Office of Civil Rights", "OCR"),
    "OSP": ("OSP", "Office of Strategic Planning and Policy Analysis", "OSP"),
}

# Commissioner office codes sometimes paired with OMR in Daily Digest (e.g. "OMR OCAG", "OMR OCHBC")
COMMISSIONER_OFFICE_RE = re.compile(r"^OC[A-Z]{2,4}$")

# Display names used on fcc.gov/edocs/search-results and /edoc/<guid> HTML pages
EDOCS_DISPLAY_TO_CODE: dict[str, str] = {
    "wireless telecommunications": "WTB",
    "wireless telecommunications bureau": "WTB",
    "space": "SB",
    "space bureau": "SB",
    "engineering & technology": "OET",
    "engineering and technology": "OET",
    "office of engineering & technology": "OET",
    "office of engineering and technology": "OET",
    "auctions": "AU",
    "media": "MB",
    "media bureau": "MB",
    "enforcement": "EB",
    "enforcement bureau": "EB",
    "public safety & homeland security": "PSHSB",
    "public safety and homeland security": "PSHSB",
    "public safety & homeland security bureau": "PSHSB",
    "public safety and homeland security bureau": "PSHSB",
    "economics and analytics": "OEA",
    "economics & analytics": "OEA",
    "office of economics and analytics": "OEA",
    "international affairs": "OIA",
    "office of international affairs": "OIA",
    "wireline competition": "WCB",
    "wireline competition bureau": "WCB",
    "consumer and governmental affairs": "CGB",
    "consumer & governmental affairs": "CGB",
    "consumer and governmental affairs bureau": "CGB",
    "general counsel": "OGC",
    "office of general counsel": "OGC",
    "managing director": "OMD",
    "office of managing director": "OMD",
    "media relations": "OMR",
    "office of media relations": "OMR",
    "communications business opportunities": "OCBO",
    "office of communications business opportunities": "OCBO",
    "legislative affairs": "OLA",
    "office of legislative affairs": "OLA",
    "international": "IB",
    "international bureau": "IB",
    "secretary": "OS",
    "office of the secretary": "OS",
    "inspector general": "OIG",
    "office of inspector general": "OIG",
    "administrative law judges": "OALJ",
    "office of administrative law judges": "OALJ",
    "workplace diversity": "OWD",
    "office of workplace diversity": "OWD",
    "civil rights": "OCR",
    "federal communications commission": "FCC",
    "commission": "FCC",
}

# Known WTB / PSHSB Transaction & Application Action PN purpose codes
WTB_PN_PURPOSE_CODES = (
    "AA", "AL", "AM", "AU", "DE", "DU", "LC", "LE", "LN", "LT", "MD", "NE", "RM", "RO", "TC", "WD",
)
WTB_PN_ROW_RE = re.compile(
    r"^\s+(?:" + "|".join(WTB_PN_PURPOSE_CODES) + r")\s+(\d{10})\b",
    re.M,
)
HEADER_FILE_NO_RE = re.compile(
    r"(?:ULS\s+)?File\s+Nos?\.?\s*:?\s*([0-9][0-9,\s;/&and-]{8,160})",
    re.I,
)
SECTION_BREAK_RE = re.compile(
    r"^\s*(?:II\.\s*BACKGROUND|III\.\s*DISCUSSION|2\.\s+[A-Z])",
    re.M,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_doc_number(raw: str | None) -> str | None:
    """Normalize FCC/DA/DOC document numbers to canonical W23 form.

    Examples:
      'DA 25-535'         -> 'DA-25-535'
      'da-25-535A1.pdf'   -> 'DA-25-535'
      'FCC 26-96'         -> 'FCC-26-96'
      'DOC-412634A1.txt'  -> 'DOC-412634'
      'FCC-25-20A2.docx'  -> 'FCC-25-20'
    """
    if not raw:
        return None
    s = raw.strip()
    # If given a URL or path, isolate basename first
    if "/" in s:
        s = s.rsplit("/", 1)[-1]
    # Strip attachment suffix like A1.txt, A2.pdf, A1
    s = re.sub(r"A\d+(?:\.[A-Za-z0-9]+)?$", "", s, flags=re.I)
    s = re.sub(r"\.[A-Za-z0-9]+$", "", s)
    s = re.sub(r"\s+", "-", s.strip().upper())
    # Handle "DA-NO.-25-535" or "FCC-NO.-26-96"
    s = re.sub(r"^(DA|FCC)-NO\.?-?", r"\1-", s)
    s = re.sub(r"-+", "-", s)
    if EDOCS_DOC_NUMBER_RE.fullmatch(s):
        return s
    return None


def edocs_id_from_doc_number(doc_number: str | None) -> str | None:
    norm = normalize_doc_number(doc_number)
    if norm and norm.startswith("DOC-"):
        return norm.split("-", 1)[1]
    return None


def document_key_for(doc_number: str | None, edocs_id: str | None = None) -> str:
    """Canonical Document.document_key per DATA_MODEL.md D27 & Issue #16."""
    norm = normalize_doc_number(doc_number)
    if norm:
        if norm.startswith(("DA-", "FCC-")):
            return f"fcc:{norm}"
        if norm.startswith("DOC-"):
            return f"edocs:{norm.split('-', 1)[1]}"
    if edocs_id and str(edocs_id).strip().isdigit():
        return f"edocs:{str(edocs_id).strip()}"
    raise ValueError(f"Cannot derive document_key from doc_number={doc_number!r}, edocs_id={edocs_id!r}")


def normalize_bureau_code(raw: str | None) -> str | None:
    """Map an EDOCS bureau code or HTML display name to canonical EDOCS bureau code."""
    if not raw:
        return None
    cleaned = re.sub(r"\s+", " ", html_lib.unescape(raw)).strip().rstrip(".")
    if not cleaned:
        return None
    up = cleaned.upper()
    if up in EDOCS_BUREAU_MAP:
        return EDOCS_BUREAU_MAP[up][2]
    low = cleaned.lower()
    if low in EDOCS_DISPLAY_TO_CODE:
        return EDOCS_DISPLAY_TO_CODE[low]
    # Strip trailing "Bureau" / leading "Office of "
    low2 = re.sub(r"^office of (?:the )?", "", low)
    low2 = re.sub(r"\s+bureau$", "", low2).strip()
    if low2 in EDOCS_DISPLAY_TO_CODE:
        return EDOCS_DISPLAY_TO_CODE[low2]
    if COMMISSIONER_OFFICE_RE.fullmatch(up):
        return None  # Commissioner office tag (paired with OMR); not a separate Bureau
    return None


def bureau_neo4j_spec(edocs_code: str) -> tuple[str, str, str]:
    """Return (neo4j_code, bureau_name, edocs_bureau_code) for a canonical EDOCS bureau code."""
    up = edocs_code.strip().upper()
    if up in EDOCS_BUREAU_MAP:
        return EDOCS_BUREAU_MAP[up]
    return (up, up, up)


def map_edocs_doc_type(
    doc_type_raw: str | None,
    *,
    title: str = "",
    section: str = "",
) -> tuple[str, str, str]:
    """Map raw EDOCS doc_type to certified W6 `fcc_doc_type` vocabulary.

    Returns `(fcc_doc_type, fcc_doc_type_id, fcc_doc_type_rule)`.
    Never overwrites raw `doc_type`.
    """
    raw = (doc_type_raw or "").strip()
    rl = raw.lower()
    tl = (title or "").lower()
    sl = (section or "").lower()

    if any(k in rl for k in ("errat", "correct")) or re.search(r"\berrat(?:um|a)\b", tl):
        return ("Correction", "fcc-correction", "edocs-correction")
    if any(k in rl for k in ("sunshine",)) or any(
        k in tl for k in ("sunshine act", "open commission meeting", "open meeting", "advisory committee")
    ):
        return ("Sunshine", "fcc-sunshine", "edocs-sunshine")
    if any(k in rl for k in ("mo&o", "memorandum opinion", "reconsideration", "recon")):
        return ("MO&O / Recon", "fcc-moo-recon", "edocs-moo-recon")
    if "fnprm" in rl or "further notice of proposed" in rl or "further notice of proposed" in tl:
        return ("FNPRM", "fcc-fnprm", "edocs-fnprm")
    if "nprm" in rl or "notice of proposed rulemaking" in rl:
        return ("NPRM", "fcc-nprm", "edocs-nprm")
    if rl in ("noi", "notice of inquiry") or "notice of inquiry" in rl:
        return ("NOI", "fcc-noi", "edocs-noi")
    if any(k in rl for k in ("statement", "speech", "news release", "press release")) or sl in (
        "statement", "statements", "speeches", "news releases",
    ):
        return ("Admin Notice", "fcc-admin-notice", "edocs-comm")
    if (
        "public notice" in rl
        or rl in ("pn", "pub notice")
        or sl == "public notices"
    ):
        if "ex parte presentations" in tl or "information collection" in tl or "paperwork reduction" in tl:
            return ("Admin Notice", "fcc-admin-notice", "edocs-pn-admin")
        return ("PN", "fcc-pn", "edocs-pn")
    if any(
        k in rl
        for k in (
            "r&o",
            "report and order",
            "order",
            "forfeiture",
            "consent decree",
            "nal",
            "notice of apparent liability",
            "declaratory ruling",
            "decision",
            "niprb",
            "citation",
            "letter",
            "ruling",
        )
    ) or sl == "texts":
        return ("R&O", "fcc-ro", "edocs-order")
    return ("Admin Notice", "fcc-admin-notice", "edocs-fallback")


def is_substantive_edocs_record(rec: dict[str, Any]) -> bool:
    """True when an EDOCS record warrants automatic `.txt` download in `--daily` / digest backfill."""
    doc_num = normalize_doc_number(rec.get("doc_number"))
    bureaus = set(rec.get("bureaus") or [])
    title_up = (rec.get("title") or "").upper()
    section_up = (rec.get("section") or "").upper()
    fcc_type = rec.get("fcc_doc_type") or map_edocs_doc_type(
        rec.get("doc_type_raw"), title=rec.get("title") or "", section=section_up
    )[0]

    # Skip pure non-binding comms / ex parte lists
    if section_up in ("STATEMENT", "STATEMENTS", "SPEECHES", "NEWS RELEASES"):
        return False
    if "EX PARTE PRESENTATIONS" in title_up:
        return False

    # Any DA- or FCC- numbered substantive item in priority bureaus (or any bureau if TEXTS)
    if doc_num and doc_num.startswith(("DA-", "FCC-")):
        if section_up == "TEXTS" or (bureaus & PRIORITY_BUREAUS) or fcc_type in SUBSTANTIVE_FCC_TYPES:
            return True

    # Any TEXTS item (e.g. EB NIPRB DOC-*) in priority bureaus
    if section_up == "TEXTS" and (bureaus & PRIORITY_BUREAUS):
        return True

    # WTB / PSHSB Assignment / Transfer of Control / Lease Action PNs (e.g. Report No. 19674 / DOC-412634)
    if ("WTB" in bureaus or "PSHSB" in bureaus) and (
        ("ASSIGNMENT OF LICENSE" in title_up or "TRANSFER OF CONTROL" in title_up)
        and "ACTION" in title_up
        and "ACCEPTED FOR" not in title_up
    ):
        return True

    return False


def should_fetch_pdf(rec: dict[str, Any], *, force_pdf: bool = False) -> bool:
    """True when `.pdf` should also be archived alongside `.txt`."""
    if force_pdf:
        return True
    fcc_type = rec.get("fcc_doc_type") or map_edocs_doc_type(
        rec.get("doc_type_raw"), title=rec.get("title") or "", section=rec.get("section") or ""
    )[0]
    return fcc_type in ("R&O", "MO&O / Recon", "NPRM", "FNPRM", "NOI")


def _parse_month_day_year(text: str) -> str | None:
    """Parse 'June 23, 2025' or 'JUNE 20, 2025' -> '2025-06-23'."""
    cleaned = re.sub(r"\s+", " ", text).strip().rstrip(",.:;")
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def is_valid_daily_digest_html(html: str) -> bool:
    """Reject FCC's HTTP-200 Drupal 'Page Not Found' shell returned on holidays/weekends."""
    if not html or len(html) < 200:
        return False
    if "<title>Page Not Found" in html or "<span>Page Not Found</span>" in html:
        return False
    return (
        "<strong>Daily Digest</strong>" in html
        or "THE FOLLOWING ITEMS ARE" in html
        or "docs.fcc.gov/public/attachments/" in html
    )


def parse_rss_xml(xml_data: bytes | str, *, bureau_hint: str | None = None) -> list[dict[str, Any]]:
    """Parse `api2.fcc.gov/api/exp/v1.0.0/edocspublic/rss` XML into deterministic records."""
    if isinstance(xml_data, bytes):
        xml_text = xml_data.decode("utf-8", errors="replace")
    else:
        xml_text = xml_data
    root = ET.fromstring(xml_text.strip())
    channel = root.find("channel")
    if channel is None:
        return []
    pub_date = (channel.findtext("pubDate") or "").strip() or None
    norm_bureau = normalize_bureau_code(bureau_hint) if bureau_hint else None
    items: list[dict[str, Any]] = []
    for item in channel.findall("item"):
        guid = (item.findtext("guid") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not guid and link:
            m = re.search(r"/edoc/(\d+)", link)
            if m:
                guid = m.group(1)
        raw_title = re.sub(r"\s+", " ", (item.findtext("title") or "")).strip()
        raw_desc = re.sub(r"\s+", " ", (item.findtext("description") or "")).strip()
        # FCC RSS splits long titles into <title> + <description>; '.' means empty description
        if raw_desc and raw_desc != ".":
            full_title = f"{raw_title} {raw_desc}".strip()
        else:
            full_title = raw_title
        items.append({
            "edocs_id": guid or None,
            "title": full_title,
            "link": link or (f"https://www.fcc.gov/edoc/{guid}" if guid else None),
            "bureaus": [norm_bureau] if norm_bureau else [],
            "rss_pub_date": pub_date,
        })
    return items


class _DailyDigestHTMLParser(HTMLParser):
    """Extract ordered stream of header strongs, <center> banners, and <p> items + links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_head_table = False
        self.in_strong = False
        self.in_center = False
        self.in_p = False
        self.in_a = False
        self.in_script = False
        self.strong_buf: list[str] = []
        self.center_buf: list[str] = []
        self.p_buf: list[str] = []
        self.p_links: list[str] = []
        self.cur_href: str | None = None

        self.header_strongs: list[str] = []
        self.events: list[tuple[str, Any]] = []  # ('center', text) | ('p', (text, links))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = dict(attrs)
        if t == "script":
            self.in_script = True
        elif t == "table":
            self.in_head_table = True
        elif t == "strong" and self.in_head_table:
            self.in_strong = True
            self.strong_buf = []
        elif t == "center":
            self.in_center = True
            self.center_buf = []
        elif t == "p":
            if self.in_p:
                self._flush_p()
            self.in_p = True
            self.p_buf = []
            self.p_links = []
        elif t == "a" and self.in_p:
            self.in_a = True
            self.cur_href = attr_map.get("href")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script":
            self.in_script = False
        elif t == "table":
            self.in_head_table = False
        elif t == "strong" and self.in_strong:
            self.in_strong = False
            txt = re.sub(r"\s+", " ", "".join(self.strong_buf)).strip()
            if txt:
                self.header_strongs.append(txt)
        elif t == "center" and self.in_center:
            self.in_center = False
            txt = re.sub(r"\s+", " ", "".join(self.center_buf)).strip()
            if txt:
                self.events.append(("center", txt))
        elif t == "a" and self.in_a:
            self.in_a = False
            if self.cur_href:
                self.p_links.append(self.cur_href.strip())
            self.cur_href = None
        elif t == "p" and self.in_p:
            self._flush_p()

    def _flush_p(self) -> None:
        self.in_p = False
        txt = re.sub(r"\s+", " ", "".join(self.p_buf)).strip()
        if txt or self.p_links:
            self.events.append(("p", (txt, list(self.p_links))))
        self.p_buf = []
        self.p_links = []

    def handle_data(self, data: str) -> None:
        if self.in_script:
            return
        if self.in_strong:
            self.strong_buf.append(data)
        if self.in_center:
            self.center_buf.append(data)
        if self.in_p and not self.in_a:
            self.p_buf.append(data)


def _pick_primary_attachment_urls(links: list[str]) -> tuple[str | None, str | None, str | None]:
    """Select primary (A1 preferred) pdf, txt, docx URLs from docs.fcc.gov attachment links."""
    att_links = [u for u in links if "docs.fcc.gov/public/attachments/" in u]

    def _pick(ext: str) -> str | None:
        cands = [u for u in att_links if u.lower().endswith(f".{ext}")]
        if not cands:
            return None
        # Prefer A1, then A2, etc.
        def _rank(u: str) -> tuple[int, str]:
            m = re.search(r"A(\d+)\.[A-Za-z0-9]+$", u, re.I)
            return (int(m.group(1)) if m else 999, u)

        cands.sort(key=_rank)
        return cands[0]

    return _pick("pdf"), _pick("txt"), _pick("docx")


def _extract_bureaus_from_digest_text(text: str) -> tuple[list[str], str]:
    """Extract period-delimited bureau code tokens from a Daily Digest paragraph.

    Returns `(canonical_edocs_codes, text_with_bureau_segment_removed)`.
    """
    # Split on '. ' or '.' boundaries while preserving positions
    # Look for a segment like ". WTB." or ". WTB PSHSB." or ". OMR OCAG."
    bureaus: list[str] = []
    # Match dot-bounded standalone uppercase code groups
    for m in re.finditer(r"(?:^|\.\s+)([A-Z]{2,6}(?:\s+[A-Z]{2,6})*)\s*\.(?=\s|$)", text):
        tokens = m.group(1).split()
        # Reject single-word prose titles like "ACTIONS", "PLEADINGS", "APPLICATIONS"
        if all(
            (tok in EDOCS_BUREAU_MAP or COMMISSIONER_OFFICE_RE.fullmatch(tok))
            for tok in tokens
        ):
            matched_codes: list[str] = []
            for tok in tokens:
                c = normalize_bureau_code(tok)
                if c and c not in matched_codes:
                    matched_codes.append(c)
            if matched_codes:
                bureaus = matched_codes
                # Remove this exact bureau segment while keeping sentence boundary
                cleaned = (text[: m.start()] + ". " + text[m.end() :]).strip()
                return bureaus, re.sub(r"\s+", " ", cleaned)
    return bureaus, text


def extract_digest_date(html: str) -> str | None:
    """Extract the ISO YYYY-MM-DD date from a Daily Digest HTML header."""
    parser = _DailyDigestHTMLParser()
    parser.feed(html)
    for s in parser.header_strongs:
        dt = _parse_month_day_year(s)
        if dt:
            return dt
    return None


def parse_daily_digest_html(
    html: str,
    *,
    digest_date_hint: str | None = None,
) -> list[dict[str, Any]]:
    """Deterministically parse an FCC Daily Digest HTML page (including Addenda)."""
    if not is_valid_daily_digest_html(html):
        return []
    parser = _DailyDigestHTMLParser()
    parser.feed(html)

    digest_date: str | None = None
    for s in parser.header_strongs:
        dt = _parse_month_day_year(s)
        if dt:
            digest_date = dt
            break
    if not digest_date:
        digest_date = digest_date_hint

    block = "main"
    block_released_date = digest_date
    section = ""
    records: list[dict[str, Any]] = []

    for kind, payload in parser.events:
        if kind == "center":
            up = payload.upper()
            if set(up) <= {"*", "-", " "}:
                continue
            if "THE FOLLOWING ITEMS ARE DATED AND RELEASED TODAY" in up:
                block = "main"
                block_released_date = digest_date
                continue
            m_add = re.search(r"ADDENDA:.*RELEASED\s+([A-Z]+\s+\d{1,2},\s+\d{4})", up)
            if m_add:
                block = "addenda"
                block_released_date = _parse_month_day_year(m_add.group(1)) or digest_date
                continue
            if up.startswith("ADDENDA"):
                block = "addenda"
                continue
            # Section banner (PUBLIC NOTICES, TEXTS, STATEMENT, SPEECHES, NEWS RELEASES, ...)
            if len(up) <= 40 and re.fullmatch(r"[A-Z0-9\s&/-]+", up):
                section = up.strip()
            continue

        # kind == "p"
        raw_text, links = payload
        pdf_url, txt_url, docx_url = _pick_primary_attachment_urls(links)
        if not (pdf_url or txt_url or docx_url):
            continue

        text = re.sub(r"\s+", " ", raw_text).strip()

        # 1. Explicit Report No
        report_number: str | None = None
        m_rep = re.match(r"^Report No:\s*(?:REPORT NO\.\s*)?([A-Za-z0-9-]+)\.\s*", text, re.I)
        if m_rep:
            report_number = m_rep.group(1).strip()
            text = text[m_rep.end() :].strip()

        # 2. Explicit Released date
        released_date: str | None = None
        m_rel = re.search(r"\bReleased:\s*(\d{4}-\d{2}-\d{2})\.?\s*", text)
        if m_rel:
            released_date = m_rel.group(1)
            text = (text[: m_rel.start()] + " " + text[m_rel.end() :]).strip()
        if not released_date:
            released_date = block_released_date or digest_date

        # 3. Explicit (DA No. ...) / (FCC No. ...)
        doc_number: str | None = None
        m_da = re.search(r"\(\s*(DA|FCC)\s+No\.?\s*([0-9]{2}-[0-9]+)\s*\)\.?", text, re.I)
        if m_da:
            doc_number = normalize_doc_number(f"{m_da.group(1)}-{m_da.group(2)}")
            text = (text[: m_da.start()] + ". " + text[m_da.end() :]).strip()

        # Fallback doc_number from primary attachment URL
        if not doc_number:
            for cand_url in (txt_url, pdf_url, docx_url):
                dn = normalize_doc_number(cand_url)
                if dn:
                    doc_number = dn
                    break

        if not doc_number:
            continue

        edocs_id = edocs_id_from_doc_number(doc_number)

        # 4. Explicit (Dkt No ...) tokens ONLY (Principle 6)
        dockets: list[str] = []
        for m_dkt in re.finditer(r"\(\s*Dkt\s+Nos?\.?\s+([^)]+)\)\.?", text, re.I):
            for tok in DOCKET_TOKEN_RE.findall(m_dkt.group(1)):
                if tok not in dockets:
                    dockets.append(tok)
        text = re.sub(r"\(\s*Dkt\s+Nos?\.?\s+[^)]+\)\.?", ". ", text, flags=re.I)

        # 5. Adopted date & doc_type_raw
        adopted_date: str | None = None
        doc_type_raw: str | None = None
        m_ad = re.search(r"\bAdopted:\s*(\d{4}-\d{2}-\d{2})\s+by\s+([^.()]+?)\.", text, re.I)
        if m_ad:
            adopted_date = m_ad.group(1)
            doc_type_raw = re.sub(r"\s+", " ", m_ad.group(2)).strip()
            text = (text[: m_ad.start()] + ". " + text[m_ad.end() :]).strip()
        else:
            m_by = re.search(r"(?:^|\.\s+)by\s+([A-Za-z0-9&/\s-]{2,40}?)\.", text)
            if m_by:
                doc_type_raw = re.sub(r"\s+", " ", m_by.group(1)).strip()
                text = (text[: m_by.start()] + ". " + text[m_by.end() :]).strip()

        if not doc_type_raw:
            if section == "PUBLIC NOTICES":
                doc_type_raw = "Public Notice"
            elif section in ("SPEECHES",):
                doc_type_raw = "Speech"
            elif section in ("STATEMENT", "STATEMENTS"):
                doc_type_raw = "Statement"
            elif section == "NEWS RELEASES":
                doc_type_raw = "News Release"
            else:
                doc_type_raw = "Order"

        # 6. Strip Contact / News Media Contact / Action by / Comments Due metadata
        #    (preserve bureau tokens first!)
        text = re.sub(r"\.{2,}", ".", re.sub(r"\s+", " ", text)).strip()
        bureaus, text_wo_bureaus = _extract_bureaus_from_digest_text(text)

        # Remove trailing metadata fields for clean title/synopsis
        clean_body = re.sub(r"\bNews Media Contact:[^.]*(?:\.[^.]*@[^.]*\.[a-z]+)?\.?", " ", text_wo_bureaus, flags=re.I)
        clean_body = re.sub(r"\bContact:.*$", "", clean_body, flags=re.I)
        clean_body = re.sub(r"\bAction by:[^.]*\.", " ", clean_body, flags=re.I)
        clean_body = re.sub(r"\bComments Due:\s*\d{4}-\d{2}-\d{2}\.?", " ", clean_body, flags=re.I)
        clean_body = re.sub(r"\bReply Comments Due:\s*\d{4}-\d{2}-\d{2}\.?", " ", clean_body, flags=re.I)
        clean_body = re.sub(r"\s+\.\s*", ". ", clean_body)
        clean_body = re.sub(r"\.{2,}", ".", clean_body)
        clean_body = re.sub(r"\s+", " ", clean_body).strip(" .")

        # Split uppercase title and optional mixed-case synopsis
        title = clean_body
        synopsis: str | None = None
        if ". " in clean_body:
            first, rest = clean_body.split(". ", 1)
            first_clean = first.strip(" .")
            rest_clean = rest.strip(" .")
            # For WTB Transaction PNs where FCC wraps title mid-phrase across ". ":
            # e.g. "...REPORTABLE ELIGIBILITY. Event Applications, And Designated Entity Annual Reports Action"
            if (
                first_clean.endswith(("REPORTABLE ELIGIBILITY", "REPORTABLE", "ACCEPTED FOR", "ACCEPTED"))
                and rest_clean
            ):
                title = f"{first_clean} {rest_clean}".strip()
                synopsis = None
            elif (
                first_clean
                and rest_clean
                and first_clean.upper() == first_clean
                and rest_clean != rest_clean.upper()
            ):
                title = first_clean
                synopsis = rest_clean

        if not bureaus:
            # Fallback: try "Action by:" phrase if no standalone bureau token matched
            m_act = re.search(r"Action by:\s*([^.]+)\.", raw_text, re.I)
            if m_act:
                act = m_act.group(1)
                for disp, code in EDOCS_DISPLAY_TO_CODE.items():
                    if disp in act.lower():
                        bureaus = [code]
                        break
            if not bureaus:
                bureaus = ["FCC"]

        fcc_doc_type, fcc_doc_type_id, fcc_doc_type_rule = map_edocs_doc_type(
            doc_type_raw, title=title, section=section
        )

        records.append({
            "source_kind": "daily_digest",
            "document_key": document_key_for(doc_number, edocs_id),
            "doc_number": doc_number,
            "edocs_id": edocs_id,
            "title": title,
            "synopsis": synopsis,
            "doc_type_raw": doc_type_raw,
            "fcc_doc_type": fcc_doc_type,
            "fcc_doc_type_id": fcc_doc_type_id,
            "fcc_doc_type_rule": fcc_doc_type_rule,
            "section": section,
            "is_addenda": block == "addenda",
            "adopted_date": adopted_date,
            "released_date": released_date,
            "digest_date": digest_date,
            "bureaus": sorted(set(bureaus)),
            "report_number": report_number,
            "dockets": dockets,
            "file_numbers": [],
            "citation": None,
            "pdf_url": pdf_url,
            "txt_url": txt_url,
            "docx_url": docx_url,
            "url": txt_url or pdf_url,
        })

    return records


def _strip_tags(fragment: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html_lib.unescape(txt)).strip()


def _extract_time_iso(fragment: str) -> str | None:
    m = re.search(r'<time[^>]+datetime="(\d{4}-\d{2}-\d{2})', fragment, re.I)
    if m:
        return m.group(1)
    txt = _strip_tags(fragment)
    return _parse_month_day_year(txt)


def parse_edocs_search_html(
    html: str,
    *,
    query_file_number: str | None = None,
) -> list[dict[str, Any]]:
    """Parse `<article class="node edoc edoc--search-result">` cards from EDOCS search HTML."""
    records: list[dict[str, Any]] = []
    for m_art in re.finditer(
        r'<article\s+class="[^"]*edoc--search-result[^"]*"[^>]*>(.*?)</article>',
        html,
        re.S | re.I,
    ):
        art = m_art.group(1)
        # Canonical title link
        short_title = ""
        canonical_url: str | None = None
        m_title_a = re.search(r'<div\s+class="edoc-title".*?<a\s+href="(/document/[^"]+)"[^>]*>(.*?)</a>', art, re.S | re.I)
        if m_title_a:
            canonical_url = "https://www.fcc.gov" + m_title_a.group(1).strip()
            short_title = _strip_tags(m_title_a.group(2))

        # Parse labeled <div class="col-..."><span>Label:</span> ... </div> blocks
        fields: dict[str, str] = {}
        for m_col in re.finditer(
            r'<div\s+class="col-[^"]*">\s*<span>([^<]+):</span>(.*?)</div>\s*(?=<div\s+class="col-|</div>)',
            art,
            re.S | re.I,
        ):
            label = m_col.group(1).strip().lower()
            fields[label] = m_col.group(2)

        full_title = _strip_tags(fields.get("full title", "")) or short_title
        description = _strip_tags(fields.get("description", "")) or None
        doc_type_tags = [_strip_tags(x) for x in re.findall(r"<span>([^<]+)</span>", fields.get("doc type", ""))]
        doc_type_raw = doc_type_tags[0] if doc_type_tags else (_strip_tags(fields.get("doc type", "")) or "Order")

        bureau_tags = [_strip_tags(x) for x in re.findall(r"<span>([^<]+)</span>", fields.get("bureau(s)", ""))]
        bureaus: list[str] = []
        for bt in bureau_tags:
            c = normalize_bureau_code(bt)
            if c and c not in bureaus:
                bureaus.append(c)
        if not bureaus:
            bureaus = ["FCC"]

        released_date = _extract_time_iso(fields.get("released", ""))
        if not released_date:
            m_ed = re.search(r'<div\s+class="edoc-date"[^>]*>(.*?)</div>', art, re.S | re.I)
            if m_ed:
                # e.g. "Friday, June 20, 2025"
                dt_str = re.sub(r"^[A-Za-z]+,\s*", "", _strip_tags(m_ed.group(1)))
                released_date = _parse_month_day_year(dt_str)
        adopted_date = _extract_time_iso(fields.get("adopted date", ""))

        links = re.findall(r'href="(https://docs\.fcc\.gov/public/attachments/[^"]+)"', art, re.I)
        pdf_url, txt_url, docx_url = _pick_primary_attachment_urls(links)

        doc_number = normalize_doc_number(_strip_tags(fields.get("da/fcc #", "")))
        if not doc_number:
            for u in (txt_url, pdf_url, docx_url):
                dn = normalize_doc_number(u)
                if dn:
                    doc_number = dn
                    break
        if not doc_number:
            continue

        edocs_id = edocs_id_from_doc_number(doc_number)
        report_number = _strip_tags(fields.get("report #", "")) or None
        citation = _strip_tags(fields.get("fcc record citation", "")) or None

        file_numbers: list[str] = []
        for fn in re.findall(r"\b(\d{10})\b", _strip_tags(fields.get("file #", ""))):
            if fn not in file_numbers:
                file_numbers.append(fn)
        if query_file_number and FILE_NUMBER_10_RE.fullmatch(query_file_number.strip()):
            qfn = query_file_number.strip()
            if qfn not in file_numbers:
                file_numbers.append(qfn)

        dockets: list[str] = []
        dkt_raw = _strip_tags(fields.get("docket/rm", ""))
        for tok in DOCKET_TOKEN_RE.findall(dkt_raw):
            if tok not in dockets:
                dockets.append(tok)

        fcc_doc_type, fcc_doc_type_id, fcc_doc_type_rule = map_edocs_doc_type(
            doc_type_raw, title=full_title
        )

        records.append({
            "source_kind": "edocs_search",
            "document_key": document_key_for(doc_number, edocs_id),
            "doc_number": doc_number,
            "edocs_id": edocs_id,
            "title": full_title,
            "synopsis": description,
            "doc_type_raw": doc_type_raw,
            "fcc_doc_type": fcc_doc_type,
            "fcc_doc_type_id": fcc_doc_type_id,
            "fcc_doc_type_rule": fcc_doc_type_rule,
            "section": "",
            "is_addenda": False,
            "adopted_date": adopted_date,
            "released_date": released_date,
            "digest_date": None,
            "bureaus": sorted(set(bureaus)),
            "report_number": report_number,
            "dockets": dockets,
            "file_numbers": sorted(set(file_numbers)),
            "citation": citation,
            "pdf_url": pdf_url,
            "txt_url": txt_url,
            "docx_url": docx_url,
            "url": canonical_url or txt_url or pdf_url,
        })

    return records


def parse_edoc_full_page_html(html: str, *, guid: str | None = None) -> dict[str, Any] | None:
    """Parse canonical `<article class="node edoc edoc--full">` from `/edoc/<guid>`."""
    m_art = re.search(
        r'<article\s+class="[^"]*edoc--full[^"]*"[^>]*>(.*?)</article>',
        html,
        re.S | re.I,
    )
    if not m_art:
        return None
    art = m_art.group(1)

    def _div_items(cls: str) -> list[str]:
        m = re.search(rf'<div\s+class="{re.escape(cls)}[^"]*"[^>]*>(.*?)</li>', art, re.S | re.I)
        if not m:
            return []
        return [_strip_tags(x) for x in re.findall(r'<div\s+class="field__item"[^>]*>(.*?)</div>', m.group(1), re.S | re.I)]

    full_titles = _div_items("edoc__full-title")
    title = full_titles[0] if full_titles else ""
    doc_types = _div_items("edoc__doctype")
    doc_type_raw = doc_types[0] if doc_types else "Order"
    bureau_names = _div_items("edoc__field-bureau-office-category")
    bureaus = sorted({c for b in bureau_names if (c := normalize_bureau_code(b))}) or ["FCC"]
    descs = _div_items("edoc__short-desc")
    synopsis = descs[0] if descs else None
    da_ids = _div_items("edoc__id")
    rep_nos = _div_items("edoc__report-no")
    report_number = rep_nos[0] if rep_nos else None
    dkt_items = _div_items("edoc__docket-no") + _div_items("edoc__docket")
    file_items = _div_items("edoc__file-no") + _div_items("edoc__file-number")
    cite_items = _div_items("edoc__fcc-record")

    # Dates
    def _date_div(cls: str) -> str | None:
        m = re.search(rf'<div\s+class="{re.escape(cls)}[^"]*"[^>]*>(.*?)</li>', art, re.S | re.I)
        return _extract_time_iso(m.group(1)) if m else None

    released_date = _date_div("edoc__release-dt") or _date_div("edoc__publish-dt")
    adopted_date = _date_div("edoc__adopted-dt")

    links = re.findall(r'href="(https://docs\.fcc\.gov/public/attachments/[^"]+)"', art, re.I)
    pdf_url, txt_url, docx_url = _pick_primary_attachment_urls(links)

    doc_number = normalize_doc_number(da_ids[0]) if da_ids else None
    if not doc_number:
        for u in (txt_url, pdf_url, docx_url):
            dn = normalize_doc_number(u)
            if dn:
                doc_number = dn
                break
    if not doc_number and guid and str(guid).strip().isdigit():
        doc_number = f"DOC-{str(guid).strip()}"
    if not doc_number:
        return None

    edocs_id = str(guid).strip() if (guid and str(guid).strip().isdigit()) else edocs_id_from_doc_number(doc_number)
    dockets = sorted({tok for item in dkt_items for tok in DOCKET_TOKEN_RE.findall(item)})
    file_numbers = sorted({fn for item in file_items for fn in re.findall(r"\b(\d{10})\b", item)})
    citation = cite_items[0] if cite_items else None
    fcc_doc_type, fcc_doc_type_id, fcc_doc_type_rule = map_edocs_doc_type(doc_type_raw, title=title)

    return {
        "source_kind": "doc_page",
        "document_key": document_key_for(doc_number, edocs_id),
        "doc_number": doc_number,
        "edocs_id": edocs_id,
        "title": title,
        "synopsis": synopsis,
        "doc_type_raw": doc_type_raw,
        "fcc_doc_type": fcc_doc_type,
        "fcc_doc_type_id": fcc_doc_type_id,
        "fcc_doc_type_rule": fcc_doc_type_rule,
        "section": "",
        "is_addenda": False,
        "adopted_date": adopted_date,
        "released_date": released_date,
        "digest_date": None,
        "bureaus": bureaus,
        "report_number": report_number,
        "dockets": dockets,
        "file_numbers": file_numbers,
        "citation": citation,
        "pdf_url": pdf_url,
        "txt_url": txt_url,
        "docx_url": docx_url,
        "url": f"https://www.fcc.gov/edoc/{edocs_id}" if edocs_id else (txt_url or pdf_url),
    }


def extract_file_numbers_from_txt(text: str) -> list[str]:
    """Deterministically extract 10-digit ULS file numbers from official `.txt` attachments.

    1. Header/caption + opening paragraph (stops at II. BACKGROUND / III. DISCUSSION /
       paragraph 2 so footnote citations to unrelated historical applications are never mixed in).
    2. Structured WTB/PSHSB Transaction Actions / Accepted-for-Filing PN tables (`PurposeFile Number`).
    """
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()

    def _add(fn: str) -> None:
        if fn not in seen and FILE_NUMBER_10_RE.fullmatch(fn):
            seen.add(fn)
            found.append(fn)

    # 1. Header block (caption + paragraph 1 only, capped at 40 lines)
    lines = text.splitlines()
    header_lines: list[str] = []
    for line in lines[:40]:
        if SECTION_BREAK_RE.match(line):
            break
        header_lines.append(line)
    header = "\n".join(header_lines)
    for m in HEADER_FILE_NO_RE.finditer(header):
        for fn in re.findall(r"\b(\d{10})\b", m.group(1)):
            _add(fn)

    # 2. Structured WTB/PSHSB tabular Public Notices
    if re.search(r"Purpose\s*File Number", text, re.I):
        for m in WTB_PN_ROW_RE.finditer(text):
            _add(m.group(1))

    return found


def extract_edocs_excerpt(
    text: str,
    *,
    query: str | None = None,
    file_number: str | None = None,
    max_chars: int = 1800,
) -> str:
    """Return a bounded verbatim excerpt from a cached official EDOCS `.txt` attachment.

    Priority:
      1. If `query` is provided and matches -> verbatim window around the first match.
      2. Ordering clause section (`ORDERING CLAUSES` / `IT IS ORDERED`) verbatim.
      3. If `file_number` is provided and present (e.g. WTB Transaction Actions PN row) ->
         verbatim application block around that file number.
      4. Opening substantive block.
    """
    if not text:
        return ""
    clean = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = clean.splitlines()

    def _clip(block: str) -> str:
        s = block.strip()
        if len(s) <= max_chars:
            return s
        cut = s[:max_chars].rsplit(" ", 1)[0]
        return (cut or s[:max_chars]).rstrip() + "…"

    # 1. Query-matched verbatim window
    if query and query.strip():
        q_rx = re.compile(re.escape(query.strip()), re.I)
        for i, line in enumerate(lines):
            if q_rx.search(line):
                lo = max(0, i - 2)
                hi = min(len(lines), i + 12)
                return _clip("\n".join(lines[lo:hi]))

    # 2. Ordering clause verbatim block
    ord_heading_rx = re.compile(r"\bORDERING\s+CLAUSES?\b", re.I)
    it_is_ordered_rx = re.compile(r"\bIT\s+IS\s+(?:HEREBY\s+)?ORDERED\b")
    start_idx: int | None = None
    for i, line in enumerate(lines):
        if ord_heading_rx.search(line):
            start_idx = i
            break
    if start_idx is None:
        for i, line in enumerate(lines):
            if it_is_ordered_rx.search(line):
                start_idx = i
                break
    if start_idx is not None:
        end_idx = min(len(lines), start_idx + 20)
        # Stop cleanly right after FEDERAL COMMUNICATIONS COMMISSION signature block if reached
        for j in range(start_idx + 1, end_idx):
            if lines[j].strip() == "FEDERAL COMMUNICATIONS COMMISSION":
                end_idx = min(len(lines), j + 6)
                break
        return _clip("\n".join(lines[start_idx:end_idx]))

    # 3. File-number verbatim block (ideal for WTB Transaction Actions PNs)
    if file_number and file_number.strip():
        fn_rx = re.compile(rf"\b{re.escape(file_number.strip())}\b")
        for i, line in enumerate(lines):
            if fn_rx.search(line):
                lo = max(0, i - 1)
                hi = min(len(lines), i + 10)
                return _clip("\n".join(lines[lo:hi]))

    # 4. Opening substantive lines
    non_empty = [l for l in lines if l.strip()]
    return _clip("\n".join(non_empty[:30]))
