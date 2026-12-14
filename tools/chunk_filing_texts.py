#!/usr/bin/env python3
"""V2 Phase 2: chunk the ECFS filing-text corpus into citation-anchored units.

Doctrine (vector-doc-pipeline §2): chunk the citable unit, classify before
chunking. Mixed-corpus pre-pass per filing:
  - numbered-paragraph density (sequence-validated ^(N). heads) >= threshold
      -> numbered-atom machine: each numbered point is an atom (para_no),
         split only if >260 words (sentence-aligned, 25-word overlap).
  - else -> prose: paragraph-aware per page. Paragraphs are recovered from
         indentation + terminal punctuation (double-spaced PDFs put a blank
         line between every body line, so blank-line blocks are not
         paragraphs), merged to a floor and split at sentence boundaries.
         Bullet lists, slides, tables, figures and footnotes become their own
         chunk classes; line breaks are preserved for line-structured content.
         paged tracked via pdftotext/OCR form-feed (\f) separators. Every chunk
carries provenance: sid, docket, filer, type, date, page, chunk_i, class,
breadcrumbs, self_cite, salvage marker. Results must self-cite.

Writes (under --out, default /mnt/data/_ECFS_/chunks/<docket>/):
  chunks.jsonl       one JSON object per chunk
  chunks_meta.jsonl  per-filing summary (sid, class, n_chunks, words, pages)

Re-runnable; --limit N for an eval sample; --dry-run classifies only.

Usage: chunk_filing_texts.py <docket> [--out DIR] [--limit N] [--dry-run]
                          [--max-words 300] [--overlap 0] [--merge-floor 40]
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.manifest import load_ok_manifest_rows

TEXT_ROOT = config.RAW_ROOT / "ecfs-filing-text"
CHUNK_ROOT = config.DATA_ROOT / "chunks"

NUM_HEAD = re.compile(r"^\s*(\d{1,4})\.\s+\S", re.M)
# header-block signals for breadcrumbs (comments + letters)
SUBJECT_RE = re.compile(
    r"^\s*(Re:|In the Matter of|Comments? of|Reply Comments? of|Ex Parte|"
    r"Petition for Rulemaking|Public Notice|Notice of (?:Inquiry|Ex Parte|Proposed Rulemaking)|"
    r"[A-Z]{2,4} Docket No\.|File No\.|Docket No\.)",
    re.I)
DATE_RE = re.compile(r"\b(19|20)\d{2}\b")

# ---------------------------------------------------------------- footnote handling
# pdftotext -layout leaves footnote machinery two ways: (a) inline reference markers
# welded into prose (superscript chars, bare digits, or [N]) and (b) a footnote-text
# region of standalone-N lines + citation text. Markers MUST be stripped or they weld
# into embeddings ("nationwide.1 As"); footnote text is citation gold, so it stays in
# the body (searchable) AND is extracted to metadata (graph-linkable). A standalone-N
# region counts as a footnote only if its text carries a document-citation marker --
# this rejects section heads ("About Pericle"), letterhead addresses, page numbers.
# Decimals/ranges/ordinals are protected from marker stripping (5.8 GHz, 1610-1660.5).

SUP_CHARS = "\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u2070"
RE_SUP = re.compile(f"[{SUP_CHARS}]")
RE_BRACKET = re.compile(r"\[(\d{1,3})\]")
RE_WELDED = re.compile(r"(?<=[A-Za-z\u201d\)\]\\.\,\;\:])(\d{1,2})(?=\s[A-Z\(\u201c])")
RE_PROTECT = re.compile(r"\d+[.,]\d+|\d+\s*[-\u2013\u2014]\s*\d+|\d+\s*/\s*\d+|\d+(?:st|nd|rd|th)\b")
RE_CITE = re.compile(
    r"(Petition for Rulemaking|Report and Order|Public Notice|Notice of Inquiry|"
    r"Notice of Proposed Rulemaking|Further Notice|FCC \d|FCC-\d|DA \d|ET Docket|"
    r"MB Docket|WC Docket|IB Docket|WT Docket|EB Docket|Dkt\.|Docket No|\bDkt\b|"
    r"\brel\.|slip op\.|\u00b6|\(\d{4}\)|\d+ FCC Rcd|Fed\. Reg\.|\bFR \d|C\.F\.R\.| "
    r"\bIn re\b|\bId\.\s|\bCf\.\s|\bSee Letter\b|\bLetter from\b|\bComments? of\b|"
    r"\bOrdering Cluster\b)", re.I)
RE_STANDALONE_N = re.compile(r"(?m)^\s*\d{1,3}\s*$")


def _protect(t: str) -> tuple[str, list[str]]:
    masks: list[str] = []

    def _s(m: re.Match) -> str:
        masks.append(m.group(0))
        return f"\x00P{len(masks) - 1}\x00"

    return RE_PROTECT.sub(_s, t), masks


def _unprotect(t: str, masks: list[str]) -> str:
    for i, x in enumerate(masks):
        t = t.replace(f"\x00P{i}\x00", x)
    return t


def strip_markers(text: str) -> tuple[str, int]:
    """Remove inline footnote markers; protect decimals/ranges/ordinals."""
    p, masks = _protect(text)
    n = 0
    p, k = RE_SUP.subn("", p); n += k
    if len(RE_BRACKET.findall(p)) >= 3:  # bracket style only when clearly present
        p, k = RE_BRACKET.subn("", p); n += k
    p, k = RE_WELDED.subn("", p); n += k
    return _unprotect(p, masks), n


def extract_footnotes(text: str, bufcap: int = 5) -> dict[int, dict[int, str]]:
    """Citation-gated footnote extraction -> {page: {N: text}}. Best-effort; does
    NOT remove text from the body (caller cleans markers/noise lines separately)."""
    fns: dict[int, dict[int, str]] = {}
    for pi, page in enumerate(text.split("\f")):
        lines = page.split("\n")
        fn: dict[int, str] = {}
        i = 0
        while i < len(lines):
            m = re.match(r"^\s*(\d{1,2})\s*$", lines[i])
            if m:
                n = int(m.group(1)); j = i + 1; buf: list[str] = []; blanks = 0
                while j < len(lines) and len(buf) < bufcap:
                    s = lines[j].strip()
                    if re.match(r"^\s*\d{1,2}\s*$", lines[j]) and s:
                        break
                    if not s:
                        blanks += 1
                        if blanks >= 2 and buf:
                            break
                    else:
                        blanks = 0; buf.append(s)
                    j += 1
                cand = " ".join(buf)
                if cand and len(cand.split()) >= 2 and RE_CITE.search(cand):
                    fn[n] = re.sub(r"\s+", " ", cand)[:400]
            i += 1
        if fn:
            fns[pi + 1] = fn
    return fns


def clean_body(text: str) -> tuple[str, int]:
    """Drop standalone footnote/page-number lines per page (preserving \\f),
    then strip inline markers."""
    cleaned_pages: list[str] = []
    total_marks = 0
    for page in text.split("\f"):
        t = RE_STANDALONE_N.sub("", page)
        t = re.sub(r"\n{3,}", "\n\n", t)
        t, nmark = strip_markers(t)
        cleaned_pages.append(t)
        total_marks += nmark
    return "\f".join(cleaned_pages), total_marks


SENT_SPLIT = re.compile(r'(?<=[.!?])\s+(?=[A-Z"\u201c(\[])')
ABBREVIATIONS = {"No.", "Inc.", "Jr.", "Sr.", "U.S.C.", "Rcd", "U.S.", "D.C.",
                 "Mr.", "Ms.", "Dr.", "Hon.", "v.", "cf.", "Id.", "et al.",
                 "FCC", "TRX", "Co.", "Corp.", "Ltd.", "St.", "Gen."}


def _ends_abbreviation(text: str) -> bool:
    words = text.rstrip().split()
    return bool(words) and words[-1] in ABBREVIATIONS


def sentences(text: str) -> list[str]:
    """Sentence split that does not split on common legal abbreviations."""
    parts = [part for part in SENT_SPLIT.split(text or "") if part.strip()]
    merged: list[str] = []
    for part in parts:
        if merged and _ends_abbreviation(merged[-1]):
            merged[-1] = merged[-1].rstrip() + " " + part.strip()
        else:
            merged.append(part.strip())
    return merged


def split_long(text: str, max_w: int, min_w: int, overlap: int) -> list[str]:
    """Sentence-aligned split of an oversized atom (proven chunk_fcc.py)."""
    if len(text.split()) <= max_w:
        return [text]
    pieces, buf = [], []
    bufw = 0
    for snt in sentences(text):
        n = len(snt.split())
        if bufw and bufw + n > max_w and bufw >= min_w:
            pieces.append(" ".join(buf))
            carry, wsum = [], 0
            for x in reversed(buf):
                xw = len(x.split())
                if wsum + xw > overlap:
                    break
                carry.insert(0, x)
                wsum += xw
            buf = carry + [snt]
            bufw = wsum + n
        else:
            buf.append(snt)
            bufw += n
    if buf:
        pieces.append(" ".join(buf))
    return pieces


def classify(text: str) -> str:
    """Skill §2 structure pre-pass."""
    heads = [int(m.group(1)) for m in NUM_HEAD.finditer(text)]
    if not heads:
        return "prose"
    seq_ok, expected = 0, heads[0]
    for n in heads:
        if n == expected:
            seq_ok += 1; expected += 1
        elif n == 1:
            expected = 2
    density = len(heads) / max(0.001, len(text) / 1000)
    return "numbered" if (seq_ok >= 5 and density >= 0.8) else "prose"


def header_breadcrumbs(text: str, cap: int = 12) -> list[str]:
    """Leading header-block lines that look like subject/date/docket signals."""
    bc = []
    for line in text.split("\n")[:cap * 3]:
        s = line.strip()
        if not s:
            continue
        if SUBJECT_RE.match(s):
            bc.append(re.sub(r"\s+", " ", s)[:120])
        if len(bc) >= 3:
            break
    return bc


def pagesplit(text: str) -> list[tuple[int, str]]:
    """Split on form-feed; return [(page_no, page_text)] (1-indexed)."""
    parts = text.split("\f")
    return [(i + 1, p) for i, p in enumerate(parts) if p.strip()]


def select_attachment(txts: list[Path], n: int) -> Path | None:
    """Select the manifest row's attachment, not merely the first text file."""
    match = [t for t in txts if t.name.startswith(f"{n}_")]
    if match:
        return match[0]
    return txts[0] if len(txts) == 1 else None


def chunk_numbered(text: str, max_w: int, min_w: int, overlap: int) -> list[dict]:
    """Numbered-atom machine: each ^(N). head starts an atom with 1-indexed \\f page."""
    heads = list(NUM_HEAD.finditer(text))
    atoms = []
    for i, m in enumerate(heads):
        start = m.start()
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        page_no = text.count("\f", 0, m.start(1)) + 1
        body = text[start:end].strip()
        # para_no = the number; text after the "N." marker
        num = int(m.group(1))
        body_txt = re.sub(r"^\d{1,4}\.\s*", "", body)
        atoms.append((num, page_no, body_txt))
    out = []
    for num, page_no, body_txt in atoms:
        cur_page = page_no
        search_from = 0
        for k, piece in enumerate(split_long(body_txt, max_w, min_w, overlap)):
            if k > 0 and "\f" in body_txt:
                head_tok = piece.strip().split()[:1]
                if head_tok:
                    pos = body_txt.find(head_tok[0], search_from)
                    if pos != -1:
                        cur_page = page_no + body_txt.count("\f", 0, pos)
                        search_from = pos + len(head_tok[0])
            out.append({"class": "numbered", "para_no": num, "chunk_i": k,
                        "page": cur_page,
                        "text": re.sub(r"\s+", " ", piece).strip()})
    return out


PAGE_NUM = re.compile(r"^\s*\d{1,3}\s*$")
BULLET = re.compile(
    r"^\s*(?:[\u2022\u25aa\u25cf\u25e6\u25a0\u25a1\u25c6\u25c7\u2192\u2023]"
    r"|[-*]\s|o\s)")
HEADING_ROMAN = re.compile(r"^(?:[IVXLC]+\.|[A-Z]\.|\d{1,2}\.)\s+\S")
COL_GAP = re.compile(r"\S\s{3,}\S")
SLIDE_PAGE_MARK = re.compile(r"^\s*-\s*\d+\s*-\s*$")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def is_bullet(line: str) -> bool:
    return bool(BULLET.match(line))


def is_table_row(line: str) -> bool:
    return len(COL_GAP.findall(line)) >= 2


def is_heading(line: str, median_len: float = 80) -> bool:
    """Conservative section-heading signal. Deliberately does NOT use
    'short + indented' (that catches equations, letterhead and wrapped body
    lines in technical filings)."""
    s = line.strip()
    if not s or len(s) > 120:
        return False
    words = s.split()
    if len(words) > 14 or s.endswith((".", "?", "!", ";")):
        return False
    if s.isupper() and len(words) <= 12:
        return True
    if HEADING_ROMAN.match(s) and len(words) <= 12 and not s.endswith(","):
        after = s[s.find(".") + 1:].strip()
        if after[:1].isupper():
            return True
    if s.endswith(":") and len(words) <= 10:
        return True
    return False


def footnote_ranges(lines: list[str]) -> list[tuple[int, int]]:
    """Citation-gated footnote line ranges (standalone N + citation text)."""
    ranges = []
    index = 0
    while index < len(lines):
        if not PAGE_NUM.match(lines[index]):
            index += 1
            continue
        start = index
        buffer: list[str] = []
        cursor = index + 1
        blanks = 0
        while cursor < len(lines) and len(buffer) < 40:
            stripped = lines[cursor].strip()
            if PAGE_NUM.match(lines[cursor]) and stripped:
                break
            if not stripped:
                blanks += 1
                if blanks >= 2 and buffer:
                    break
            else:
                blanks = 0
                buffer.append(stripped)
            cursor += 1
        candidate = " ".join(buffer)
        if candidate and RE_CITE.search(candidate):
            ranges.append((start, cursor))
            index = cursor
        else:
            index += 1
    return ranges


def _table_blocks(lines: list[str], excluded: set[int]):
    blocks = []
    index = 0
    while index < len(lines):
        if index in excluded or not is_table_row(lines[index]):
            index += 1
            continue
        start = index
        cursor = index + 1
        while (cursor < len(lines) and cursor not in excluded
               and (is_table_row(lines[cursor]) or not lines[cursor].strip())):
            cursor += 1
        rows = [line for line in lines[start:cursor] if line.strip()]
        if len(rows) >= 2:
            blocks.append((start, cursor, rows))
            index = cursor
        else:
            index += 1
    return blocks


def _paragraphs(lines: list[str], indexes: list[int],
                median_len: float) -> list[tuple[str, str]]:
    paragraphs: list[tuple[str, str]] = []
    current: list[str] = []
    previous = ""
    bullet_lines: list[str] = []

    def flush_body():
        nonlocal current
        if current:
            paragraphs.append(("body", " ".join(current)))
            current = []

    def flush_bullets():
        nonlocal bullet_lines
        if bullet_lines:
            paragraphs.append(("bullet", "\n".join(bullet_lines)))
            bullet_lines = []

    for index in indexes:
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            continue
        if is_bullet(line):
            flush_body()
            bullet_lines.append(stripped)
            previous = stripped
            continue
        flush_bullets()
        if is_heading(line, median_len):
            # A heading starts a paragraph so it keeps its section context;
            # consecutive heading lines are kept together.
            if current and len(current) == 1 and is_heading(current[0], median_len):
                current.append(stripped)
            else:
                flush_body()
                current = [stripped]
            previous = stripped
            continue
        starts_new = bool(current) and (
            previous.endswith((".", "!", "?", "\u2026")) and
            (_indent(line) >= 2 or len(previous) < 0.72 * median_len))
        if starts_new:
            flush_body()
        current.append(stripped)
        previous = stripped
    flush_bullets()
    flush_body()
    return [(kind, text) for kind, text in paragraphs if text.strip()]


def _merge_short(paragraphs: list[tuple[str, str]], min_words: int,
                 max_words: int) -> list[tuple[str, str]]:
    """Merge tiny body paragraphs with a neighbouring body paragraph."""
    merged: list[tuple[str, str]] = []
    index = 0
    while index < len(paragraphs):
        kind, text = paragraphs[index]
        words = len(text.split())
        if kind == "body" and words < min_words and index + 1 < len(paragraphs) \
                and paragraphs[index + 1][0] == "body":
            next_text = paragraphs[index + 1][1]
            if words + len(next_text.split()) <= max_words:
                merged.append(("body", text + " " + next_text))
                index += 2
                continue
        if kind == "body" and words < min_words and merged \
                and merged[-1][0] == "body" \
                and len(merged[-1][1].split()) + words <= max_words:
            merged[-1] = ("body", merged[-1][1] + " " + text)
            index += 1
            continue
        merged.append((kind, text))
        index += 1
    return merged


def _split_lines(text: str, max_w: int) -> list[str]:
    lines = [line.rstrip() for line in text.split("\n") if line.strip()]
    pieces: list[str] = []
    buffer: list[str] = []
    words = 0
    for line in lines:
        count = len(line.split())
        if buffer and words + count > max_w:
            pieces.append("\n".join(buffer))
            buffer, words = [line], count
        else:
            buffer.append(line)
            words += count
    if buffer:
        pieces.append("\n".join(buffer))
    return pieces


def _emit(text: str, page: int, kind: str, chunk_i: int,
          preserve_lines: bool = False) -> dict:
    if preserve_lines:
        lines = [re.sub(r"[ \t]{2,}", " ", line).strip()
                 for line in text.split("\n") if line.strip()]
        cleaned = "\n".join(lines)
    else:
        cleaned = re.sub(r"\s+", " ", text).strip()
    return {"class": kind, "para_no": None, "chunk_i": chunk_i,
            "page": page, "text": cleaned}


TERMINALS = ".!?\"')]\u201d\u2019"
CITATION_ONLY = re.compile(
    r"^(?:Id\.|Ibid\.|Supra\b|See\b|Cf\.\b|But see\b|Comments? of\b|"
    r"Letter from\b|available at\b|https?://|[A-Z][A-Za-z.&' ]+ at \d+)")
ACTION_WORDS = re.compile(
    r"\b(?:is|are|was|were|be|been|being|has|have|had|would|should|could|"
    r"will|can|may|might|must|does|do|did)\b", re.I)


def _is_citation_scrap(text: str) -> bool:
    words = text.split()
    if len(words) > 8 or not CITATION_ONLY.match(text.strip()):
        return False
    return not ACTION_WORDS.search(text)


def _join_cross_page(pieces: list[dict], max_w: int) -> list[dict]:
    """Carry a body paragraph cut by a page break into the next page's body
    (e.g. '...would be worse' | 'for the public...')."""
    terminal = tuple(TERMINALS)
    consumed: set[int] = set()
    out: list[dict] = []
    index = 0
    while index < len(pieces):
        if index in consumed:
            index += 1
            continue
        current = pieces[index]
        if current["class"] == "body":
            while (not current["text"].rstrip().endswith(terminal)
                   and len(current["text"].split()) < max_w):
                cursor = index + 1
                while (cursor < len(pieces)
                       and (cursor in consumed
                            or pieces[cursor]["class"] != "body")):
                    cursor += 1
                if cursor >= len(pieces):
                    break
                following = pieces[cursor]
                if following["page"] - current["page"] > 1:
                    break
                merged = current["text"].rstrip() + " " + following["text"].lstrip()
                if len(merged.split()) > max_w:
                    break
                current = dict(current, text=merged)
                consumed.add(cursor)
        out.append(current)
        index += 1
    return out


def chunk_prose(text: str, merge_floor: int, max_w: int, min_w: int,
                overlap: int) -> list[dict]:
    """Page-aware paragraph chunks.

    Prose pages are split into paragraphs using indentation + terminal
    punctuation (double-spaced PDFs put a blank line between every body line,
    so blank-line paragraphs are wrong). Bullet lists, slides, tables, figures
    and footnotes are emitted as their own chunk classes; line breaks are
    preserved for line-structured content. Overlap defaults to 0 so the
    filing text can be reconstructed exactly for D71 span snapping.
    """
    page_infos = []
    for page_no, page_text in pagesplit(text):
        lines = page_text.split("\n")
        nonblank = [line for line in lines if line.strip()]
        page_infos.append({
            "page": page_no, "lines": lines, "nonblank": nonblank,
            "bullets": sum(page_text.count(ch)
                           for ch in "\u2022\u25aa\u25cf\u25e6\u25a0\u25a1\u2192"),
            "arrows": page_text.count("\u2192"),
        })
    if page_infos:
        deck_pages = sum(
            1 for info in page_infos
            if info["bullets"] >= 2 or info["arrows"] >= 1
            or len(info["nonblank"]) <= 8)
        deck_like = deck_pages / len(page_infos) >= 0.35
    else:
        deck_like = False

    out: list[dict] = []
    for info in page_infos:
        page_no = info["page"]
        lines = info["lines"]
        nonblank = info["nonblank"]
        if not nonblank:
            continue
        widths = [len(line.strip()) for line in nonblank if len(line.strip()) > 20]
        median_len = statistics.median(widths) if widths else 80
        fn_ranges = footnote_ranges(lines)
        fn_indexes = {i for low, high in fn_ranges for i in range(low, high)}
        body_indexes = [i for i in range(len(lines))
                        if i not in fn_indexes
                        and not PAGE_NUM.match(lines[i])
                        and not SLIDE_PAGE_MARK.match(lines[i])]
        body_nonblank = [lines[i].strip() for i in body_indexes
                         if lines[i].strip()]
        word_count = sum(len(line.split()) for line in body_nonblank)
        bullets = info["bullets"]
        no_terminal = not any(line.strip().endswith((".", "?", "!"))
                              for line in body_nonblank)
        is_slide = (bullets >= 2 or info["arrows"] >= 1
                    or (bullets >= 1 and len(nonblank) <= 12)
                    or (deck_like and len(nonblank) <= 8)
                    or (deck_like and len(nonblank) <= 15 and no_terminal))
        chunk_i = 0
        if is_slide or (word_count <= 12 and not is_table_row(
                "\n".join(body_nonblank))):
            kind = "slide" if is_slide else "figure"
            body = "\n".join(lines[i] for i in body_indexes if lines[i].strip())
            for piece in _split_lines(body, max_w):
                out.append(_emit(piece, page_no, kind, chunk_i,
                                 preserve_lines=True))
                chunk_i += 1
        else:
            table_blocks = _table_blocks(lines, fn_indexes)
            table_indexes = {i for low, high, _ in table_blocks
                             for i in range(low, high)}
            prose_indexes = [i for i in body_indexes if i not in table_indexes]
            segments: list[list[int]] = []
            current: list[int] = []
            for index in prose_indexes:
                if current and index != current[-1] + 1:
                    segments.append(current)
                    current = []
                current.append(index)
            if current:
                segments.append(current)
            for segment in segments:
                paragraphs = _merge_short(
                    _paragraphs(lines, segment, median_len), merge_floor, max_w)
                for kind, paragraph in paragraphs:
                    for piece in split_long(paragraph, max_w, min_w, overlap):
                        out.append(_emit(piece, page_no, kind, chunk_i,
                                         preserve_lines=(kind == "bullet")))
                        chunk_i += 1
            for _, _, rows in table_blocks:
                for piece in _split_lines("\n".join(rows), max_w):
                    out.append(_emit(piece, page_no, "table", chunk_i,
                                     preserve_lines=True))
                    chunk_i += 1
        for low, high in fn_ranges:
            footnote = " ".join(line.strip() for line in lines[low:high]
                                if line.strip())
            if not footnote:
                continue
            for piece in split_long(footnote, max_w, min_w, overlap):
                out.append(_emit(piece, page_no, "footnote", chunk_i))
                chunk_i += 1
    out = _join_cross_page(out, max_w)
    return [piece for piece in out
            if not (piece["class"] == "body"
                    and (_is_citation_scrap(piece["text"])
                         or len(piece["text"].split()) < 2))]


def resolve_bureau_code(docket: str) -> str:
    """Best-effort bureau code (e.g. 'MB', 'WT') from raw ECFS filings cache."""
    raw_dir = config.RAW_ROOT / "ecfs-filings" / docket
    if not raw_dir.exists():
        return ""
    for path in sorted(raw_dir.glob("*.jsonl")):
        for line in path.open(errors="replace"):
            try:
                rec = json.loads(line)
            except Exception:
                continue
            for proc in rec.get("proceedings") or []:
                if proc.get("name") == docket and proc.get("bureau_code"):
                    return str(proc["bureau_code"]).strip().upper()
    return ""


def self_cite(filer: str, docket: str, ftype: str, date: str,
              page: int | None, bureau: str = "") -> str:
    kind = (ftype or "Filing").title().replace("Reply Comm", "Reply Comment")
    d = (date or "")[:10]
    pg = f", p. {page}" if page else ""
    prefix = f"{bureau.strip().upper()} Docket No." if (bureau or "").strip() else "Docket No."
    return f"{kind} from {filer}, {prefix} {docket} ({d}){pg}"


def main() -> int:
    argv = sys.argv[1:]
    flags: dict[str, Any] = {}
    args: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1); flags[k] = v
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                flags[k] = argv[i + 1]; i += 1
            else:
                flags[k] = True
        else:
            args.append(a)
        i += 1
    if not args:
        print(__doc__); return 1
    docket = args[0]
    out_dir = Path(flags.get("out") or (CHUNK_ROOT / docket))
    limit = int(flags.get("limit", 0) or 0)
    dry = "dry-run" in flags
    max_w = int(flags.get("max-words", 300))
    overlap = int(flags.get("overlap", 0))
    merge_floor = int(flags.get("merge-floor", 40))
    min_w = max(40, max_w // 2)
    bureau = str(flags.get("bureau") or "").strip().upper() or resolve_bureau_code(docket)

    man = TEXT_ROOT / docket / "manifest.jsonl"
    rows = load_ok_manifest_rows(man)
    if limit:
        rows = rows[:limit]
    n_sids = len({r["sid"] for r in rows})
    print(f"{docket}: chunking {len(rows)} attachments from {n_sids} filings "
          f"(max_w={max_w} overlap={overlap} merge_floor={merge_floor})"
          + (" [DRY]" if dry else ""))

    chunks, metas = [], []
    cid = 0
    cls_count = {"numbered": 0, "prose": 0}
    piece_classes: dict[str, int] = {}
    for r in rows:
        sid = r["sid"]
        txts = list((TEXT_ROOT / docket / sid).glob("*.txt"))
        if not txts:
            continue
        # One manifest row per attachment; fetch saves each as "{n}_<name>.txt".
        # Reading txts[0] for every row chunked the first attachment N times and
        # silently dropped attachments 2..N (18 multi-attachment filings, 26 lost).
        match = select_attachment(txts, int(r["n"]))
        if match:
            txt = match
        else:
            print(f"  WARN no txt for {sid} n={r['n']} ({r.get('file_name')})")
            continue
        text = txt.read_text(errors="replace")
        # Footnote handling: extract structured footnotes (-> metadata, graph-linkable)
        # and clean the body for the numbered path. Prose chunking needs the RAW
        # lines: it uses standalone footnote numbers to separate bibliography
        # from body (clean_body would delete those markers).
        try:
            footnotes = extract_footnotes(text)
        except Exception:
            footnotes = {}
        body, cleaned_markers = clean_body(text)
        n_footnotes = sum(len(v) for v in footnotes.values())
        cls = classify(body)
        cls_count[cls] += 1
        bc = header_breadcrumbs(body)
        if cls == "numbered":
            pieces = chunk_numbered(body, max_w, min_w, overlap)
            n_markers = cleaned_markers
        else:
            pieces = chunk_prose(text, merge_floor, max_w, min_w, overlap)
            n_markers = 0
        # post-chunk marker strip: strip inline footnote markers welded into the
        # text (paragraph merging can also fuse a marker with the next word).
        for piece in pieces:
            piece["text"], mk = strip_markers(piece["text"])
            n_markers += mk
            piece_classes[piece["class"]] = piece_classes.get(piece["class"], 0) + 1
        # attach provenance
        for p in pieces:
            cid += 1
            page = p.get("page")
            chunks.append({
                "id": cid, "doc_id": sid, "docket": docket,
                "filer": r.get("filer_raw"), "type": r.get("type"),
                "date_received": r.get("date_received"),
                "class": p["class"], "para_no": p["para_no"], "chunk_i": p["chunk_i"],
                "page": page, "breadcrumbs": bc,
                "self_cite": self_cite(r.get("filer_raw") or "?", docket,
                                       r.get("type"), r.get("date_received"), page,
                                       bureau=bureau),
                "salvage": r.get("salvage"),
                "text": p["text"],
            })
        metas.append({"sid": sid, "class": cls, "n_chunks": len(pieces),
                      "words": sum(len(p["text"].split()) for p in pieces),
                      "type": r.get("type"), "filer": r.get("filer_raw"),
                      "salvage": r.get("salvage"),
                      "footnotes": footnotes, "n_footnotes": n_footnotes,
                      "markers_stripped": n_markers})

    wc = [len(c["text"].split()) for c in chunks]
    n_fn_tot = sum(m["n_footnotes"] for m in metas)
    n_fn_fil = sum(1 for m in metas if m["n_footnotes"])
    n_mk_tot = sum(m["markers_stripped"] for m in metas)
    print(f"chunks: {len(chunks)} | filing classes {cls_count} | "
          f"chunk classes {piece_classes} | "
          f"words min {min(wc)} med {statistics.median(wc):.0f} max {max(wc)} "
          f"mean {sum(wc)//len(wc)}")
    print(f"footnotes: {n_fn_tot} extracted across {n_fn_fil}/{len(metas)} filings | "
          f"inline markers stripped: {n_mk_tot}")
    if dry:
        return 0
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "chunks.jsonl").open("w") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    with (out_dir / "chunks_meta.jsonl").open("w") as f:
        for m in metas:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
    print(f"wrote {out_dir}/chunks.jsonl ({len(chunks)}) + chunks_meta.jsonl ({len(metas)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
