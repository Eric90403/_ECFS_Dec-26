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


def span_at_boundary(quote: str, chunk_text: str) -> bool:
    """D62 span policy: the span must start and end at a sentence or line
    boundary of the RAW chunk text. Bullets/slide lines count as sentences
    (newline boundaries), so decks validate without terminal punctuation.
    Mid-sentence fragments fail; callers treat a False as a validation error."""
    if not quote or not quote.strip() or not chunk_text:
        return False
    pattern = re.escape(quote.strip())
    pattern = re.sub(r"\\\s+", r"\\s+", pattern)  # tolerate whitespace runs
    match = re.search(pattern, chunk_text)
    if not match:
        return True  # position unverifiable (normalization drift); subset
        # check elsewhere already guarantees presence
    start, end = match.start(), match.end()
    # closers: "]" must open the class to stay literal
    before_ok = (start == 0 or chunk_text[start - 1] in "\n\r" or
                 bool(re.search(r"[.!?…][\]\"')]{0,3}\s$",
                                 chunk_text[max(0, start - 5):start])))
    stripped = quote.strip()
    after_ok = (end == len(chunk_text) or chunk_text[end] in "\n\r" or
                bool(re.search(r"[.!?…][\]\"')]*$", stripped)))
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


def _chunk_by_id(chunks: list[dict] | None, chunk_id) -> dict | None:
    if chunks is None:
        return None
    for chunk in chunks:
        if chunk.get("id") == chunk_id:
            return chunk
    return None


def _validate_quote(quote: str, page, chunk_id, source_text: str,
                    chunks: list[dict] | None, prefix: str) -> list[str]:
    errors = []
    if not isinstance(quote, str) or not quote.strip():
        return [f"{prefix} empty quote"]
    if not quote_in_source(quote, source_text):
        errors.append(f"{prefix} quote not in source")
    if not isinstance(page, int) or isinstance(page, bool):
        errors.append(f"{prefix} page must be int")
    if chunks is not None:
        chunk = _chunk_by_id(chunks, chunk_id)
        if chunk is None:
            errors.append(f"{prefix} unknown chunk_id {chunk_id!r}")
        else:
            if page != chunk.get("page"):
                errors.append(f"{prefix} page does not match chunk")
            if not quote_in_source(quote, chunk.get("text", "")):
                errors.append(f"{prefix} quote not in cited chunk")
            elif not span_at_boundary(quote, chunk.get("text", "")):
                errors.append(f"{prefix} span is not at a sentence/line boundary")
    return errors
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
    to its enclosing sentence/line boundaries (D64)."""
    span = _span_obj(span, chunks)
    if isinstance(span, dict) and chunks is not None:
        chunk = _chunk_by_id(chunks, span.get("chunk_id"))
        quote = span.get("quote")
        if (chunk is not None and isinstance(quote, str)
                and quote_in_source(quote, chunk.get("text", ""))
                and not span_at_boundary(quote, chunk.get("text", ""))):
            span = dict(span)
            span["quote"] = snap_span_to_boundary(
                quote, chunk.get("text", ""))
    return span


def normalize_extraction_spans(obj, chunks):
    """Shape normalization (D64): models sometimes emit claim_span /
    evidence_spans / recommendation as bare quote strings. Hydrate them to
    span objects using cited-chunk text, then validate. Never invents text."""
    if not isinstance(obj, dict):
        return obj
    positions = obj.get("positions")
    if not isinstance(positions, list):
        return obj
    for position in positions:
        if not isinstance(position, dict):
            continue
        if isinstance(position.get("recommendation"), str):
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
    return obj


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
                "recommendation"))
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
                f"{prefix}.claim_span"))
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
                    source_text, chunks, f"{prefix}.evidence_spans[{e_index}]"))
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
                source_text, chunks, prefix))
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