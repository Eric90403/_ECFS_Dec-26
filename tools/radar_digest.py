#!/usr/bin/env python3
"""Active Regulatory-Radar Delta Digest Generator (P3.2 / D77).

Generates a deterministic Markdown (and optional JSON) regulatory-radar report
for daily cron or periodic lookbacks:
  1. System health (:8005 /health + validate_graph.py status).
  2. FCC Licensing-Philosophy & Band Policy Drift (UHF 470-608 MHz, Sub-1 GHz,
     NTIA federal-review bands, and all substantive R&O/NPRM/FNPRM/NOI/PN actions,
     automatically excluding W6 Admin Notice / Sunshine noise).
  3. Priority Docket Watch — owner-designated dockets (MB 26-263 5G Broadcast
     Television; MB 25-168 HC2 companion), always listed in full (D81).
  4. New Standard Filings in priority/active dockets with canonical Filer & counsel.
  5. Filer Stance Shifts across filing dates/stages (v2 Position deltas).
  6. Coalition / Joint-Filing Activity (JOINT_MEMBER rollups).
  7. Docket-Less Bureau Actions (EDOCS Daily Digest — WTB / SB / OET / AU, D91).

Usage:
  venv/bin/python tools/radar_digest.py --days 7
  venv/bin/python tools/radar_digest.py --since 2026-01-01 --out /mnt/data/_ECFS_/reports/radar.md
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.graph import run

SUBSTANTIVE_FCC_TYPES = ["R&O", "NPRM", "FNPRM", "NOI", "MO&O / Recon", "PN"]

# Owner-designated priority dockets for the daily radar (D81, 2026-12-13):
# MB 26-263 (5G Broadcast Television — XGN/Tyche Petition, PN DA 26-1000) and
# companion MB 25-168 (HC2 5G Broadcast Petition; consolidation question).
PRIORITY_DOCKETS = ["26-263", "25-168"]
PRIORITY_DOCKET_LABELS = {
    "26-263": "5G Broadcast Television (XGN/Tyche Petition; PN DA 26-1000)",
    "25-168": "HC2 5G Broadcast Petition (companion docket; consolidation question)",
}


def check_api_health(url: str = "http://127.0.0.1:8005/health") -> dict[str, Any]:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read())
            return {"ok": bool(data.get("ok")), "nodes": data.get("nodes"), "error": None}
    except Exception as exc:
        return {"ok": False, "nodes": None, "error": str(exc)}


def check_graph_validation() -> dict[str, Any]:
    script = Path(__file__).resolve().parent / "validate_graph.py"
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        passed = proc.stdout.count("[PASS]")
        failed = proc.stdout.count("[FAIL]")
        return {
            "ok": proc.returncode == 0,
            "passed": passed,
            "failed": failed,
            "summary": "VALIDATION PASSED" if proc.returncode == 0 else "VALIDATION FAILED",
        }
    except Exception as exc:
        return {"ok": False, "passed": 0, "failed": 1, "summary": str(exc)}


def query_policy_drift(since: str) -> list[dict[str, Any]]:
    """Substantive FCC FR actions since `since`, prioritizing focus & NTIA bands."""
    rows = run(
        """
        MATCH (d:Document {doc_source:'fr'})
        WHERE d.date >= $since
          AND d.fcc_doc_type IN $types
        OPTIONAL MATCH (d)-[tb:TOUCHES_BAND]->(b:SpectrumBand)
        OPTIONAL MATCH (d)-[:SIGNALS_PHILOSOPHY]->(lp:LicensingPhilosophy)
        OPTIONAL MATCH (d)-[:IN_PROCEEDING]->(pr:Proceeding)
        WITH d,
             collect(DISTINCT b.band_id) AS bands,
             any(x IN collect(b) WHERE x.priority = 'primary_focus' OR x.ntia_review = true) AS is_priority,
             collect(DISTINCT lp.preferred_label) AS philosophy_signals,
             collect(DISTINCT pr.bureau_id) AS dockets
        WHERE size(bands) > 0 OR size(philosophy_signals) > 0 OR d.amends_allocation_table = true
        RETURN d.date AS date,
               d.fcc_doc_type AS fcc_doc_type,
               d.citation AS citation,
               d.fr_document_number AS fr_document_number,
               d.title AS title,
               d.amends_allocation_table AS amends_2_106,
               is_priority,
               bands,
               philosophy_signals,
               dockets
        ORDER BY is_priority DESC, d.date DESC
        LIMIT 40
        """,
        since=since,
        types=SUBSTANTIVE_FCC_TYPES,
    )
    return [r.data() for r in rows]


def query_new_filings(since: str) -> list[dict[str, Any]]:
    """Recent standard filings with canonical Filer and counsel context."""
    rows = run(
        """
        MATCH (f:Filing {kind:'standard'})-[:FILED_IN]->(p:Proceeding)
        WHERE f.date_submission >= $since
        OPTIONAL MATCH (f)-[:FILED_BY]->(x:Filer)
        OPTIONAL MATCH (f)-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'})
        WHERE lf IS NULL OR lf.norm_key <> ''
        RETURN f.date_submission AS date_submission,
               f.submission_id AS submission_id,
               f.type AS filing_type,
               p.bureau_id AS docket,
               collect(DISTINCT x.canonical_name)[..5] AS filers,
               collect(DISTINCT lf.canonical_name)[..3] AS counsel
        ORDER BY f.date_submission DESC
        LIMIT 50
        """,
        since=since,
    )
    return [r.data() for r in rows]


def query_priority_filings(since: str) -> list[dict[str, Any]]:
    """New standard filings in PRIORITY_DOCKETS — always listed in full in the
    dedicated digest section, independent of the global LIMIT in
    query_new_filings."""
    rows = run(
        """
        MATCH (f:Filing {kind:'standard'})-[:FILED_IN]->(p:Proceeding)
        WHERE f.date_submission >= $since AND p.bureau_id IN $dockets
        OPTIONAL MATCH (f)-[:FILED_BY]->(x:Filer)
        OPTIONAL MATCH (f)-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'})
        WHERE lf IS NULL OR lf.norm_key <> ''
        RETURN p.bureau_id AS docket,
               f.date_submission AS date_submission,
               f.submission_id AS submission_id,
               f.type AS filing_type,
               collect(DISTINCT x.canonical_name)[..5] AS filers,
               collect(DISTINCT lf.canonical_name)[..3] AS counsel
        ORDER BY p.bureau_id ASC, f.date_submission ASC
        LIMIT 100
        """,
        since=since,
        dockets=PRIORITY_DOCKETS,
    )
    return [r.data() for r in rows]


def query_stance_shifts(since: str) -> list[dict[str, Any]]:
    """Detect Filers (rolling up SUCCEEDED_BY predecessors) whose per-filing stance set
    changed across >=2 distinct filings on the same Issue, with >=1 filing since `since`."""
    rows = run(
        """
        MATCH (orig:Filer)-[:TAKES_POSITION]->(pos:Position)-[:ON_ISSUE]->(i:Issue)
        MATCH (fl:Filing)-[:HAS_POSITION]->(pos)
        OPTIONAL MATCH (orig)-[:SUCCEEDED_BY*1..3]->(succ:Filer)
        WHERE succ IS NULL OR NOT (succ)-[:SUCCEEDED_BY]->()
        WITH coalesce(succ, orig) AS modern, i, fl, pos
        ORDER BY fl.date_submission ASC
        WITH modern, i,
             collect({date: fl.date_submission, stage: fl.type, stance: pos.stance, sid: fl.submission_id}) AS seq
        WHERE any(item IN seq WHERE item.date >= $since)
        RETURN modern.canonical_name AS filer,
               modern.norm_key AS norm_key,
               i.issue_id AS issue_id,
               i.name AS issue_name,
               seq
        ORDER BY i.issue_id ASC, modern.canonical_name ASC
        """,
        since=since,
    )
    shifts: list[dict[str, Any]] = []
    for r in rows:
        d = r.data()
        per_filing: dict[str, set[str]] = {}
        for item in d["seq"]:
            if item.get("sid") and item.get("stance"):
                per_filing.setdefault(item["sid"], set()).add(item["stance"])
        distinct_sets = {frozenset(s) for s in per_filing.values()}
        if len(per_filing) > 1 and len(distinct_sets) > 1:
            d["distinct_stances"] = sorted({st for s in per_filing.values() for st in s})
            shifts.append(d)
            if len(shifts) >= 30:
                break
    return shifts


def query_edocs_bureau_actions(since: str) -> list[dict[str, Any]]:
    """Substantive docket-less Bureau actions from EDOCS Daily Digest / Bureau RSS since `since`."""
    rows = run(
        """
        MATCH (d:Document)-[:ISSUED_BY]->(b:Bureau)
        WHERE (d.doc_source = 'edocs' OR d.edocs_enriched = true)
          AND coalesce(d.released_date, substring(d.date, 0, 10)) >= $since
          AND d.fcc_doc_type IN $types
          AND NOT (d)-[:IN_PROCEEDING]->(:Proceeding)
        WITH d,
             collect(DISTINCT coalesce(b.edocs_bureau_code, b.code)) AS bureaus
        WITH d, bureaus,
             any(bc IN bureaus WHERE bc IN ['WTB', 'SB', 'OET', 'AU']) AS is_focus_bureau
        WHERE (
            d.doc_number STARTS WITH 'DA-'
            OR d.doc_number STARTS WITH 'FCC-'
            OR d.fcc_doc_type IN ['R&O', 'MO&O / Recon', 'NPRM', 'FNPRM', 'NOI']
            OR (
                is_focus_bureau
                AND (
                    toUpper(coalesce(d.title, '')) CONTAINS 'ASSIGNMENT OF LICENSE'
                    OR toUpper(coalesce(d.title, '')) CONTAINS 'TRANSFER OF CONTROL'
                )
                AND toUpper(coalesce(d.title, '')) CONTAINS 'ACTION'
                AND NOT toUpper(coalesce(d.title, '')) CONTAINS 'ACCEPTED FOR'
            )
        )
        RETURN coalesce(d.released_date, substring(d.date, 0, 10)) AS released_date,
               d.doc_number AS doc_number,
               d.doc_type AS doc_type,
               d.fcc_doc_type AS fcc_doc_type,
               d.report_number AS report_number,
               d.title AS title,
               d.synopsis AS synopsis,
               coalesce(d.file_numbers, []) AS file_numbers,
               bureaus,
               is_focus_bureau
        ORDER BY is_focus_bureau DESC, released_date DESC, d.doc_number ASC
        LIMIT 30
        """,
        since=since,
        types=SUBSTANTIVE_FCC_TYPES,
    )
    return [r.data() for r in rows]


def query_coalition_activity(since: str) -> list[dict[str, Any]]:
    """Recent joint filings by coalitions (rolled up to JOINT_MEMBER parties)."""
    rows = run(
        """
        MATCH (coal:Filer)-[:JOINT_MEMBER]->(member:Filer)
        MATCH (fl:Filing {kind:'standard'})-[:FILED_BY]->(coal)
        WHERE fl.date_submission >= $since
        MATCH (fl)-[:FILED_IN]->(p:Proceeding)
        RETURN fl.date_submission AS date_submission,
               fl.submission_id AS submission_id,
               coal.canonical_name AS coalition,
               collect(DISTINCT member.canonical_name) AS members,
               collect(DISTINCT p.bureau_id) AS dockets
        ORDER BY fl.date_submission DESC
        LIMIT 25
        """,
        since=since,
    )
    return [r.data() for r in rows]


def render_markdown(report: dict[str, Any]) -> str:
    h = report["health"]
    api_s = f"OK ({h['api']['nodes']:,} nodes)" if h["api"]["ok"] else f"DOWN ({h['api']['error']})"
    val_s = f"{h['validation']['summary']} ({h['validation']['passed']} pass / {h['validation']['failed']} fail)"

    lines = [
        f"# ECFS Active Regulatory Radar Digest",
        f"",
        f"- **Generated (UTC):** {report['generated_at_utc']}",
        f"- **Window since:** `{report['since']}`",
        f"- **Research API (`:8005`):** {api_s}",
        f"- **Graph Invariants (`validate_graph.py`):** {val_s}",
        f"",
        f"---",
        f"",
        f"## 1. FCC Licensing-Philosophy & Band Policy Drift ({len(report['policy_drift'])})",
        f"",
    ]
    if not report["policy_drift"]:
        lines.append("_No substantive band/philosophy FR actions in this window._")
    else:
        for d in report["policy_drift"]:
            flag = " **[PRIORITY/NTIA]**" if d.get("is_priority") else ""
            a2106 = " `§2.106`" if d.get("amends_2_106") else ""
            bands = ", ".join(d.get("bands") or []) or "—"
            phils = ", ".join(d.get("philosophy_signals") or []) or "—"
            dks = ", ".join(d.get("dockets") or []) or "—"
            cite = d.get("citation") or d.get("fr_document_number") or "FR"
            lines.append(
                f"- **{d['date']}** `{d['fcc_doc_type']}` ({cite}){flag}{a2106}: {d['title']}\n"
                f"  - Bands: `{bands}` · Philosophy: {phils} · Dockets: `{dks}`"
            )

    pf = report.get("priority_filings") or []
    lines += [
        f"",
        f"## 2. Priority Docket Watch ({len(pf)})",
        f"",
        f"_Owner-designated dockets — listed in full, independent of the global filing cap._",
        f"",
    ]
    by_docket: dict[str, list[dict[str, Any]]] = {d: [] for d in PRIORITY_DOCKETS}
    for f in pf:
        by_docket.setdefault(f["docket"], []).append(f)
    for d in PRIORITY_DOCKETS:
        label = PRIORITY_DOCKET_LABELS.get(d, "")
        lines += [f"### MB {d} — {label}", f""]
        rows = by_docket.get(d, [])
        if not rows:
            lines.append("_No new standard filings in this window._")
        else:
            for f in rows:
                filers = ", ".join(f.get("filers") or []) or "(unattributed)"
                counsel = f" · Counsel: {', '.join(f['counsel'])}" if f.get("counsel") else ""
                lines.append(
                    f"- **{str(f['date_submission'])[:10]}** `{f['filing_type']}` "
                    f"(`{f['submission_id']}`): **{filers}**{counsel}"
                )
        lines.append(f"")

    lines += [
        f"",
        f"## 3. New Standard Filings ({len(report['new_filings'])})",
        f"",
    ]
    if not report["new_filings"]:
        lines.append("_No new standard filings in this window._")
    else:
        for f in report["new_filings"][:25]:
            filers = ", ".join(f.get("filers") or []) or "(unattributed)"
            counsel = f" · Counsel: {', '.join(f['counsel'])}" if f.get("counsel") else ""
            lines.append(
                f"- **{str(f['date_submission'])[:10]}** Docket `{f['docket']}` "
                f"(`{f['submission_id']}`, {f['filing_type']}): **{filers}**{counsel}"
            )

    lines += [
        f"",
        f"## 4. Filer Stance Shifts Across Filings ({len(report['stance_shifts'])})",
        f"",
    ]
    if not report["stance_shifts"]:
        lines.append("_No multi-stance shifts detected on enriched issues._")
    else:
        for s in report["stance_shifts"]:
            seq_str = " → ".join(f"{x['stance']} ({str(x['date'])[:10]}, `{x['sid']}`)" for x in s["seq"])
            lines.append(f"- **{s['filer']}** on `{s['issue_id']}` ({s['issue_name']}): {seq_str}")

    lines += [
        f"",
        f"## 5. Coalition / Joint-Filing Activity ({len(report['coalition_activity'])})",
        f"",
    ]
    if not report["coalition_activity"]:
        lines.append("_No joint coalition filings in this window._")
    else:
        for c in report["coalition_activity"]:
            members = ", ".join(c.get("members") or [])
            dks = ", ".join(c.get("dockets") or [])
            lines.append(
                f"- **{str(c['date_submission'])[:10]}** `{c['submission_id']}` "
                f"(Dockets `{dks}`): **{c['coalition']}** — members: {members}"
            )

    edocs_actions = report.get("edocs_bureau_actions") or []
    lines += [
        f"",
        f"## 6. Docket-Less Bureau Actions (EDOCS Daily Digest — WTB / SB / OET / AU) ({len(edocs_actions)})",
        f"",
    ]
    if not edocs_actions:
        lines.append("_No substantive docket-less EDOCS Bureau actions in this window._")
    else:
        for ea in edocs_actions:
            burs = ", ".join(ea.get("bureaus") or []) or "FCC"
            rep = f" · Report No. `{ea['report_number']}`" if ea.get("report_number") else ""
            fns = ea.get("file_numbers") or []
            fn_str = ""
            if fns:
                shown = ", ".join(fns[:4])
                more = f" (+{len(fns) - 4} more)" if len(fns) > 4 else ""
                fn_str = f" · ULS File Nos: `{shown}`{more}"
            syn = f"\n  - {ea['synopsis']}" if ea.get("synopsis") else ""
            lines.append(
                f"- **{ea['released_date']}** `{ea['doc_number']}` (`{ea['doc_type']}`, {burs}){rep}{fn_str}: "
                f"{ea['title']}{syn}"
            )

    return "\n".join(lines) + "\n"


def generate_report(since: str, skip_validate: bool = False) -> dict[str, Any]:
    api_h = check_api_health()
    val_h = (
        {"ok": True, "passed": 0, "failed": 0, "summary": "skipped (--skip-validate)"}
        if skip_validate
        else check_graph_validation()
    )
    return {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "since": since,
        "health": {"api": api_h, "validation": val_h},
        "policy_drift": query_policy_drift(since),
        "priority_filings": query_priority_filings(since),
        "new_filings": query_new_filings(since),
        "stance_shifts": query_stance_shifts(since),
        "coalition_activity": query_coalition_activity(since),
        "edocs_bureau_actions": query_edocs_bureau_actions(since),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=int, default=7, help="Lookback days (ignored if --since is set)")
    ap.add_argument("--since", help="Explicit ISO date YYYY-MM-DD")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--out", type=Path, help="Optional output file path")
    ap.add_argument("--skip-validate", action="store_true", help="Skip running validate_graph.py")
    args = ap.parse_args()

    since = args.since or (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime("%Y-%m-%d")
    report = generate_report(since, skip_validate=args.skip_validate)
    rendered = json.dumps(report, indent=2) if args.format == "json" else render_markdown(report)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
        print(f"wrote radar digest -> {args.out}")
    else:
        print(rendered)

    return 0 if (report["health"]["api"]["ok"] and report["health"]["validation"]["ok"]) else 1


if __name__ == "__main__":
    sys.exit(main())
