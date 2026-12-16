"""Windowed extraction helpers (D68): split long filings into bounded
chunk windows, then merge per-window extractions into one filing-level
record. Pure functions; no I/O."""
from __future__ import annotations

from lib.config import LLM_LABEL
from lib.extract_schema import (EXTRACTOR_VERSION, norm_quote, quote_in_source,
                                snap_span_to_document, validate_position)


def window_chunks(chunks: list[dict], budget: int = 20000,
                  overlap: int = 2) -> list[list[dict]]:
    """Split ordered chunks into windows of ~budget chars with `overlap`
    trailing chunks repeated into the next window (cross-boundary context).
    A single chunk larger than the budget gets its own window."""
    windows = []
    current = []
    size = 0
    for chunk in chunks:
        cost = len(chunk.get("text", "")) + 1
        if current and size + cost > budget:
            windows.append(current)
            keep = overlap if overlap and len(current) > overlap else 0
            current = current[-keep:] if keep else []
            size = sum(len(c.get("text", "")) + 1 for c in current)
        current.append(chunk)
        size += cost
    if current:
        windows.append(current)
    return windows


def _claim_key(argument):
    claim = argument.get("claim_span")
    if not isinstance(claim, dict):
        claim = {}
    return (argument.get("arg_type"), claim.get("quote"),
            claim.get("chunk_id"))


def merge_extractions(window_extractions: list[dict], submission_id: str,
                      docket: str, chunks: list[dict],
                      issues: list[dict]) -> dict:
    """Merge per-window extractions into one filing record.

    Positions merge by (issue_id, stance); arguments dedupe by
    (arg_type, claim_span quote, chunk_id); evidence spans dedupe by
    (quote, chunk_id). The same issue with different stances stays as
    separate positions flagged stance_conflict. Validation re-runs against
    the FULL filing text, so a span valid in a window is valid here.
    """
    issue_ids = {issue["issue_id"] for issue in issues}
    norm_chunks = [(chunk, norm_quote(chunk.get("text", "")))
                   for chunk in chunks]

    def heal_citation(span):
        """Repair a mis-cited span when exactly one filing chunk contains it
        (models cite the wrong chunk_id under long-prompt load). Unmatched or
        ambiguous spans are returned unchanged for validation to flag."""
        if not isinstance(span, dict):
            return span
        quote = span.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            return span
        cited = next((chunk for chunk in chunks
                      if chunk.get("id") == span.get("chunk_id")), None)
        if cited is not None and quote_in_source(quote, cited.get("text", "")):
            return span
        normalized = norm_quote(quote)
        matches = [chunk for chunk, text in norm_chunks
                   if normalized and normalized in text]
        if len(matches) == 1:
            return dict(span, chunk_id=matches[0].get("id"),
                        page=matches[0].get("page"))
        return span

    def heal_span(span):
        """Repair a mis-cited span, then snap it to full-filing sentence
        boundaries across chunk cuts (D71)."""
        return snap_span_to_document(heal_citation(span), chunks)

    positions_by_key = {}
    order = []
    for extraction in window_extractions:
        window_index = extraction.get("window_index")
        for position in extraction.get("positions", []):
            key = (position.get("issue_id"), position.get("stance"))
            if key not in positions_by_key:
                positions_by_key[key] = {
                    "issue_id": position.get("issue_id"),
                    "stance": position.get("stance"),
                    "recommendation": position.get("recommendation"),
                    "arguments": [],
                    "windows": [],
                }
                order.append(key)
            merged = positions_by_key[key]
            if window_index is not None and window_index not in merged["windows"]:
                merged["windows"].append(window_index)
            if merged["recommendation"] is None and position.get("recommendation"):
                merged["recommendation"] = position["recommendation"]
            seen = {_claim_key(arg) for arg in merged["arguments"]}
            for argument in position.get("arguments", []):
                akey = _claim_key(argument)
                if akey in seen:
                    continue
                seen.add(akey)
                argument = dict(argument)
                if window_index is not None:
                    argument["window_index"] = window_index
                merged["arguments"].append(argument)
    conflicts = {issue_id for issue_id in issue_ids
                 if len({key[1] for key in order if key[0] == issue_id}) > 1}
    full_source = "\n".join(c.get("text", "") for c in chunks)

    def _prune_position(position: dict) -> dict:
        """Drop only invalid individual spans/arguments from a merged position
        when at least one valid argument survives (prevents 1 bad window span
        from poisoning dozens of valid arguments merged across windows)."""
        if not validate_position(position, issue_ids, full_source, chunks):
            return position
        raw_args = position.get("arguments")
        if not isinstance(raw_args, list) or not raw_args:
            return position
        cand = dict(position)
        pruned_rec = False
        if cand.get("recommendation") is not None:
            rec_probe = {
                "issue_id": cand.get("issue_id"),
                "stance": cand.get("stance"),
                "recommendation": cand.get("recommendation"),
                "arguments": [],
            }
            if validate_position(rec_probe, issue_ids, full_source, chunks):
                cand["recommendation"] = None
                pruned_rec = True
        good_args = []
        pruned_args = 0
        pruned_ev = 0
        for arg in raw_args:
            if not isinstance(arg, dict):
                pruned_args += 1
                continue
            probe = {
                "issue_id": cand.get("issue_id"),
                "stance": cand.get("stance"),
                "recommendation": None,
                "arguments": [arg],
            }
            if not validate_position(probe, issue_ids, full_source, chunks):
                good_args.append(arg)
                continue
            ev_list = arg.get("evidence_spans")
            if isinstance(ev_list, list) and ev_list:
                good_ev = []
                seen_ev = set()
                for ev in ev_list:
                    ev_probe = {
                        "issue_id": cand.get("issue_id"),
                        "stance": cand.get("stance"),
                        "recommendation": None,
                        "arguments": [dict(arg, evidence_spans=[ev])],
                    }
                    if not validate_position(ev_probe, issue_ids, full_source, chunks):
                        ek = (ev.get("chunk_id"), ev.get("quote")) if isinstance(ev, dict) else (None, str(ev))
                        if ek not in seen_ev:
                            seen_ev.add(ek)
                            good_ev.append(ev)
                    else:
                        pruned_ev += 1
                arg2 = dict(arg, evidence_spans=good_ev)
                probe2 = {
                    "issue_id": cand.get("issue_id"),
                    "stance": cand.get("stance"),
                    "recommendation": None,
                    "arguments": [arg2],
                }
                if not validate_position(probe2, issue_ids, full_source, chunks):
                    good_args.append(arg2)
                    continue
            pruned_args += 1
        if not good_args:
            return position
        cand["arguments"] = good_args
        if validate_position(cand, issue_ids, full_source, chunks):
            return position
        if pruned_args or pruned_ev or pruned_rec:
            cand["merge_pruned"] = {
                "arguments": pruned_args,
                "evidence_spans": pruned_ev,
                "recommendation": pruned_rec,
            }
        return cand

    positions = []
    errors = []
    for index, key in enumerate(order):
        position = positions_by_key[key]
        if key[0] in conflicts:
            position["stance_conflict"] = True
        if isinstance(position.get("recommendation"), dict):
            position["recommendation"] = heal_span(
                position["recommendation"])
        for argument in position.get("arguments", []):
            if isinstance(argument.get("claim_span"), dict):
                argument["claim_span"] = heal_span(
                    argument["claim_span"])
            if isinstance(argument.get("evidence_spans"), list):
                argument["evidence_spans"] = [
                    heal_span(span)
                    for span in argument["evidence_spans"]]
        position = _prune_position(position)
        positions.append(position)
        errors.extend(
            f"positions[{index}]: {error}"
            for error in validate_position(position, issue_ids,
                                           full_source, chunks))
    candidates = {}
    for extraction in window_extractions:
        for candidate in extraction.get("candidates", []):
            candidates[(candidate.get("issue_id"),
                        candidate.get("chunk_id"))] = candidate
    extracted_at = max((extraction.get("extracted_at", "")
                        for extraction in window_extractions), default="")
    return {
        "submission_id": submission_id,
        "docket": docket,
        "extractor": LLM_LABEL,
        "extractor_version": EXTRACTOR_VERSION,
        "extracted_at": extracted_at,
        "positions": positions,
        "validation_errors": errors,
        "valid_position_indices": [
            index for index, position in enumerate(positions)
            if not validate_position(position, issue_ids,
                                     full_source, chunks)],
        "candidates": list(candidates.values()),
        "windows": len(window_extractions),
        "stance_conflicts": sorted(conflicts),
    }