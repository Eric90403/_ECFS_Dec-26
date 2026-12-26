#!/usr/bin/env python3
"""Graph validation suite — invariants as code, not prose (D34).

Every rule a script can evaluate lives here; run before trusting a load.
Exit 0 = all pass; nonzero = at least one FAIL line (loud, never silent).
Offline: reconciles against raw caches + schema only, no API calls.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.edocs import EDOCS_DOC_NUMBER_RE, ISO_DATE_RE, SHA256_HEX_RE, normalize_doc_number, sha256_file
from lib.graph import driver, run
from lib.normalize import is_junk_lawfirm
from lib.registry import v2_parity_mismatches
from lib.text_hash import text_hash

FAILURES: list[str] = []

def check(name: str, ok: bool, detail: str) -> None:
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name} — {detail}")
    if not ok:
        FAILURES.append(name)

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pending-v2-enriched",
        action="append",
        default=[],
        metavar="DOCKET",
        help="treat DOCKET as pending v2 enrichment for W20 (onboarding "
             "validation before the registry flag is persisted); repeatable",
    )
    args = parser.parse_args(argv)

    # W1: Bureau layer
    nb = run("MATCH (b:Bureau) RETURN count(b) AS c")[0]["c"]
    check("W1 bureau-nodes", nb > 0, f"{nb} Bureau nodes")
    na = run("MATCH ()-[r:ADMINISTERED_BY]->() RETURN count(r) AS c")[0]["c"]
    check("W1 administered-by", na > 0, f"{na} ADMINISTERED_BY edges")

    # W2: staff uploads are not party filings
    s = run("MATCH (:Filing {is_staff_upload:1})-[r:FILED_BY]->() "
            "RETURN count(r) AS c")[0]["c"]
    check("W2 no-staff-FILED_BY", s == 0, f"{s} staff FILED_BY edges remain")
    o = run("MATCH (x:Filer) WHERE NOT (:Filing)-[:FILED_BY]->(x) "
            "AND NOT (:Filing)-[:REPRESENTED_BY]->(x) RETURN count(x) AS c")[0]["c"]
    check("W2 no-evidence-less-filers", o == 0, f"{o} orphan Filers")

    # W3: no truncated section text
    t = run("MATCH (rs:RuleSection) WHERE rs.text IS NOT NULL "
            "RETURN count(rs) AS n, max(size(rs.text)) AS mx, "
            "sum(CASE WHEN size(rs.text) = 5000 THEN 1 ELSE 0 END) AS caps")[0]
    check("W3 full-section-text", t["mx"] > 5000 and (t["caps"] or 0) == 0,
          f"{t['n']} texts, max {t['mx']} chars, {t['caps']} at the 5,000 cap")

    # schema: constraints + lookup indexes present
    n = run("SHOW CONSTRAINTS YIELD name RETURN count(*) AS c")[0]["c"]
    i = run("SHOW INDEXES YIELD name RETURN count(*) AS c")[0]["c"]
    check("schema-constraints", n >= 9 and i >= 6, f"{n} constraints, {i} indexes")

    # loader completeness: every raw submission id from a COMPLETED docket
    # walk exists as a Filing node. Per-docket graph counts can exceed the
    # docket own raw file (cross-listed filings from other dockets are real
    # data), and raw grows while a walk is mid-flight, so only done-state
    # dockets are checkable offline. Raw-ids subset-of graph is the invariant.
    root = config.RAW_ROOT / "ecfs-filings"
    mismatches = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        states = sorted(d.glob("*.state.json"))
        if not states:
            continue
        if not json.loads(states[-1].read_text()).get("done"):
            continue
        raw_ids = set()
        for f in sorted(d.glob("*.jsonl")):
            for line in f.open():
                try:
                    rec = json.loads(line)
                    if rec.get("express_comment") == 1:
                        continue  # D74: express filings excluded
                    raw_ids.add(str(rec["id_submission"]))
                except Exception:
                    pass
        missing = run(
            "UNWIND $ids AS sid OPTIONAL MATCH (f:Filing {submission_id: sid}) "
            "WITH sid, f WHERE f IS NULL RETURN count(sid) AS c",
            ids=list(raw_ids))[0]["c"]
        if missing:
            mismatches.append(f"{d.name}: {missing}/{len(raw_ids)} raw ids missing")
    check("reconcile-raw-subset-of-graph", not mismatches,
          "; ".join(mismatches) if mismatches else "all completed dockets fully loaded")

    # hash determinism: re-hash cached express texts against the graph.
    # D38: express detail fetches are retired; with no cached texts the
    # check is N/A (pass vacuously) rather than failing on ok=0.
    src = config.RAW_ROOT / "ecfs-filing-text"
    rows = []
    if src.exists():
        for f in sorted(src.glob("*.jsonl")):
            for line in f.open():
                d = json.loads(line)
                if "error" not in d and d.get("text_data") is not None:
                    rows.append(d)
    if not rows:
        check("hash-determinism", True,
              "N/A — no cached express texts (D38: fetches retired)")
    else:
        ok = bad = 0
        for d in rows[:200]:
            g = run("MATCH (f:Filing {submission_id:$s}) RETURN f.text_hash AS h",
                    s=d["id_submission"])
            if g and g[0]["h"] == text_hash(d["text_data"]):
                ok += 1
            else:
                bad += 1
        check("hash-determinism", bad == 0,
              f"{ok} re-hashes match, {bad} differ")

    # V2 enrichment provenance (D53). Empty labels pass vacuously.
    p_bad = run(
        "MATCH (p:Position) "
        "OPTIONAL MATCH (p)-[:ON_ISSUE]->(i:Issue) "
        "OPTIONAL MATCH (f:Filing)-[:HAS_POSITION]->(p) "
        "WITH p, count(DISTINCT i) AS issues, count(DISTINCT f) AS filings "
        "WHERE issues <> 1 OR filings <> 1 OR p.extractor_version IS NULL "
        "RETURN count(p) AS c")[0]["c"]
    check("W9 position-provenance",
          p_bad == 0,
          f"{p_bad} positions lack exactly one Issue/Filing or extractor version")

    a_bad = run(
        "MATCH (a:Argument) "
        "WHERE a.doc_id IS NULL OR a.page IS NULL OR a.page < 1 "
        "OR a.chunk_id IS NULL OR a.quote IS NULL OR trim(a.quote) = '' "
        "OR a.extractor_version IS NULL "
        "RETURN count(a) AS c")[0]["c"]
    check("W10 argument-provenance",
          a_bad == 0,
          f"{a_bad} arguments lack doc/page/chunk/quote/extractor provenance")

    r_bad = run(
        "MATCH (r:Recommendation) "
        "OPTIONAL MATCH (r)-[:ON_ISSUE]->(i:Issue) "
        "WITH r, count(i) AS issue_count, collect(i.issue_id) AS issue_ids "
        "WHERE issue_count <> 1 OR r.issue_id IS NULL "
        "OR none(x IN issue_ids WHERE x = r.issue_id) "
        "RETURN count(r) AS c")[0]["c"]
    check("W11 recommendation-issue-consistency",
          r_bad == 0,
          f"{r_bad} recommendations lack a matching Issue edge")

    # W12: no empty-key Filers and no junk law_firm nodes (D73/P1.1)
    empty_f = run(
        "MATCH (x:Filer) WHERE x.norm_key IS NULL OR trim(x.norm_key) = '' "
        "RETURN count(x) AS c")[0]["c"]
    check("W12 no-empty-filers", empty_f == 0, f"{empty_f} empty-key Filers")
    lfs = run("MATCH (x:Filer {kind:'law_firm'}) RETURN x.canonical_name AS name")
    junk_lf = sum(1 for r in lfs if is_junk_lawfirm(r["name"]))
    check("W12 no-junk-lawfirms", junk_lf == 0, f"{junk_lf} junk law_firm Filers")

    # W13: no express filings anywhere in the graph (D74)
    exp_n = run("MATCH (f:Filing {kind:'express'}) RETURN count(f) AS c")[0]["c"]
    check("W13 no-express-filings", exp_n == 0, f"{exp_n} express Filings remain")

    # W14: certified taxonomy terms carry scope_note + does_not_include and depth <= 3 (D75/D86)
    tax_bad = run(
        "MATCH (n) WHERE (n:SpectrumBand OR n:Technology OR n:LicensingPhilosophy OR n:Topic) "
        "AND (n.scope_note IS NULL OR trim(n.scope_note) = '' "
        "OR n.does_not_include IS NULL OR trim(n.does_not_include) = '' "
        "OR n.status <> 'certified') "
        "RETURN count(n) AS c"
    )[0]["c"]
    deep_tax = run(
        "MATCH ()-[:BROADER_THAN*3..]->() RETURN count(*) AS c"
    )[0]["c"]
    check("W14 taxonomy-certified-and-shallow",
          tax_bad == 0 and deep_tax == 0,
          f"{tax_bad} uncertified/incomplete taxonomy nodes, {deep_tax} chains >3 levels")

    # W15: every Level-2+ SpectrumBand (bands + inline sub-bands/blocks) has valid MHz bounds and >=1 AllocationSlice (D75/D87)
    sb_bad = run(
        "MATCH (b:SpectrumBand) WHERE b.level >= 2 "
        "OPTIONAL MATCH (b)-[:HAS_SLICE]->(s:AllocationSlice) "
        "WITH b, count(s) AS slices "
        "WHERE b.min_mhz IS NULL OR (b.max_mhz IS NOT NULL AND b.max_mhz <= b.min_mhz) "
        "OR slices = 0 "
        "RETURN count(b) AS c"
    )[0]["c"]
    check("W15 spectrum-band-slice-coverage",
          sb_bad == 0,
          f"{sb_bad} Level-2+ SpectrumBands lack valid MHz bounds or AllocationSlices")

    # W16: W6 FR doc_type crosswalk populated on every FR Document without blanking raw doc_type
    w6_bad = run(
        "MATCH (d:Document {doc_source:'fr'}) "
        "WHERE d.fcc_doc_type IS NULL OR trim(d.fcc_doc_type) = '' "
        "OR d.doc_type IS NULL "
        "RETURN count(d) AS c"
    )[0]["c"]
    check("W16 w6-fr-doc-type-crosswalk",
          w6_bad == 0,
          f"{w6_bad} FR Documents missing fcc_doc_type or raw doc_type")

    # W17: W5 AMENDED_BY edges carry explicit trust metadata (D76)
    w5_bad = run(
        "MATCH ()-[r:AMENDED_BY]->() "
        "WHERE r.confidence IS NULL OR r.method IS NULL OR r.review_status IS NULL "
        "RETURN count(r) AS c"
    )[0]["c"]
    check("W17 w5-amended-by-trust-metadata",
          w5_bad == 0,
          f"{w5_bad} AMENDED_BY edges missing confidence/method/review_status")

    # W18: temporal corporate lineage edges carry effective_date + evidence + trust metadata (D76)
    lin_bad = run(
        "MATCH ()-[r:SUCCEEDED_BY|FORMERLY_KNOWN_AS]->() "
        "WHERE r.effective_date IS NULL OR r.evidence_url IS NULL "
        "OR r.method IS NULL OR r.confidence IS NULL OR r.review_status IS NULL "
        "RETURN count(r) AS c"
    )[0]["c"]
    check("W18 temporal-lineage-provenance",
          lin_bad == 0,
          f"{lin_bad} lineage edges missing effective_date/evidence_url/trust metadata")

    # W19: agency policy & band signals carry verbatim evidence_span + trust metadata (D76)
    sig_bad = run(
        "MATCH ()-[r:TOUCHES_BAND|SIGNALS_PHILOSOPHY]->() "
        "WHERE r.evidence_span IS NULL OR trim(r.evidence_span) = '' "
        "OR r.method IS NULL OR r.confidence IS NULL OR r.review_status IS NULL "
        "RETURN count(r) AS c"
    )[0]["c"]
    check("W19 agency-signal-provenance",
          sig_bad == 0,
          f"{sig_bad} TOUCHES_BAND/SIGNALS_PHILOSOPHY edges missing evidence_span or trust metadata")

    # W20: dockets.yaml v2_enriched matches live Issue spines (D85)
    issue_dockets = {
        str(r["docket"])
        for r in run("MATCH (i:Issue) WHERE i.docket IS NOT NULL "
                     "RETURN DISTINCT i.docket AS docket")
    }
    parity = v2_parity_mismatches(
        issue_dockets,
        pending_v2_enriched=args.pending_v2_enriched,
    )
    pending_note = (
        f" (pending: {', '.join(sorted(set(args.pending_v2_enriched)))})"
        if args.pending_v2_enriched else ""
    )
    check("W20 v2-enrichment-registry-parity",
          not parity,
          "; ".join(parity) if parity else
          f"{len(issue_dockets)} enriched dockets match dockets.yaml{pending_note}")

    # W21: curated Topic crosswalk provenance, uniqueness, primary count (D86)
    topic_bad = run(
        "MATCH (:Issue)-[r:MAPS_TO_TOPIC]->(:Topic) "
        "WHERE r.method <> 'curated' OR r.review_status <> 'certified' "
        "OR NOT r.match IN ['exact','narrower','broader','related'] "
        "OR r.confidence IS NULL OR r.rationale IS NULL OR trim(r.rationale) = '' "
        "OR r.primary IS NULL OR r.taxonomy_version IS NULL "
        "OR r.reviewed_by IS NULL OR r.reviewed_at IS NULL "
        "RETURN count(r) AS c"
    )[0]["c"]
    topic_dupes = run(
        "MATCH (i:Issue)-[r:MAPS_TO_TOPIC]->(t:Topic) "
        "WITH i.issue_id AS issue_id, t.topic_id AS topic_id, count(r) AS c "
        "WHERE c > 1 RETURN count(*) AS c"
    )[0]["c"]
    topic_multi_primary = run(
        "MATCH (i:Issue)-[r:MAPS_TO_TOPIC {primary:true}]->() "
        "WITH i.issue_id AS issue_id, count(r) AS c WHERE c > 1 "
        "RETURN count(*) AS c"
    )[0]["c"]
    topic_edges = run("MATCH ()-[r:MAPS_TO_TOPIC]->() RETURN count(r) AS c")[0]["c"]
    check("W21 topic-crosswalk-integrity",
          topic_bad == 0 and topic_dupes == 0 and topic_multi_primary == 0,
          f"{topic_edges} MAPS_TO_TOPIC edges; {topic_bad} bad provenance, "
          f"{topic_dupes} duplicate pairs, {topic_multi_primary} issues with >1 primary")

    # W22: Filing -> SpectrumBand mention evidence provenance (D88)
    mention_bad = run(
        "MATCH (:Filing)-[r:MENTIONS_SPECTRUM_TERM]->(b:SpectrumBand) "
        "WHERE r.mention_id IS NULL OR r.method IS NULL "
        "OR NOT r.method IN ['numeric_range','channel_alias','synonym_alias','metadata_mention'] "
        "OR r.matched_text IS NULL OR trim(r.matched_text) = '' "
        "OR r.evidence_span IS NULL OR trim(r.evidence_span) = '' "
        "OR r.confidence IS NULL OR r.review_status IS NULL "
        "OR r.extractor_version IS NULL OR r.docket IS NULL "
        "OR (r.method <> 'metadata_mention' AND (r.chunk_id IS NULL OR r.page IS NULL)) "
        "OR b.status <> 'certified' "
        "RETURN count(r) AS c"
    )[0]["c"]
    mention_express = run(
        "MATCH (f:Filing)-[r:MENTIONS_SPECTRUM_TERM]->() "
        "WHERE f.kind <> 'standard' RETURN count(r) AS c"
    )[0]["c"]
    mention_edges = run("MATCH ()-[r:MENTIONS_SPECTRUM_TERM]->() RETURN count(r) AS c")[0]["c"]
    check("W22 spectrum-mention-provenance",
          mention_bad == 0 and mention_express == 0,
          f"{mention_edges} MENTIONS_SPECTRUM_TERM edges; {mention_bad} bad provenance, "
          f"{mention_express} on non-standard filings")

    # W23: EDOCS document integrity (D91, Issue #16):
    #   1. Every Document with doc_source='edocs' has valid doc_number regex, ISO date, and >=1 ISSUED_BY->Bureau.
    #   2. Zero case/whitespace-normalized duplicate doc_number across doc_source IN ['ecfs', 'edocs'].
    #   3. Every cached local_txt_path & local_pdf_path exists under raw/edocs/attachments,
    #      primary matches attachment_sha256, and every cached file matches manifest.json SHA-256 when present.
    edocs_rows = run(
        """
        MATCH (d:Document {doc_source:'edocs'})
        OPTIONAL MATCH (d)-[:ISSUED_BY]->(b:Bureau)
        RETURN d.document_key AS k, d.doc_number AS dn, d.date AS dt, count(DISTINCT b) AS bureaus
        """
    )
    edocs_meta_bad = sum(
        1
        for r in edocs_rows
        if not r["dn"]
        or not EDOCS_DOC_NUMBER_RE.fullmatch(str(r["dn"]))
        or not r["dt"]
        or not ISO_DATE_RE.fullmatch(str(r["dt"]))
        or (r["bureaus"] or 0) < 1
    )
    all_dn_rows = run(
        """
        MATCH (d:Document)
        WHERE d.doc_source IN ['ecfs', 'edocs']
          AND d.doc_number IS NOT NULL AND trim(d.doc_number) <> ''
        RETURN d.doc_number AS dn
        """
    )
    dn_counts: dict[str, int] = {}
    for r in all_dn_rows:
        raw_dn = str(r["dn"]).strip()
        key = normalize_doc_number(raw_dn) or raw_dn.upper()
        dn_counts[key] = dn_counts.get(key, 0) + 1
    edocs_dupes = sum(1 for c in dn_counts.values() if c > 1)
    cached_rows = run(
        """
        MATCH (d:Document)
        WHERE d.local_txt_path IS NOT NULL OR d.local_pdf_path IS NOT NULL
        RETURN d.document_key AS k, d.local_txt_path AS txt, d.local_pdf_path AS pdf,
               d.attachment_sha256 AS sha
        """
    )
    att_root = (config.RAW_ROOT / "edocs" / "attachments").resolve()
    att_manifest: dict[str, dict] = {}
    att_manifest_path = att_root / "manifest.json"
    if att_manifest_path.is_file():
        try:
            loaded_m = json.loads(att_manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded_m, dict):
                att_manifest = loaded_m
        except Exception:
            att_manifest = {}
    att_bad = 0
    for r in cached_rows:
        sha = r["sha"]
        if not sha or not SHA256_HEX_RE.fullmatch(str(sha)):
            att_bad += 1
            continue
        paths_ok = True
        primary_sha: str | None = None
        for p_str in (r["txt"], r["pdf"]):
            if not p_str:
                continue
            try:
                p = Path(p_str).resolve()
            except (OSError, ValueError):
                paths_ok = False
                break
            if not p.is_relative_to(att_root) or not p.is_file() or p.stat().st_size == 0:
                paths_ok = False
                break
            actual_sha = sha256_file(p)
            m_entry = att_manifest.get(p.name)
            if isinstance(m_entry, dict) and m_entry.get("sha256") and m_entry["sha256"] != actual_sha:
                paths_ok = False
                break
            if primary_sha is None:
                primary_sha = actual_sha
        if not paths_ok or primary_sha != sha:
            att_bad += 1
    check("W23 edocs-document-integrity",
          edocs_meta_bad == 0 and edocs_dupes == 0 and att_bad == 0,
          f"{len(edocs_rows)} edocs Documents, {len(cached_rows)} cached attachments; "
          f"{edocs_meta_bad} bad metadata/bureau, {edocs_dupes} duplicate doc_numbers, "
          f"{att_bad} bad cached files/sha256")

    print()
    if FAILURES:
        print(f"VALIDATION FAILED: {', '.join(FAILURES)}")
        return 1
    print("VALIDATION PASSED")
    return 0

if __name__ == "__main__":
    sys.exit(main())