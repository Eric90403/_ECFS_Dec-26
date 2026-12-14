#!/usr/bin/env python3
"""Extract the issue/question ontology from a docket's anchor documents (D53/D80).

Supports both numbered FCC NOIs/NPRMs and multi-document Petition + Public Notice
anchors (via --anchor-manifest from lib/anchor_docs.py). Emergent filing topics
must go through review rather than being silently appended. Output is written
under DATA_ROOT/enrichment/<docket>/.
"""
from __future__ import annotations

import argparse
import json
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


def _load_composite_sources(manifest_path: Path | None,
                            source_specs: list[str] | None) -> tuple[str, str, str, str | None]:
    """Return (mode, formatted_prompt_text, combined_raw_text, default_source_doc)."""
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
    return mode, "\n\n".join(blocks), "\n\n".join(raw_parts), default_doc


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
    response = chat(
        messages,
        max_tokens=max_tokens,
        thinking=primary_thinking,
        reasoning_effort=effort,
    )
    try:
        return parse_json(response["content"]), response
    except Exception:
        pass
    response2 = chat(
        messages,
        max_tokens=max_tokens,
        thinking=not primary_thinking,
    )
    return parse_json(response2["content"]), response2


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
    parser.add_argument("--reasoning-effort", default="xhigh")
    parser.add_argument("--max-source-chars", type=int, default=180_000,
                        help="guard against context overflow on huge orders")
    parser.add_argument("--max-tokens", type=int, default=16384)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    out = config.ENRICH_ROOT / args.docket
    out.mkdir(parents=True, exist_ok=True)

    if args.anchor_manifest or args.source:
        mode, prompt_source, raw_source, default_doc = _load_composite_sources(
            args.anchor_manifest, args.source
        )
        print(f"{args.docket}: anchor mode={mode} | source_chars={len(prompt_source):,}")
        if args.max_source_chars and len(prompt_source) > args.max_source_chars:
            print(
                f"  WARN truncating prompt_source from {len(prompt_source):,} "
                f"to {args.max_source_chars:,} chars",
                file=sys.stderr,
            )
            prompt_source = prompt_source[:args.max_source_chars]
        prompt = COMPOSITE_PROMPT.format(
            docket=args.docket,
            mode=mode,
            cats=", ".join(CATEGORIES),
            text=prompt_source,
        )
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
        prompt_source = raw_source[:args.max_source_chars] if args.max_source_chars else raw_source
        prompt = PROMPT.format(cats=", ".join(CATEGORIES), text=prompt_source)

    last_resp = {}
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
    print(f"issues: {len(issues)} | warnings: {len(errors)}")
    for error in errors[:30]:
        print("  WARN", error)
    return 1 if not issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
