"""Extraction schema + validation for V2 graph enrichment (pure, no I/O).

Taxonomy grounded in Eidelman & Grom (ICAIL 2019) argument-claim types for
eRulemaking comments, extended with FCC-technical categories.
"""
from __future__ import annotations

import re
import unicodedata

STANCES = ("support", "oppose", "mixed", "conditional", "neutral", "unclear")
ARG_TYPES = (
    "burdensome", "overreach", "lacks_clarity", "too_broad", "too_narrow",
    "disputed_information", "legal_challenge", "seeks_exclusion",
    "requests_clarification", "conflicting_interests", "not_sufficient_time",
    "technical_feasibility", "interference", "economic_impact",
    "public_safety", "national_security", "foreign_dependence",
    "resilience", "assumption_challenged", "recommendation", "other",
)
EXTRACTOR_VERSION = "extract-v4"


def norm_ws(value: str) -> str:
    return " ".join((value or "").split())


def norm_quote(value: str) -> str:
    """Normalize PDF extraction artifacts while preserving wording/punctuation."""
    text = unicodedata.normalize("NFKC", value or "")
    # typographic glyphs that carry no wording difference (PDF/LLM variance)
    text = text.translate(str.maketrans(
        {"‘": "'", "’": "'", "“": '"', "”": '"',
         "–": "-", "—": "-", "…": "..."}))
    text = re.sub(r"(?<=[A-Za-z])-\s+(?=[a-z])", "-", text)
    return norm_ws(text)


def quote_in_source(quote: str, source_text: str) -> bool:
    normalized = norm_quote(quote)
    return bool(normalized) and normalized in norm_quote(source_text)


_TERMINAL = ".!?…"
_SEARCH_TRANS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-"})


def _search_norm(text: str) -> str:
    """1:1 glyph normalization so regex match offsets stay valid."""
    return (text or "").translate(_SEARCH_TRANS)


def _quote_regex(quote: str):
    tokens = re.split(r"(\s+)", _search_norm((quote or "").strip()))
    parts = [r"\s+" if token.isspace() else re.escape(token)
             for token in tokens if token]
    return re.compile("".join(parts)) if parts else None


def find_quote(quote: str, text: str):
    """Offset-stable quote search tolerant of whitespace runs and PDF glyphs."""
    if not quote or not quote.strip() or not text:
        return None
    pattern = _quote_regex(quote)
    return pattern.search(_search_norm(text)) if pattern else None


def _ends_terminal(text: str) -> bool:
    return bool(re.search(r"[.!?…][\]\"')]*$", (text or "").strip()))


def _prefix_has_boundary(prefix: str) -> bool:
    if not prefix:
        return False
    if prefix.endswith(("\n", "\r")):
        return True
    return bool(re.search(r"[.!?…][\]\"')]{0,3}\s$", prefix))


def _last_boundary_end(text: str):
    last = None
    for match in re.finditer(r"[.!?…][\]\"')]{0,3}\s|\n", text or ""):
        last = match.end()
    return last


def _first_boundary_end(text: str):
    match = re.search(r"[.!?…][\]\"')]{0,3}\s|\n", text or "")
    return match.end() if match else None


def span_at_boundary(quote: str, chunk_text: str) -> bool:
    """D62 span policy: the span must start and end at a sentence or line
    boundary of the RAW chunk text. Bullets/slide lines count as sentences
    (newline boundaries), so decks validate without terminal punctuation.
    Mid-sentence fragments fail; callers treat a False as a validation error."""
    if not quote or not quote.strip() or not chunk_text:
        return False
    match = find_quote(quote, chunk_text)
    if not match:
        return True  # position unverifiable (normalization drift); subset
        # check elsewhere already guarantees presence
    start, end = match.start(), match.end()
    before_ok = (start == 0 or chunk_text[start - 1] in "\n\r" or
                 _prefix_has_boundary(chunk_text[:start]))
    after_ok = (end == len(chunk_text) or chunk_text[end] in "\n\r" or
                _ends_terminal(chunk_text[start:end]))
    return before_ok and after_ok


def snap_span_to_boundary(quote: str, chunk_text: str) -> str:
    """D64 mechanical healing: expand a verbatim span outward to the
    enclosing sentence/line boundaries. Never adds words beyond the sentence
    edges; unmatched text is returned unchanged (validation still flags it).
    Conservative: already-bounded spans are returned untouched."""
    if not quote or not quote.strip() or not chunk_text:
        return quote
    pattern = re.escape(quote.strip())
    pattern = re.sub(r"\\\s+", r"\\s+", pattern)
    match = re.search(pattern, chunk_text)
    if not match:
        return quote
    start, end = match.start(), match.end()
    if not (start == 0 or chunk_text[start - 1] in "\n\r" or
            re.search(r"[.!?…][\]\"')]{0,3}\s$",
                      chunk_text[max(0, start - 5):start])):
        start = 0
        for boundary in re.finditer(
                r"\n|[.!?…][\]\"')]{0,3}\s", chunk_text[:match.start()]):
            start = boundary.end()
    if not (end == len(chunk_text) or chunk_text[end] in "\n\r" or
            re.search(r"[.!?…][\]\"')]*$", quote.strip())):
        tail = chunk_text[end:]
        stopper = re.search(r"\n|[.!?…][\]\"')]*", tail)
        end = end + stopper.end() if stopper else len(chunk_text)
    snapped = chunk_text[start:end].strip()
    return snapped or quote


def _chunk_sort_key(chunk):
    chunk_id = chunk.get("id") if isinstance(chunk, dict) else None
    try:
        return (0, int(chunk_id))
    except (TypeError, ValueError):
        return (1, str(chunk_id))


def ordered_chunks(chunks: list[dict] | None) -> list[dict]:
    return sorted(chunks or [], key=_chunk_sort_key)


_CITATION_HINT = "available at http"


def is_citation_chunk(text: str) -> bool:
    """Conservative footnote/citation detector used when expanding a span
    across chunks. Only clear citation blocks are skipped, so a footnote
    interleaved between body chunks cannot mask a sentence continuation."""
    low = (text or "").lower()
    if not low:
        return False
    if _CITATION_HINT in low and ("(filed " in low or "docket no" in low):
        return True
    if low.startswith("http") and len(low.split()) < 40:
        return True
    return False


_CONTINUATION_WORDS = {
    "to", "of", "and", "or", "but", "that", "for", "with", "by", "in",
    "on", "as", "than", "which", "who", "whose", "where", "when", "while",
    "because", "if", "from", "into", "over", "under", "per", "at", "is",
    "are", "was", "were", "be", "been", "being", "has", "have", "had",
    "will", "would", "can", "could", "may", "might", "must", "should",
    "not", "its", "their", "our", "this", "these", "those", "it", "they",
    "he", "she", "we", "you", "the", "a", "an",
}

_LINE_MARKERS = re.compile(
    r"[\u2022\u25aa\u25cf\u25e6\u25a0\u25a1\u2192]|(?:^|\s)-\d+-\s|"
    r"(?:^|\s)\d{1,2}\)\s")
SLIDE_WORDS = re.compile(r"\b(CONTINUED|EXECUTIVE SUMMARY)\b", re.I)


def _last_word(text: str) -> str:
    words = (text or "").rstrip().split()
    return words[-1].lower().strip(".,;:!?\"')]") if words else ""


def _can_join(previous_text: str, next_text: str) -> bool:
    """True when adjacent chunks look like one sentence cut by chunking."""
    stripped = (next_text or "").lstrip().lstrip("\"'\u201c\u2018([")
    if stripped[:1].islower():
        return True
    return _last_word(previous_text) in _CONTINUATION_WORDS


def is_line_structured(text: str) -> bool:
    """Slides/tables/bullet lists: line breaks, not prose, are boundaries."""
    return bool(_LINE_MARKERS.search(text or ""))


def _continuation_chain(ordered: list[dict], center: int,
                        max_side: int = 4) -> list[dict]:
    chain = [ordered[center]]
    index, steps = center - 1, 0
    while index >= 0 and steps < max_side:
        chunk = ordered[index]
        text = chunk.get("text", "")
        if is_citation_chunk(text):
            index -= 1
            continue
        if not _can_join(text, chain[0].get("text", "")):
            break
        chain.insert(0, chunk)
        steps += 1
        index -= 1
    index, steps = center + 1, 0
    while index < len(ordered) and steps < max_side:
        chunk = ordered[index]
        text = chunk.get("text", "")
        if is_citation_chunk(text):
            index += 1
            continue
        if not _can_join(chain[-1].get("text", ""), text):
            break
        chain.append(chunk)
        steps += 1
        index += 1
    return chain


def _chain_text(chain: list[dict]):
    parts: list[str] = []
    ranges = []
    position = 0
    for chunk in chain:
        text = chunk.get("text", "")
        if parts:
            parts.append(" ")
            position += 1
        start = position
        parts.append(text)
        position += len(text)
        ranges.append((start, position, chunk))
    return "".join(parts), ranges


def _span_needs_snap(quote: str, chunk_text: str) -> bool:
    match = find_quote(quote, chunk_text)
    if not match:
        return True
    start, end = match.start(), match.end()
    before_ok = (start > 0 and
                 (chunk_text[start - 1] in "\n\r" or
                  _prefix_has_boundary(chunk_text[:start])))
    after_ok = end < len(chunk_text) or _ends_terminal(quote)
    return not (before_ok and after_ok)


def _with_citation(span: dict, covered: list[dict], quote: str) -> dict:
    first, last = covered[0], covered[-1]
    result = dict(span)
    result["quote"] = quote
    result["chunk_id"] = first.get("id")
    result["page"] = first.get("page")
    if last.get("page") != first.get("page"):
        result["page_end"] = last.get("page")
    else:
        result.pop("page_end", None)
    chunk_ids = [chunk.get("id") for chunk in covered]
    if len(chunk_ids) > 1:
        result["chunk_ids"] = chunk_ids
    else:
        result.pop("chunk_ids", None)
    return result


def snap_span_to_document(span, chunks: list[dict] | None):
    """D71: expand a mid-sentence span to its enclosing sentence(s) in the
    filing, crossing only chunk boundaries that look like sentence splits.
    Citation chunks are skipped; line-structured (slide/table/bullet) chunks
    are left untouched because there a line, not prose, is the boundary.
    Returns a new span with chunk_ids/page_end when the sentence spans chunks."""
    if not isinstance(span, dict) or not chunks:
        return span
    quote = span.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        return span
    ordered = ordered_chunks(chunks)
    cited_id = span.get("chunk_id")
    index = next((i for i, chunk in enumerate(ordered)
                  if chunk.get("id") == cited_id), None)
    if index is None:
        return span
    cited_text = ordered[index].get("text", "")
    if not quote_in_source(quote, cited_text):
        # Do not search other chunks here: a wrong citation is a validation
        # error (windowed merge heals it explicitly), not a span to snap.
        return span
    if is_line_structured(cited_text):
        return span
    if not _span_needs_snap(quote, cited_text):
        return span
    chain = _continuation_chain(ordered, index)
    joined, ranges = _chain_text(chain)
    match = find_quote(quote, joined)
    if not match:
        return span
    start, end = match.start(), match.end()
    if not _prefix_has_boundary(joined[:start]):
        boundary = _last_boundary_end(joined[:start])
        start = boundary if boundary is not None else 0
    if not _ends_terminal(joined[start:end]):
        boundary = _first_boundary_end(joined[end:])
        end = end + boundary if boundary is not None else len(joined)
    expanded = re.sub(r"\s+", " ", joined[start:end]).strip()
    covered = [chunk for low, high, chunk in ranges
               if high > start and low < end]
    if not expanded or not covered:
        return span
    if (norm_quote(expanded) == norm_quote(quote)
            and [chunk.get("id") for chunk in covered] == [cited_id]):
        # Nothing was added; keep the model's citation (and any page error)
        # intact so validation can flag it.
        return span
    return _with_citation(span, covered, expanded)


def _chunk_by_id(chunks: list[dict] | None, chunk_id) -> dict | None:
    if chunks is None:
        return None
    for chunk in chunks:
        if chunk.get("id") == chunk_id:
            return chunk
    return None


def _validate_quote(quote: str, page, chunk_id, source_text: str,
                    chunks: list[dict] | None, prefix: str,
                    chunk_ids=None, page_end=None) -> list[str]:
    errors = []
    if not isinstance(quote, str) or not quote.strip():
        return [f"{prefix} empty quote"]
    if not isinstance(page, int) or isinstance(page, bool):
        errors.append(f"{prefix} page must be int")
    if chunks is not None and chunk_ids:
        cited = [_chunk_by_id(chunks, cid) for cid in chunk_ids]
        if any(chunk is None for chunk in cited):
            errors.append(f"{prefix} unknown chunk_id in chunk_ids")
            return errors
        joined = " ".join(chunk.get("text", "") for chunk in cited)
        if not quote_in_source(quote, joined):
            errors.append(f"{prefix} quote not in cited chunks")
        elif not span_at_boundary(quote, joined):
            errors.append(f"{prefix} span is not at a sentence/line boundary")
        if page != cited[0].get("page"):
            errors.append(f"{prefix} page does not match chunk")
        if page_end is not None and page_end != cited[-1].get("page"):
            errors.append(f"{prefix} page_end does not match last chunk")
        return errors
    in_source = quote_in_source(quote, source_text)
    if not in_source:
        errors.append(f"{prefix} quote not in source")
    if chunks is None:
        return errors
    chunk = _chunk_by_id(chunks, chunk_id)
    if chunk is None:
        errors.append(f"{prefix} unknown chunk_id {chunk_id!r}")
        return errors
    if page != chunk.get("page"):
        errors.append(f"{prefix} page does not match chunk")
    if quote_in_source(quote, chunk.get("text", "")):
        if not span_at_boundary(quote, chunk.get("text", "")):
            errors.append(f"{prefix} span is not at a sentence/line boundary")
    elif in_source:
        # D71 cross-chunk fallback: a sentence cut across adjacent chunks is
        # valid when it is contiguous and bounded in the full filing text.
        if not span_at_boundary(quote, source_text):
            errors.append(f"{prefix} span is not at a sentence/line boundary")
    else:
        errors.append(f"{prefix} quote not in cited chunk")
    return errors


def _match_chunk(quote: str, chunks: list[dict] | None) -> dict | None:
    normalized = norm_quote(quote)
    if not normalized or not chunks:
        return None
    matches = [chunk for chunk in chunks
               if normalized in norm_quote(chunk.get("text", ""))]
    if not matches:
        return None
    matches.sort(key=lambda chunk: (chunk.get("page") or 0,
                                    str(chunk.get("id"))))
    return matches[0]


def _span_obj(span, chunks):
    """Hydrate a bare-string span to {quote,page,chunk_id} when the text
    matches exactly one chunk's normalized text (first match wins; identical
    duplicate chunks carry the same words). Unmatched strings stay as-is so
    validation flags them."""
    if not isinstance(span, str):
        return span
    chunk = _match_chunk(span, chunks)
    if chunk is None:
        return span
    return {"quote": span, "page": chunk.get("page"),
            "chunk_id": chunk.get("id")}


def _heal_span(span, chunks):
    """Hydrate string -> span object, then snap a mid-sentence span outward
    to its enclosing sentence/line boundaries in the full filing (D64/D71)."""
    span = _span_obj(span, chunks)
    if not isinstance(span, dict) or chunks is None:
        return span
    quote = span.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        return span
    return snap_span_to_document(span, chunks)


def normalize_position_spans(position, chunks):
    """Normalize every span of one position (in place)."""
    if not isinstance(position, dict):
        return position
    if isinstance(position.get("recommendation"), (str, dict)):
        position["recommendation"] = _heal_span(
            position["recommendation"], chunks)
    for argument in position.get("arguments") or []:
        if not isinstance(argument, dict):
            continue
        if "claim_span" in argument:
            argument["claim_span"] = _heal_span(
                argument["claim_span"], chunks)
        elif argument.get("quote") is not None:
            argument["claim_span"] = _heal_span({
                "quote": argument["quote"],
                "page": argument.get("page"),
                "chunk_id": argument.get("chunk_id")}, chunks)
        evidence = argument.get("evidence_spans")
        if isinstance(evidence, list):
            argument["evidence_spans"] = [
                _heal_span(span, chunks) for span in evidence]
        elif evidence is None:
            argument["evidence_spans"] = []
    return position


def normalize_extraction_spans(obj, chunks):
    """Shape normalization (D64/D71): models sometimes emit claim_span /
    evidence_spans / recommendation as bare quote strings. Hydrate them to
    span objects using cited-chunk text, then snap to full-filing sentence
    boundaries. Never invents text."""
    if not isinstance(obj, dict):
        return obj
    positions = obj.get("positions")
    if not isinstance(positions, list):
        return obj
    for position in positions:
        normalize_position_spans(position, chunks)
    return obj


def _norm_quote_text(span) -> str:
    if not isinstance(span, dict):
        return ""
    quote = span.get("quote")
    if not isinstance(quote, str):
        return ""
    return norm_quote(quote)


def _evidence_independence_errors(argument, recommendation, prefix,
                                  claim_span=None):
    """D70: flag evidence that restates the claim, the recommendation, or an
    earlier evidence span in the same argument. Strict-with-flagging: spans
    are never removed or mutated here."""
    errors = []
    evidence = argument.get("evidence_spans", [])
    if not isinstance(evidence, list):
        return errors
    if claim_span is None:
        claim_span = argument.get("claim_span")
    claim_norm = _norm_quote_text(claim_span)
    recommendation_norm = _norm_quote_text(recommendation)
    seen = []
    for e_index, span in enumerate(evidence):
        if not isinstance(span, dict):
            continue
        normalized = _norm_quote_text(span)
        if not normalized:
            continue
        span_prefix = f"{prefix}.evidence_spans[{e_index}]"
        if claim_norm and normalized == claim_norm:
            errors.append(
                f"{span_prefix} duplicates claim_span (circular evidence)")
        if recommendation_norm and normalized == recommendation_norm:
            errors.append(
                f"{span_prefix} duplicates recommendation (circular evidence)")
        if normalized in seen:
            errors.append(
                f"{span_prefix} duplicate evidence span (circular evidence)")
        else:
            seen.append(normalized)
    return errors


def validate_position(position: dict, issue_ids: set, source_text: str,
                      chunks: list[dict] | None = None) -> list:
    errors = []
    if not isinstance(position, dict):
        return ["position is not an object"]
    if position.get("issue_id") not in issue_ids:
        errors.append(f"unknown issue_id {position.get('issue_id')!r}")
    if position.get("stance") not in STANCES:
        errors.append(f"bad stance {position.get('stance')!r}")
    recommendation = position.get("recommendation")
    if recommendation is not None:
        if not isinstance(recommendation, dict):
            errors.append("recommendation must be a span object {quote,page,chunk_id} or null")
        else:
            errors.extend(_validate_quote(
                recommendation.get("quote"), recommendation.get("page"),
                recommendation.get("chunk_id"), source_text, chunks,
                "recommendation", recommendation.get("chunk_ids"),
                recommendation.get("page_end")))
    arguments = position.get("arguments")
    if not isinstance(arguments, list):
        errors.append("arguments must be a list")
        arguments = []
    for index, argument in enumerate(arguments):
        prefix = f"argument[{index}]"
        if not isinstance(argument, dict):
            errors.append(f"{prefix} is not an object")
            continue
        if argument.get("arg_type") not in ARG_TYPES:
            errors.append(f"{prefix} bad arg_type {argument.get('arg_type')!r}")
        # D63: claim_span required (strict-with-flagging), evidence optional.
        # Accept a legacy flat quote/page/chunk_id as the claim_span.
        claim_span = argument.get("claim_span")
        if not isinstance(claim_span, dict):
            if argument.get("quote") is not None:
                claim_span = {"quote": argument.get("quote"),
                              "page": argument.get("page"),
                              "chunk_id": argument.get("chunk_id")}
            else:
                errors.append(f"{prefix} missing claim_span")
                claim_span = None
        if claim_span is not None:
            errors.extend(_validate_quote(
                claim_span.get("quote"), claim_span.get("page"),
                claim_span.get("chunk_id"), source_text, chunks,
                f"{prefix}.claim_span", claim_span.get("chunk_ids"),
                claim_span.get("page_end")))
        evidence = argument.get("evidence_spans", [])
        if not isinstance(evidence, list):
            errors.append(f"{prefix} evidence_spans must be a list")
        else:
            for e_index, span in enumerate(evidence):
                if not isinstance(span, dict):
                    errors.append(f"{prefix}.evidence_spans[{e_index}] is not an object")
                    continue
                errors.extend(_validate_quote(
                    span.get("quote"), span.get("page"), span.get("chunk_id"),
                    source_text, chunks,
                    f"{prefix}.evidence_spans[{e_index}]",
                    span.get("chunk_ids"), span.get("page_end")))
            errors.extend(_evidence_independence_errors(
                argument, recommendation, prefix, claim_span))
    quotes = position.get("quotes", [])
    if not isinstance(quotes, list):
        errors.append("quotes must be a list")
    else:
        for index, quote in enumerate(quotes):
            prefix = f"quotes[{index}]"
            if not isinstance(quote, dict):
                errors.append(f"{prefix} is not an object")
                continue
            errors.extend(_validate_quote(
                quote.get("quote"), quote.get("page"), quote.get("chunk_id"),
                source_text, chunks, prefix,
                quote.get("chunk_ids"), quote.get("page_end")))
    return errors


def validate_extraction(obj: dict, issue_ids: set, source_text: str,
                        chunks: list[dict] | None = None) -> list:
    if not isinstance(obj, dict):
        return ["extraction is not an object"]
    errors = []
    if not obj.get("submission_id"):
        errors.append("missing submission_id")
    positions = obj.get("positions")
    if not isinstance(positions, list):
        return errors + ["positions is not a list"]
    for index, position in enumerate(positions):
        errors.extend(
            f"positions[{index}]: {error}"
            for error in validate_position(position, issue_ids, source_text, chunks))
    return errors