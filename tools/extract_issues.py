#!/usr/bin/env python3
"""Extract the issue/question ontology from a docket's anchor documents (D53/D80).

Supports both numbered FCC NOIs/NPRMs and multi-document Petition + Public Notice
anchors (via --anchor-manifest from lib/anchor_docs.py). Emergent filing topics
must go through review rather than being silently appended. Output is written
under DATA_ROOT/enrichment/<docket>/.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.extract_schema import norm_ws, quote_in_source
from lib.llm import chat, parse_json

CATEGORIES = (
    "spectrum", "technology", "interference", "resilience",
    "timing", "economic", "legal", "public_safety",
    "national_security", "broadcast", "carriage", "licensing",
    "standards", "procedural", "other",
)
ROLE_TO_SOURCE = {
    "noi": "noi_question",
    "nprm": "nprm_question",
    "public_notice": "pn_question",
    "petition": "petition_proposal",
}
DEFAULT_NOI_PDF = (config.PROBE_ROOT / "2026-12-04-v2-discovery" /
                   "FCC-25-20A1_NOI.pdf")

PROMPT = """You are extracting the issue/question ontology from an FCC Notice of Inquiry.
Return ONLY JSON: {{"issues":[{{"name":"...","category":"...","noi_para":N,"description":"...","quote":"..."}}]}}
Rules:
- One issue per distinct question/topic the NOI asks about.
- category one of: {cats}.
- noi_para = paragraph number where the issue appears (integer).
- quote = verbatim sentence(s) from the NOI stating the issue.
NOI text:
{text}
"""

COMPOSITE_PROMPT = """You are extracting the structured regulatory issue/proposal ontology for FCC Docket {docket} (mode: {mode}).
Below are the initiating anchor document(s) wrapped in `=== SOURCE [role=..., doc=...] ===` blocks.
- When both a Public Notice and a Petition for Rulemaking are present: use the Public Notice for FCC proceeding framing/questions AND extract every distinct substantive regulatory, technical, spectrum/interference, broadcast/carriage, public-safety, licensing, standards, economic, or legal proposal in the Petition that commenters may support, oppose, or condition.
- Single-polarity framing (CRITICAL for downstream stance extraction): phrase EVERY issue `name` and `description` as a single, unambiguous affirmative policy action, waiver, or regulatory proposition so `support` vs. `oppose` never collide. NEVER use negatively-framed or harm-assertion titles (e.g., "Request to deny...", "Denial of...", "Increased fees...", "Reduction in news quality...") that cause extractors to flip between opposing the underlying proposal vs. opposing a petitioner's claim. When anchor documents include adversarial filings (e.g., Petitions to Deny or Petitions for Stay in transfer-of-control/merger proceedings), frame transaction/waiver issues around approving the underlying application or waiver and append a brief `(support = ...; oppose = ...)` clarification in `description`.
- Skip purely administrative boilerplate (ECFS filing instructions, ex parte rules, Paperwork Reduction Act notices, accessibility contact info).
- Aim for 8 to 25 distinct, non-overlapping substantive issues covering the full debate surface.

Return ONLY JSON:
{{"issues":[{{"name":"...","category":"...","source_role":"public_notice|petition|nprm|noi","source_doc":"...","noi_para":null,"anchor_ref":"...","description":"...","quote":"..."}}]}}

Rules:
- category MUST be one of: {cats}.
- source_role MUST match the `role` in the `=== SOURCE ===` header where `quote` appears.
- source_doc MUST match the `doc` identifier in that `=== SOURCE ===` header.
- noi_para = integer paragraph number ONLY if the source document uses numbered paragraphs (¶ / `12.`); otherwise `null`.
- anchor_ref = human-readable location reference (e.g. `"DA-26-1000 p. 1"`, `"Petition p. 5"`, or `"¶ 14"`). Required whenever `noi_para` is `null`.
- quote = exact verbatim contiguous sentence(s) copied character-for-character from that source document stating the question or proposal. Never paraphrase or combine non-adjacent sentences with `...`.

Anchor documents:
{text}
"""

MAP_PROMPT = """You are extracting candidate regulatory issues/proposals from PART {part_idx} of {total_parts} of the initiating anchor document(s) for FCC Docket {docket} (mode: {mode}).
Below is one contiguous excerpt wrapped in a `=== SOURCE [role=..., doc=..., ...] ===` header.

Instructions:
- Extract every distinct substantive regulatory, technical, operational, spectrum/interference, broadcast/carriage, public-safety, national-security, licensing, standards, compliance, economic, or legal proposal or request for comment in THIS excerpt.
- Skip purely administrative boilerplate: ECFS filing instructions, ex parte rules, Paperwork Reduction Act notices, Initial/Final Regulatory Flexibility Analysis (IRFA/FRFA) boilerplate, lists of commenters or ex parte filings, commissioner statements that merely echo the main text, and bare regulatory/CFR rule text in appendices that merely codifies proposals already discussed in narrative sections.
- If THIS excerpt contains ONLY administrative boilerplate, bare proposed CFR rule text, IRFA/FRFA boilerplate, or ex parte lists with no distinct substantive narrative questions/proposals, return {{"issues": []}}.
- Aim for thorough recall on substantive narrative sections: extract every distinct proposal or request for comment that a commenter could take a separate position on; a downstream synthesis pass will deduplicate across parts.

Return ONLY JSON:
{{"issues":[{{"name":"...","category":"...","source_role":"public_notice|petition|nprm|noi","source_doc":"...","noi_para":null,"anchor_ref":"...","description":"...","quote":"..."}}]}}

Rules:
- category MUST be one of: {cats}.
- source_role MUST match the `role` in the `=== SOURCE ===` header where `quote` appears.
- source_doc MUST match the `doc` identifier in that `=== SOURCE ===` header.
- noi_para = integer paragraph number ONLY if the source document uses numbered paragraphs (¶ / `12.`); otherwise `null`.
- anchor_ref = human-readable location reference (e.g. `"DA-26-1000 p. 1"`, `"Petition p. 5"`, or `"¶ 14"`). Required whenever `noi_para` is `null`.
- quote = exact verbatim contiguous sentence(s) copied character-for-character from THIS excerpt stating the question or proposal. Never paraphrase or combine non-adjacent sentences with `...`.

Excerpt:
{text}
"""

REDUCE_PROMPT = """You are consolidating section-level candidate issues into the final, non-overlapping regulatory issue ontology for FCC Docket {docket} (mode: {mode}).

Below are {cand_count} verbatim-grounded candidate issues extracted across {total_parts} sequential parts covering 100% of the initiating anchor document(s).

Instructions:
- Stanceability test (split vs. merge): Keep two candidates as SEPARATE issues if a commenter could plausibly support one while opposing the other. Only merge true duplicates, high-level Introduction/Background previews of a Discussion proposal, chunk-overlap echoes, or tightly coupled mechanics of the same single proposal. Do NOT collapse distinct substantive proposals into broad umbrella categories just to reduce the issue count.
- Discussion provenance: When merging an early Introduction/Background preview with a detailed Discussion candidate, ALWAYS select the substantive Discussion-section candidate (the narrative paragraph where the proposal or request for comment is developed) as `primary_candidate_id` rather than an introductory overview paragraph.
- Drop appendix and boilerplate echoes: Drop candidates sourced solely from bare proposed CFR/rule text (e.g., `Appendix A`, `§ ...` codifications), Initial/Final Regulatory Flexibility Analyses (`Appendix B`, `IRFA`/`FRFA`), ex parte lists, or purely procedural/administrative boilerplate unless they introduce a substantive regulatory proposal absent from the narrative Discussion.
- Full-document breadth: Represent every distinct stanceable substantive topic across the entire proceeding — do not over-index on early sections at the expense of later sections.
- Single-polarity framing (CRITICAL for downstream stance extraction): Phrase EVERY consolidated issue `name` and `description` as a single, unambiguous affirmative policy action, waiver, or regulatory proposition so `support` vs. `oppose` never collide. NEVER use negatively-framed or harm-assertion titles (e.g., "Request to deny...", "Denial of...", "Increased fees...", "Reduction in news quality...") that cause extractors to flip between opposing the underlying proposal vs. opposing a petitioner's claim. When candidates come from adversarial filings (e.g., Petitions to Deny or Stay), frame transaction/waiver issues around approving the underlying application or waiver and include a brief `(support = ...; oppose = ...)` clarification in `description`.

Return ONLY JSON:
{{"issues":[{{"primary_candidate_id":"C001","merged_candidate_ids":["C001"],"name":"...","category":"...","description":"..."}}]}}

Rules:
- primary_candidate_id MUST be an exact candidate_id from the list below (e.g. `"C001"`). Its exact verbatim quote and document provenance will be preserved automatically.
- merged_candidate_ids = list of all candidate_ids consolidated into this issue (including primary_candidate_id).
- category MUST be one of: {cats}.
- name = concise, clear, specific issue title.
- description = 1–2 sentence summary of the FCC proposal, question, or petitioner ask (synthesizing merged sub-facets if applicable).

Candidates:
{candidates}
"""

_HEADING_RE = re.compile(
    r"(?m)^[ \t]*(?:"
    r"(?:I|II|III|IV|V|VI|VII|VIII|IX|X)+\.\s+\S"
    r"|[A-Z]\.\s+[A-Z]"
    r"|APPENDIX\s+[A-Z0-9]+\b"
    r"|PART\s+\d+\b"
    r")"
)


def _default_role_for_mode(mode: str) -> str:
    if mode == "fcc_rulemaking":
        return "nprm"
    if mode == "public_notice_only":
        return "public_notice"
    if mode == "petition_only":
        return "petition"
    return "noi"


def build_issues(raw, source_text, docket, *, mode: str = "noi",
                 default_source_doc: str | None = None):
    """Validate LLM output, assign issue_ids, return (issues, errors)."""
    issues, errors = [], []
    rows = raw.get("issues", []) if isinstance(raw, dict) else []
    if not isinstance(rows, list):
        return [], ["issues is not a list"]
    for number, row in enumerate(rows, 1):
        issue_id = f"{docket}:I{number:02d}"
        if not isinstance(row, dict):
            errors.append(f"{issue_id}: issue is not an object")
            continue
        if not (row.get("name") or "").strip():
            errors.append(f"{issue_id}: missing name")
            continue
        if row.get("category") not in CATEGORIES:
            errors.append(f"{issue_id}: bad category {row.get('category')!r}")

        noi_para = row.get("noi_para")
        anchor_ref = (row.get("anchor_ref") or "").strip() or None
        if mode == "noi":
            if not isinstance(noi_para, int) or isinstance(noi_para, bool):
                errors.append(f"{issue_id}: noi_para must be int")
            source = "noi_question"
        else:
            if noi_para is not None and (not isinstance(noi_para, int) or isinstance(noi_para, bool)):
                errors.append(f"{issue_id}: noi_para must be int or null")
            if noi_para is None and not anchor_ref:
                errors.append(f"{issue_id}: missing both noi_para and anchor_ref")
            role = (row.get("source_role") or _default_role_for_mode(mode)).strip().lower()
            source = ROLE_TO_SOURCE.get(role, "pn_question")

        if not quote_in_source(row.get("quote", ""), source_text):
            errors.append(f"{issue_id}: quote not in anchor text")

        source_doc = (row.get("source_doc") or default_source_doc or "").strip() or None
        if anchor_ref is None and isinstance(noi_para, int):
            anchor_ref = f"¶ {noi_para}"

        issues.append({
            "issue_id": issue_id,
            "name": row["name"].strip(),
            "category": row.get("category", "other"),
            "noi_para": noi_para,
            "anchor_ref": anchor_ref,
            "description": (row.get("description") or "").strip(),
            "quote": norm_ws(row.get("quote", "")),
            "docket": docket,
            "source": source,
            "source_doc": source_doc,
        })
    return issues, errors


def _load_anchor_docs(
    manifest_path: Path | None,
    source_specs: list[str] | None,
) -> tuple[str, list[dict], str, str, str | None]:
    """Return (mode, docs, formatted_prompt_text, combined_raw_text, default_source_doc)."""
    docs = []
    mode = "manual"
    if manifest_path:
        plan = json.loads(manifest_path.read_text())
        mode = plan.get("mode") or "manual"
        for d in plan.get("documents") or []:
            docs.append({
                "role": d.get("role") or "noi",
                "doc": d.get("doc_number") or d.get("label") or Path(d["text_path"]).stem,
                "label": d.get("label") or d.get("doc_number") or d.get("role"),
                "text": Path(d["text_path"]).read_text(errors="replace"),
            })
    elif source_specs:
        for spec in source_specs:
            role, path_str = spec.split(":", 1)
            p = Path(path_str)
            docs.append({
                "role": role.strip().lower(),
                "doc": p.stem,
                "label": p.stem,
                "text": p.read_text(errors="replace"),
            })
    blocks = []
    raw_parts = []
    for d in docs:
        blocks.append(
            f"=== SOURCE [role={d['role']}, doc={d['doc']}, label={d['label']}] ===\n{d['text']}"
        )
        raw_parts.append(d["text"])
    default_doc = docs[0]["doc"] if len(docs) == 1 else None
    return mode, docs, "\n\n".join(blocks), "\n\n".join(raw_parts), default_doc


def _load_composite_sources(manifest_path: Path | None,
                            source_specs: list[str] | None) -> tuple[str, str, str, str | None]:
    """Return (mode, formatted_prompt_text, combined_raw_text, default_source_doc)."""
    mode, _docs, prompt_text, raw_text, default_doc = _load_anchor_docs(
        manifest_path, source_specs
    )
    return mode, prompt_text, raw_text, default_doc


def split_text_ranges(
    text: str,
    *,
    chunk_chars: int = 120_000,
    overlap_chars: int = 2_000,
) -> list[tuple[int, int]]:
    """Split text into contiguous (start, end) ranges covering 100% of text.

    Prefers structural boundaries (major headings, page breaks, paragraph breaks,
    line breaks) inside the trailing window of each chunk budget.
    """
    n = len(text)
    if chunk_chars <= 0 or n <= chunk_chars:
        return [(0, n)]

    ranges: list[tuple[int, int]] = []
    start = 0
    while start < n:
        limit = min(start + chunk_chars, n)
        if limit == n:
            ranges.append((start, n))
            break

        heading_floor = start + int(chunk_chars * 0.65)
        para_floor = start + int(chunk_chars * 0.50)
        end = limit
        split_at_heading = False

        heading_matches = list(_HEADING_RE.finditer(text, heading_floor, limit))
        if heading_matches:
            end = heading_matches[-1].start()
            split_at_heading = True
        else:
            ff = text.rfind("\f", heading_floor, limit)
            if ff != -1:
                end = ff + 1
            else:
                pp = text.rfind("\n\n", para_floor, limit)
                if pp != -1:
                    end = pp + 2
                else:
                    nl = text.rfind("\n", para_floor, limit)
                    if nl != -1:
                        end = nl + 1

        if end <= start:
            end = limit
        ranges.append((start, end))

        if split_at_heading or overlap_chars <= 0:
            next_start = end
        else:
            eff_overlap = min(overlap_chars, max(0, (end - start) // 4))
            raw_next = max(start + 1, end - eff_overlap)
            # Snap forward to a clean paragraph/line start inside the overlap window
            snap = text.find("\n\n", raw_next, end)
            if snap != -1 and snap + 2 < end:
                next_start = snap + 2
            else:
                snap_nl = text.find("\n", raw_next, end)
                if snap_nl != -1 and snap_nl + 1 < end:
                    next_start = snap_nl + 1
                else:
                    next_start = raw_next
            if next_start <= start:
                next_start = end
        start = next_start

    return ranges


def chunk_anchor_docs(
    docs: list[dict],
    *,
    chunk_chars: int = 120_000,
    overlap_chars: int = 2_000,
) -> list[dict]:
    """Partition anchor documents into prompt-sized chunks covering 100% of every doc."""
    raw_chunks: list[dict] = []
    buf_blocks: list[str] = []
    buf_raw: list[str] = []
    buf_size = 0

    def flush_buf():
        nonlocal buf_blocks, buf_raw, buf_size
        if not buf_blocks:
            return
        raw_chunks.append({
            "prompt_text": "\n\n".join(buf_blocks),
            "raw_text": "\n\n".join(buf_raw),
            "source_chars": sum(len(x) for x in buf_raw),
        })
        buf_blocks, buf_raw, buf_size = [], [], 0

    for d in docs:
        text = d["text"]
        header_base = f"role={d['role']}, doc={d['doc']}, label={d['label']}"
        if len(text) <= chunk_chars:
            block = f"=== SOURCE [{header_base}] ===\n{text}"
            if buf_blocks and buf_size + len(block) + 2 > chunk_chars:
                flush_buf()
            buf_blocks.append(block)
            buf_raw.append(text)
            buf_size += len(block) + 2
            continue

        flush_buf()
        ranges = split_text_ranges(
            text, chunk_chars=chunk_chars, overlap_chars=overlap_chars
        )
        doc_parts = len(ranges)
        for doc_part_idx, (s, e) in enumerate(ranges, 1):
            piece = text[s:e]
            block = (
                f"=== SOURCE [{header_base}, doc_part={doc_part_idx}/{doc_parts}, "
                f"chars={s}..{e}/{len(text)}] ===\n{piece}"
            )
            raw_chunks.append({
                "prompt_text": block,
                "raw_text": piece,
                "source_chars": len(piece),
            })

    flush_buf()
    total = len(raw_chunks)
    for idx, ch in enumerate(raw_chunks, 1):
        ch["part_index"] = idx
        ch["total_parts"] = total
    return raw_chunks


def _parse_issue_response(response: dict) -> dict | None:
    if response.get("finish_reason") == "length":
        return None
    try:
        parsed = parse_json(response.get("content") or "")
    except Exception:
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("issues"), list):
        return parsed
    return None


def _response_diagnostics(response: dict, max_tokens: int) -> str:
    usage = response.get("usage") or {}
    reasoning_tokens = (
        (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    )
    content = (response.get("content") or "")[:120]
    return (
        f"finish_reason={response.get('finish_reason')!r}, "
        f"content_chars={len(response.get('content') or '')}, "
        f"reasoning_chars={len(response.get('reasoning') or '')}, "
        f"reasoning_tokens={reasoning_tokens!r}, max_tokens={max_tokens}, "
        f"content={content!r}"
    )


def _call_llm_with_fallback(prompt: str, max_tokens: int, reasoning_effort: str | None):
    messages = [
        {"role": "system", "content": "You extract structured regulatory ontologies."},
        {"role": "user", "content": prompt},
    ]
    effort = (
        None if not reasoning_effort or str(reasoning_effort).lower() in {"off", "none", "false", "0"}
        else reasoning_effort
    )
    primary_thinking = effort is not None
    response: dict = {}
    token_budget = max_tokens
    primary_budget = max_tokens

    # Reasoning models count hidden reasoning tokens against max_tokens. On large
    # map prompts a high-effort call can finish with finish_reason='length' and
    # an empty content field; retry the same call with an expanded budget before
    # falling back to a different reasoning mode.
    for _ in range(3):
        primary_budget = token_budget
        response = chat(
            messages,
            max_tokens=primary_budget,
            thinking=primary_thinking,
            reasoning_effort=effort,
        )
        parsed = _parse_issue_response(response)
        if parsed is not None:
            return parsed, response
        if response.get("finish_reason") != "length":
            break
        token_budget = min(token_budget * 2, 131_072)

    fallback_budget = max(primary_budget, token_budget)
    response2 = chat(
        messages,
        max_tokens=fallback_budget,
        thinking=not primary_thinking,
    )
    parsed2 = _parse_issue_response(response2)
    if parsed2 is None:
        raise ValueError(
            "LLM JSON missing 'issues' list after fallback "
            f"(primary: {_response_diagnostics(response, primary_budget)}; "
            f"fallback: {_response_diagnostics(response2, fallback_budget)})"
        )
    return parsed2, response2


def _format_candidates_for_reduce(candidates: list[dict]) -> str:
    lines = []
    for c in candidates:
        para = f"¶ {c['noi_para']}" if isinstance(c.get("noi_para"), int) else (c.get("anchor_ref") or "unnumbered")
        lines.append(
            f"- [{c['candidate_id']}] (part {c['part_index']}/{c['total_parts']} | "
            f"role={c['source_role']} | doc={c['source_doc']} | ref={para} | cat={c['category']})\n"
            f"  name: {c['name']}\n"
            f"  description: {c['description']}\n"
            f"  quote: {c['quote']}"
        )
    return "\n".join(lines)


def _resolve_reduced_issues(
    reduced_raw: dict,
    candidates: list[dict],
) -> dict:
    """Resolve Reduce output against grounded map candidates so quotes remain verbatim."""
    by_id = {c["candidate_id"]: c for c in candidates}
    resolved = []
    for row in reduced_raw.get("issues") or []:
        if not isinstance(row, dict):
            continue
        cid = (row.get("primary_candidate_id") or "").strip()
        cand = by_id.get(cid)
        if cand is None:
            # Defensive fallback if LLM emitted direct issue fields without candidate_id
            resolved.append(row)
            continue
        cat = row.get("category")
        if cat not in CATEGORIES:
            cat = cand["category"]
        resolved.append({
            "name": (row.get("name") or cand["name"]).strip(),
            "category": cat,
            "source_role": cand["source_role"],
            "source_doc": cand["source_doc"],
            "noi_para": cand["noi_para"],
            "anchor_ref": cand["anchor_ref"],
            "description": (row.get("description") or cand["description"]).strip(),
            "quote": cand["quote"],
        })
    return {"issues": resolved}


def _extract_map_reduce(
    docket: str,
    mode: str,
    docs: list[dict],
    raw_source: str,
    *,
    default_doc: str | None,
    chunk_chars: int,
    overlap_chars: int,
    workers: int,
    max_tokens: int,
    reasoning_effort: str | None,
) -> tuple[dict, dict, list[dict]]:
    """Run concurrent map extraction across all chunks, then synthesize via reduce."""
    chunks = chunk_anchor_docs(
        docs, chunk_chars=chunk_chars, overlap_chars=overlap_chars
    )
    total_parts = len(chunks)
    cats_str = ", ".join(CATEGORIES)
    print(
        f"  map-reduce: {total_parts} chunks (chunk_chars={chunk_chars:,}, "
        f"overlap={overlap_chars:,}, workers={min(max(1, workers), total_parts)})",
        flush=True,
    )

    def run_map_chunk(ch: dict) -> tuple[int, list[dict]]:
        prompt = MAP_PROMPT.format(
            docket=docket,
            mode=mode,
            part_idx=ch["part_index"],
            total_parts=total_parts,
            cats=cats_str,
            text=ch["prompt_text"],
        )
        parsed, _resp = _call_llm_with_fallback(prompt, max_tokens, reasoning_effort)
        return ch["part_index"], list(parsed.get("issues") or [])

    map_results: dict[int, list[dict]] = {}
    max_workers = max(1, min(workers, total_parts))
    if max_workers == 1:
        for ch in chunks:
            idx, rows = run_map_chunk(ch)
            map_results[idx] = rows
            print(f"    map part {idx}/{total_parts}: {len(rows)} raw candidates", flush=True)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            fut_to_idx = {pool.submit(run_map_chunk, ch): ch["part_index"] for ch in chunks}
            for fut in concurrent.futures.as_completed(fut_to_idx):
                idx, rows = fut.result()
                map_results[idx] = rows
                print(f"    map part {idx}/{total_parts}: {len(rows)} raw candidates", flush=True)

    chunk_by_idx = {ch["part_index"]: ch for ch in chunks}
    total_raw_candidates = 0
    grounded: list[dict] = []
    ungrounded_fallback: list[dict] = []
    default_role = _default_role_for_mode(mode)

    for idx in range(1, total_parts + 1):
        ch = chunk_by_idx[idx]
        for row in map_results.get(idx, []):
            if not isinstance(row, dict):
                continue
            name = (row.get("name") or "").strip()
            if not name:
                continue
            total_raw_candidates += 1
            quote = norm_ws(row.get("quote", ""))
            noi_para = row.get("noi_para")
            if isinstance(noi_para, bool) or (noi_para is not None and not isinstance(noi_para, int)):
                noi_para = None
            anchor_ref = (row.get("anchor_ref") or "").strip() or (
                f"¶ {noi_para}" if isinstance(noi_para, int) else f"part {idx}/{total_parts}"
            )
            cat = row.get("category") if row.get("category") in CATEGORIES else "other"
            role = (row.get("source_role") or default_role).strip().lower()
            sdoc = (row.get("source_doc") or default_doc or "").strip() or None
            item = {
                "part_index": idx,
                "total_parts": total_parts,
                "name": name,
                "category": cat,
                "source_role": role,
                "source_doc": sdoc,
                "noi_para": noi_para,
                "anchor_ref": anchor_ref,
                "description": (row.get("description") or "").strip(),
                "quote": quote,
            }
            if quote and (quote_in_source(quote, ch["raw_text"]) or quote_in_source(quote, raw_source)):
                item["candidate_id"] = f"C{len(grounded) + 1:03d}"
                grounded.append(item)
            else:
                ungrounded_fallback.append(item)

    candidates = grounded
    if not candidates and ungrounded_fallback:
        for i, item in enumerate(ungrounded_fallback, 1):
            item["candidate_id"] = f"C{i:03d}"
        candidates = ungrounded_fallback

    print(
        f"  map complete: {len(grounded)}/{total_raw_candidates} grounded candidates "
        f"across {total_parts} chunks -> running reduce synthesis",
        flush=True,
    )
    if not candidates:
        raise RuntimeError(f"{docket}: map extraction yielded 0 candidates across {total_parts} chunks")

    reduce_prompt = REDUCE_PROMPT.format(
        docket=docket,
        mode=mode,
        cand_count=len(candidates),
        total_parts=total_parts,
        cats=cats_str,
        candidates=_format_candidates_for_reduce(candidates),
    )
    reduced_raw, _reduce_resp = _call_llm_with_fallback(
        reduce_prompt, max_tokens, reasoning_effort
    )
    resolved_raw = _resolve_reduced_issues(reduced_raw, candidates)
    meta = {
        "chunks_total": total_parts,
        "chunks_succeeded": len(map_results),
        "chunk_chars": chunk_chars,
        "overlap_chars": overlap_chars,
        "map_candidates_total": total_raw_candidates,
        "map_candidates_grounded": len(grounded),
    }
    return resolved_raw, meta, candidates


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docket", nargs="?", default="25-110")
    parser.add_argument("--pdf", type=Path, default=DEFAULT_NOI_PDF)
    parser.add_argument("--text", type=Path, default=None,
                        help="existing pdftotext output (default: enrichment/<docket>/noi.txt)")
    parser.add_argument("--anchor-manifest", type=Path, default=None,
                        help="anchor_manifest.json produced by lib/anchor_docs.py")
    parser.add_argument("--source", action="append", default=None,
                        help="explicit ROLE:TEXT_PATH anchor source (repeatable)")
    parser.add_argument("--reasoning-effort", default="high")
    parser.add_argument("--max-source-chars", type=int, default=180_000,
                        help="single-pass char ceiling; larger sources automatically use map-reduce chunking")
    parser.add_argument("--chunk-chars", type=int, default=120_000,
                        help="target chars per map chunk when source exceeds --max-source-chars")
    parser.add_argument("--overlap-chars", type=int, default=2_000,
                        help="overlap chars between adjacent map chunks")
    parser.add_argument("--workers", type=int, default=4,
                        help="parallel LLM workers for map-reduce chunk extraction")
    parser.add_argument("--no-chunk", action="store_true",
                        help="disable map-reduce chunking (fails on oversized sources unless --allow-truncation)")
    parser.add_argument("--allow-truncation", action="store_true",
                        help="with --no-chunk, explicitly permit truncating oversized sources")
    parser.add_argument("--max-tokens", type=int, default=32768,
                        help="completion budget (includes reasoning tokens); "
                             "automatically expanded on finish_reason=length")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    out = config.ENRICH_ROOT / args.docket
    out.mkdir(parents=True, exist_ok=True)

    use_composite = bool(args.anchor_manifest or args.source)
    if use_composite:
        mode, docs, prompt_source, raw_source, default_doc = _load_anchor_docs(
            args.anchor_manifest, args.source
        )
        print(f"{args.docket}: anchor mode={mode} | source_chars={len(prompt_source):,}")
    else:
        mode = "noi"
        default_doc = None
        text_path = args.text or (out / "noi.txt")
        if not text_path.exists():
            if not args.pdf.exists():
                print(f"NOI PDF not found: {args.pdf}", file=sys.stderr)
                return 2
            subprocess.run(["pdftotext", "-layout", str(args.pdf), str(text_path)],
                           check=True)
        raw_source = text_path.read_text(errors="replace")
        prompt_source = raw_source
        docs = [{
            "role": "noi",
            "doc": text_path.stem,
            "label": text_path.stem,
            "text": raw_source,
        }]

    total_chars = len(prompt_source)
    oversized = bool(args.max_source_chars and total_chars > args.max_source_chars)
    truncated = False
    processed_chars = total_chars
    strategy = "single_pass"
    map_meta: dict = {
        "chunks_total": 1,
        "chunks_succeeded": 1,
    }
    map_candidates: list[dict] | None = None
    last_resp = {}

    if oversized and not args.no_chunk:
        strategy = "map_reduce"
        try:
            raw, map_meta, map_candidates = _extract_map_reduce(
                args.docket,
                mode,
                docs,
                raw_source,
                default_doc=default_doc,
                chunk_chars=args.chunk_chars,
                overlap_chars=args.overlap_chars,
                workers=args.workers,
                max_tokens=args.max_tokens,
                reasoning_effort=args.reasoning_effort,
            )
        except Exception as exc:
            print(f"map-reduce issue extraction failed: {exc}", file=sys.stderr)
            return 1
    else:
        if oversized:
            if not args.allow_truncation:
                print(
                    f"ERROR: source_chars ({total_chars:,}) exceeds --max-source-chars "
                    f"({args.max_source_chars:,}) with --no-chunk set. Remove --no-chunk "
                    f"to use full-coverage map-reduce extraction, or pass --allow-truncation.",
                    file=sys.stderr,
                )
                return 1
            print(
                f"  WARN truncating prompt_source from {total_chars:,} "
                f"to {args.max_source_chars:,} chars (--allow-truncation)",
                file=sys.stderr,
            )
            prompt_source = prompt_source[:args.max_source_chars]
            processed_chars = len(prompt_source)
            truncated = True

        if use_composite:
            prompt = COMPOSITE_PROMPT.format(
                docket=args.docket,
                mode=mode,
                cats=", ".join(CATEGORIES),
                text=prompt_source,
            )
        else:
            prompt = PROMPT.format(cats=", ".join(CATEGORIES), text=prompt_source)

        try:
            raw, last_resp = _call_llm_with_fallback(prompt, args.max_tokens, args.reasoning_effort)
        except Exception as exc:
            print(f"could not parse LLM response: {exc}", file=sys.stderr)
            (out / "issues_raw_response.txt").write_text(
                last_resp.get("content", "") + "\n--- REASONING ---\n" +
                last_resp.get("reasoning", "")
            )
            return 1

    issues, errors = build_issues(
        raw, raw_source, args.docket, mode=mode, default_source_doc=default_doc
    )
    (out / "issues.json").write_text(json.dumps(issues, indent=1))
    with (out / "issue_spans.jsonl").open("w") as handle:
        for issue in issues:
            handle.write(json.dumps({
                "issue_id": issue["issue_id"],
                "noi_para": issue["noi_para"],
                "anchor_ref": issue.get("anchor_ref"),
                "source": issue.get("source"),
                "source_doc": issue.get("source_doc"),
                "quote": issue["quote"],
            }) + "\n")

    if map_candidates is not None:
        (out / "issue_candidates_map.json").write_text(
            json.dumps(map_candidates, indent=1)
        )

    coverage_ratio = round(processed_chars / total_chars, 4) if total_chars else 1.0
    issues_meta = {
        "docket": args.docket,
        "mode": mode,
        "strategy": strategy,
        "source_chars": total_chars,
        "processed_chars": processed_chars,
        "coverage_ratio": coverage_ratio,
        "truncated": truncated,
        **map_meta,
        "issues_count": len(issues),
        "warnings_count": len(errors),
    }
    (out / "issues_meta.json").write_text(json.dumps(issues_meta, indent=2))

    print(
        f"issues: {len(issues)} | warnings: {len(errors)} | "
        f"strategy={strategy} | coverage={coverage_ratio:.1%}"
    )
    for error in errors[:30]:
        print("  WARN", error)
    return 1 if not issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
