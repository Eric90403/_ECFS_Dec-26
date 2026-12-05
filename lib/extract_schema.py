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
    "resilience", "other",
)
EXTRACTOR_VERSION = "extract-v1"


def norm_ws(value: str) -> str:
    return " ".join((value or "").split())


def norm_quote(value: str) -> str:
    """Normalize PDF extraction artifacts while preserving wording/punctuation."""
    text = unicodedata.normalize("NFKC", value or "")
    text = re.sub(r"(?<=[A-Za-z])-\s+(?=[a-z])", "-", text)
    return norm_ws(text)


def quote_in_source(quote: str, source_text: str) -> bool:
    normalized = norm_quote(quote)
    return bool(normalized) and normalized in norm_quote(source_text)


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
    if recommendation is not None and (
            not isinstance(recommendation, str) or not recommendation.strip()):
        errors.append("recommendation must be non-empty string or null")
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
        if not (argument.get("claim") or "").strip():
            errors.append(f"{prefix} empty claim")
        errors.extend(_validate_quote(
            argument.get("quote"), argument.get("page"),
            argument.get("chunk_id"), source_text, chunks, prefix))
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
    confidence = position.get("confidence")
    if (not isinstance(confidence, (int, float)) or isinstance(confidence, bool)
            or not 0 <= confidence <= 1):
        errors.append("confidence must be 0..1")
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