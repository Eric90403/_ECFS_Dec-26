#!/usr/bin/env python3
"""V2 Phase 2: chunk the ECFS filing-text corpus into citation-anchored units.

Doctrine (vector-doc-pipeline §2): chunk the citable unit, classify before
chunking. Mixed-corpus pre-pass per filing:
  - numbered-paragraph density (sequence-validated ^(N). heads) >= threshold
      -> numbered-atom machine: each numbered point is an atom (para_no),
         split only if >260 words (sentence-aligned, 25-word overlap).
  - else -> prose: blank-line paragraphs, <40-word paragraphs merged forward,
         >260-word paragraphs split; letter/comment header block (Re:,
         In the Matter of, docket no.) captured as breadcrumbs + self-cite.
Pages tracked via pdftotext/OCR form-feed (\f) separators. Every chunk
carries provenance: sid, docket, filer, type, date, page, chunk_i, class,
breadcrumbs, self_cite, salvage marker. Results must self-cite.

Writes (under --out, default /mnt/data/_ECFS_/chunks/<docket>/):
  chunks.jsonl       one JSON object per chunk
  chunks_meta.jsonl  per-filing summary (sid, class, n_chunks, words, pages)

Re-runnable; --limit N for an eval sample; --dry-run classifies only.

Usage: chunk_filing_texts.py <docket> [--out DIR] [--limit N] [--dry-run]
                          [--max-words 260] [--overlap 25] [--merge-floor 40]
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

TEXT_ROOT = config.RAW_ROOT / "ecfs-filing-text"
CHUNK_ROOT = config.DATA_ROOT / "chunks"

NUM_HEAD = re.compile(r"^\s*(\d{1,4})\.\s+\S", re.M)
# header-block signals for breadcrumbs (comments + letters)
SUBJECT_RE = re.compile(
    r"^\s*(Re:|In the Matter of|Comments? of|Reply Comments? of|Ex Parte|"
    r"Notice of (?:Inquiry|Ex Parte)|WT Docket No\.|File No\.|Docket No\.)",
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
    """Drop standalone footnote/page-number lines, then strip inline markers."""
    t = RE_STANDALONE_N.sub("", text)
    t = re.sub(r"\n{3,}", "\n\n", t)
    t, nmark = strip_markers(t)
    return t, nmark


def split_long(text: str, max_w: int, min_w: int, overlap: int) -> list[str]:
    """Sentence-aligned split of an oversized atom (proven chunk_fcc.py)."""
    if len(text.split()) <= max_w:
        return [text]
    words = text.split()
    sents, cur = [], []
    for w in words:
        cur.append(w)
        if w[-1:] in ".!?" and not w.endswith(("No.", "Inc.", "Jr.", "Sr.", "U.S.C.", "Rcd")):
            sents.append(" ".join(cur)); cur = []
    if cur:
        sents.append(" ".join(cur))
    chunks, buf, bufw = [], [], 0
    for snt in sents:
        n = len(snt.split())
        if bufw and bufw + n > max_w and bufw >= min_w:
            chunks.append(" ".join(buf))
            carry, wsum = [], 0
            for x in reversed(buf):
                xw = len(x.split())
                if wsum + xw > overlap:
                    break
                carry.insert(0, x); wsum += xw
            buf = carry + [snt]; bufw = wsum + n
        else:
            buf.append(snt); bufw += n
    if buf:
        chunks.append(" ".join(buf))
    return chunks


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
    """Numbered-atom machine: each ^(N). head starts an atom."""
    heads = list(NUM_HEAD.finditer(text))
    atoms = []
    for i, m in enumerate(heads):
        start = m.start()
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[start:end].strip()
        # para_no = the number; text after the "N." marker
        num = int(m.group(1))
        body_txt = re.sub(r"^\d{1,4}\.\s*", "", body)
        atoms.append((num, body_txt))
    out = []
    for num, body_txt in atoms:
        for k, piece in enumerate(split_long(body_txt, max_w, min_w, overlap)):
            out.append({"class": "numbered", "para_no": num, "chunk_i": k,
                        "text": re.sub(r"\s+", " ", piece).strip()})
    return out


def chunk_prose(text: str, merge_floor: int, max_w: int, min_w: int,
                overlap: int) -> list[dict]:
    """Blank-line paragraphs; merge short ones forward; split long ones."""
    # work page-aware so chunk_i/page stay honest
    out = []
    for page_no, page_text in pagesplit(text):
        # paragraphs = blank-line-separated blocks
        paras = [re.sub(r"[ \t]+", " ", p).strip()
                 for p in re.split(r"\n\s*\n", page_text)]
        paras = [p for p in paras if p]
        # merge forward any paragraph under the floor
        merged, buf = [], ""
        for p in paras:
            buf = (buf + " " + p).strip() if buf else p
            if len(buf.split()) >= merge_floor:
                merged.append(buf); buf = ""
        if buf:
            if merged:
                merged[-1] = (merged[-1] + " " + buf).strip()
            else:
                merged.append(buf)
        for p in merged:
            for k, piece in enumerate(split_long(p, max_w, min_w, overlap)):
                out.append({"class": "prose", "para_no": None,
                            "chunk_i": k, "page": page_no,
                            "text": re.sub(r"\s+", " ", piece).strip()})
    # pagesplit loses page info for numbered; re-attach for prose
    return out


def self_cite(filer: str, docket: str, ftype: str, date: str, page: int | None) -> str:
    kind = (ftype or "Filing").title().replace("Reply Comm", "Reply Comment")
    d = (date or "")[:10]
    pg = f", p. {page}" if page else ""
    return f"{kind} from {filer}, WT Docket No. {docket} ({d}){pg}"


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
    max_w = int(flags.get("max-words", 260))
    overlap = int(flags.get("overlap", 25))
    merge_floor = int(flags.get("merge-floor", 40))
    min_w = max(40, max_w // 2)

    man = TEXT_ROOT / docket / "manifest.jsonl"
    rows = [json.loads(l) for l in man.open() if json.loads(l)["status"] == "ok"]
    if limit:
        rows = rows[:limit]
    n_sids = len({r["sid"] for r in rows})
    print(f"{docket}: chunking {len(rows)} attachments from {n_sids} filings "
          f"(max_w={max_w} overlap={overlap} merge_floor={merge_floor})"
          + (" [DRY]" if dry else ""))

    chunks, metas = [], []
    cid = 0
    cls_count = {"numbered": 0, "prose": 0}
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
        # and clean the body (strip welded markers, drop standalone noise lines).
        # Footnote citation text also stays in the body, so it remains searchable.
        try:
            footnotes = extract_footnotes(text)
        except Exception:
            footnotes = {}
        body, n_markers = clean_body(text)
        n_footnotes = sum(len(v) for v in footnotes.values())
        cls = classify(body)
        cls_count[cls] += 1
        bc = header_breadcrumbs(body)
        if cls == "numbered":
            pieces = chunk_numbered(body, max_w, min_w, overlap)
        else:
            pieces = chunk_prose(body, merge_floor, max_w, min_w, overlap)
        # post-chunk marker strip: clean_body runs BEFORE paragraph merging, but
        # merging can fuse a footnote digit that sat at a paragraph end with the
        # next paragraph's first word (e.g. '...multilateration."46\n\nMore Is
        # More:' -> '...multilateration."46 More Is More:'), re-creating a welded
        # marker the body pass could not see. Strip again on the final pieces.
        for piece in pieces:
            piece["text"], mk = strip_markers(piece["text"])
            n_markers += mk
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
                                       r.get("type"), r.get("date_received"), page),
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
    print(f"chunks: {len(chunks)} | classes {cls_count} | "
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
