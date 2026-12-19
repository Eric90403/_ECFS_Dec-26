"""Shared deterministic certified spectrum-term matcher (D88).

Single source of truth for Phase 3 extraction and the Phase 4 API query path.
Matches only certified taxonomy terms (Level 2+ bands, sub-bands, blocks) using
certified synonyms/channel aliases and numeric MHz/GHz ranges. Ambiguous aliases
(`UHF`, `S-band`, `2.3 GHz`, ...) are guarded rather than matched blindly.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from lib.taxonomy import TAXONOMY_DIR, band_ranges, load_all_facets, term_levels

EXTRACTOR_VERSION = "spectrum-mention-v1"
METHOD_NUMERIC = "numeric_range"
METHOD_CHANNEL = "channel_alias"
METHOD_SYNONYM = "synonym_alias"
METHOD_METADATA = "metadata_mention"
REVIEW_STATUS = "heuristic"

DASH_CHARS = "-‐‑‒–—―−"
_NORM_TRANS = {
    ord(ch): ord(ch.lower()) for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
}
_NORM_TRANS.update({ord(ch): ord("-") for ch in DASH_CHARS})
AMBIGUOUS_ALIASES = {
    "uhf",
    "s-band",
    "s band",
    "2.3 ghz",
    "2.3ghz",
}

FREQ_RANGE_RE = re.compile(
    r"(?<![\d.])(?P<lo>\d+(?:,\d{3})?(?:\.\d+)?)\s*"
    r"(?P<u1>kHz|MHz|GHz)?\s*"
    r"(?:[-–—−]|to\s+)\s*"
    r"(?P<hi>\d+(?:,\d{3})?(?:\.\d+)?)\s*"
    r"(?P<u2>kHz|MHz|GHz)\b",
    re.I,
)
CHANNEL_RANGE_PARSE_RE = re.compile(
    r"(?:Channels?|Ch\.?)\s*(\d+)\s*[-–—−]\s*(\d+)", re.I
)
CHANNEL_SINGLE_PARSE_RE = re.compile(
    r"(?:Channel|Ch\.?)\s*(\d+)(?!\s*[-–—−]\s*\d)\b", re.I
)
SINGLE_CHANNEL_MENTION_RE = re.compile(
    r"\b(?:Channel|Ch\.?)\s*(?P<num>\d{1,3})\b", re.I
)
CHANNEL_HINT_RE = re.compile(r"\b(?:Channel|Ch\.?)\s*\d", re.I)

METHOD_PRIORITY = {
    METHOD_NUMERIC: 3,
    METHOD_CHANNEL: 2,
    METHOD_SYNONYM: 1,
}


def _norm_alias_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _to_mhz(value: float, unit: str) -> float:
    u = unit.lower()
    if u == "khz":
        return value / 1000.0
    if u == "ghz":
        return value * 1000.0
    return value


def _normalize_literal(text: str) -> str:
    return text.translate(_NORM_TRANS)


def _channel_range_literals(lo: int, hi: int) -> list[str]:
    return [
        f"TV Channels {lo}-{hi}",
        f"TV Channel {lo}-{hi}",
        f"Channels {lo}-{hi}",
        f"Channel {lo}-{hi}",
        f"Ch. {lo}-{hi}",
        f"Ch {lo}-{hi}",
    ]


def _overlaps(a_lo: float, a_hi: float | None, b_lo: float, b_hi: float | None) -> bool:
    if a_hi is not None and a_hi <= b_lo:
        return False
    if b_hi is not None and b_hi <= a_lo:
        return False
    return True


def _spans_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a["start"] < b["end"] and b["start"] < a["end"]


def context_span(text: str, start: int, end: int, radius: int = 180) -> str:
    """Return a deterministic verbatim substring of text around [start, end)."""
    ws = max(0, start - radius)
    we = min(len(text), end + radius)
    if ws > 0:
        sp = text.find(" ", ws)
        if sp != -1 and sp < start:
            ws = sp + 1
    if we < len(text):
        sp = text.rfind(" ", end, we)
        if sp != -1 and sp > end:
            we = sp
    return text[ws:we].strip()


def make_mention_id(
    submission_id: str,
    term_id: str,
    chunk_id: Any,
    start: int,
    end: int,
    method: str,
    docket: str | None = None,
) -> str:
    raw = f"{docket or ''}|{submission_id}|{term_id}|{chunk_id}|{start}|{end}|{method}"
    return "spec:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


class SpectrumMatcher:
    """Deterministic matcher over certified spectrum taxonomy terms."""

    def __init__(self, terms: list[dict[str, Any]] | None = None,
                 taxonomy_dir=TAXONOMY_DIR):
        if terms is None:
            terms = load_all_facets(taxonomy_dir)["spectrum_bands"]["terms"]
        self.all_terms = terms
        levels = term_levels(terms)
        self.levels = levels
        self.terms_by_id = {t["id"]: t for t in terms if isinstance(t, dict) and t.get("id")}
        self.parent = {t["id"]: t.get("parent") for t in terms if t.get("id")}
        self.match_terms = [
            t for t in terms
            if t.get("id") in self.levels
            and self.levels[t["id"]] >= 2
            and t.get("status") == "certified"
        ]
        self._ranges = {
            t["id"]: band_ranges(t)
            for t in self.match_terms
            if t.get("min_mhz") is not None
        }
        self._build_aliases()

    def _build_aliases(self) -> None:
        alias_entries: list[tuple[str, str]] = []
        channel_candidates: dict[int, list[tuple[int, str]]] = {}
        seen_entries: set[tuple[str, str]] = set()
        for term in self.match_terms:
            tid = term["id"]
            for raw_syn in term.get("synonyms") or []:
                syn = str(raw_syn).strip()
                if not syn:
                    continue
                key = _norm_alias_key(syn)
                if key not in AMBIGUOUS_ALIASES:
                    lit = _normalize_literal(syn)
                    if lit and (lit, tid) not in seen_entries:
                        alias_entries.append((lit, tid))
                        seen_entries.add((lit, tid))
                for m in CHANNEL_RANGE_PARSE_RE.finditer(syn):
                    lo, hi = int(m.group(1)), int(m.group(2))
                    if lo <= hi:
                        for n in range(lo, hi + 1):
                            channel_candidates.setdefault(n, []).append((hi - lo, tid))
                        for lit in _channel_range_literals(lo, hi):
                            lit = _normalize_literal(lit)
                            if (lit, tid) not in seen_entries:
                                alias_entries.append((lit, tid))
                                seen_entries.add((lit, tid))
                for m in CHANNEL_SINGLE_PARSE_RE.finditer(syn):
                    n = int(m.group(1))
                    channel_candidates.setdefault(n, []).append((0, tid))
        self._channel_map: dict[int, str] = {}
        for n, cands in channel_candidates.items():
            cands.sort(key=lambda x: (x[0], x[1]))
            self._channel_map[n] = cands[0][1]

        # Longest certified aliases first (deterministic; literal find + boundary check).
        alias_entries.sort(key=lambda x: (-len(x[0]), x[1], x[0]))
        self._literal_aliases = alias_entries

    def _numeric_matches(self, lo: float, hi: float) -> list[tuple[str, float]]:
        if hi <= lo:
            return []
        containing: list[tuple[float, str]] = []
        for tid, intervals in self._ranges.items():
            for ilo, ihi in intervals:
                if ilo <= lo and (ihi is None or hi <= ihi):
                    width = (ihi - ilo) if ihi is not None else float("inf")
                    containing.append((width, tid))
        if containing:
            min_width = min(w for w, _ in containing)
            tids = sorted({tid for w, tid in containing if w == min_width})
            return [(tid, 0.95) for tid in tids]
        mention_width = hi - lo
        if mention_width <= 0:
            return []
        overlapping: list[str] = []
        for tid, intervals in self._ranges.items():
            overlap = 0.0
            for ilo, ihi in intervals:
                top = hi if ihi is None else min(hi, ihi)
                bottom = max(lo, ilo)
                if top > bottom:
                    overlap += top - bottom
            if overlap > 0 and (overlap / mention_width) >= 0.4:
                overlapping.append(tid)
        if not overlapping:
            return []
        overlap_set = set(overlapping)
        tops = [tid for tid in overlapping if self.parent.get(tid) not in overlap_set]
        if not tops:
            tops = overlapping
        return [(tid, 0.85) for tid in sorted(set(tops))]

    def _dedupe(self, matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_term: dict[str, list[dict[str, Any]]] = {}
        for m in matches:
            by_term.setdefault(m["term_id"], []).append(m)
        selected: list[dict[str, Any]] = []
        for tid, items in by_term.items():
            items.sort(key=lambda m: (
                -(m["end"] - m["start"]),
                -METHOD_PRIORITY.get(m["method"], 0),
                m["start"],
            ))
            kept: list[dict[str, Any]] = []
            for m in items:
                if any(_spans_overlap(m, k) for k in kept):
                    continue
                kept.append(m)
            selected.extend(kept)
        # Drop a shorter match fully contained in a longer match of another term
        # (e.g. parent alias "WCS" inside "WCS Block C").
        final: list[dict[str, Any]] = []
        for m in selected:
            mlen = m["end"] - m["start"]
            contained = any(
                o["term_id"] != m["term_id"]
                and o["start"] <= m["start"]
                and o["end"] >= m["end"]
                and (o["end"] - o["start"]) > mlen
                for o in selected
            )
            if not contained:
                final.append(m)
        final.sort(key=lambda m: (m["start"], m["term_id"]))
        return final

    def match_text(self, text: str) -> list[dict[str, Any]]:
        """Return deterministic certified-term matches for text."""
        if not text or not text.strip():
            return []
        matches: list[dict[str, Any]] = []

        # 1. Numeric MHz/GHz ranges
        for m in FREQ_RANGE_RE.finditer(text):
            unit2 = m.group("u2")
            unit1 = m.group("u1") or unit2
            try:
                lo = _to_mhz(float(m.group("lo").replace(",", "")), unit1)
                hi = _to_mhz(float(m.group("hi").replace(",", "")), unit2)
            except ValueError:
                continue
            for tid, conf in self._numeric_matches(lo, hi):
                matches.append({
                    "term_id": tid,
                    "matched_text": m.group(0),
                    "start": m.start(),
                    "end": m.end(),
                    "method": METHOD_NUMERIC,
                    "confidence": conf,
                })

        # 2. Certified synonyms/channel-range aliases (literal find + boundaries)
        norm_text = _normalize_literal(text)
        nlen = len(norm_text)
        for lit, tid in self._literal_aliases:
            pos = norm_text.find(lit)
            while pos != -1:
                end = pos + len(lit)
                before_ok = pos == 0 or not norm_text[pos - 1].isalnum()
                after_ok = end == nlen or not norm_text[end].isalnum()
                if before_ok and after_ok:
                    matched = text[pos:end]
                    method = (
                        METHOD_CHANNEL if CHANNEL_HINT_RE.search(matched)
                        else METHOD_SYNONYM
                    )
                    matches.append({
                        "term_id": tid,
                        "matched_text": matched,
                        "start": pos,
                        "end": end,
                        "method": method,
                        "confidence": 0.9,
                    })
                    pos = norm_text.find(lit, end)
                else:
                    pos = norm_text.find(lit, pos + 1)

        # 3. Single channel-number mentions mapped via certified channel ranges
        for m in SINGLE_CHANNEL_MENTION_RE.finditer(text):
            n = int(m.group("num"))
            tid = self._channel_map.get(n)
            if not tid:
                continue
            matches.append({
                "term_id": tid,
                "matched_text": m.group(0),
                "start": m.start(),
                "end": m.end(),
                "method": METHOD_CHANNEL,
                "confidence": 0.9,
            })

        for m in matches:
            m["evidence_span"] = context_span(text, m["start"], m["end"])
        return self._dedupe(matches)

    def resolve_term_ids(self, term_id: str) -> list[str]:
        """Return term_id plus certified descendants (Phase 4 API helper)."""
        if term_id not in self.terms_by_id:
            return []
        out = [term_id]
        for tid in sorted(self.terms_by_id):
            if tid == term_id:
                continue
            cur = self.parent.get(tid)
            seen = {tid}
            while cur is not None and cur not in seen:
                if cur == term_id:
                    out.append(tid)
                    break
                seen.add(cur)
                cur = self.parent.get(cur)
        return out
