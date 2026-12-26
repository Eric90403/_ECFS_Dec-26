"""Load provenance-backed FCC Agency Policy & Allocation Signals into Neo4j (D76).

Connects primary-source FCC actions (:Document) to our certified taxonomy:
  1. FCC Allocation History File (`allocation_history.jsonl` from `fahf.docx`):
     - Joins to existing FR :Document nodes via `fr_document_number` or `citation`.
     - Sets `d.amends_allocation_table = true`, `d.fahf_title`, `d.fahf_edition`.
     - Creates (:Document)-[:AMENDS_ALLOCATION_FOOTNOTE {method:'fahf_docx',
       confidence:0.95, review_status:'certified'}]->(:AllocationFootnote).
     - Bridges (:Document)-[:AMENDS_ALLOCATION_FOOTNOTE]->(:AllocationFootnote)
       <-[:HAS_FOOTNOTE]-(:AllocationSlice)<-[:HAS_SLICE]-(:SpectrumBand) into
       (:Document)-[:TOUCHES_BAND {method:'fahf_footnote_slice_bridge'}]->(:SpectrumBand).
  2. Deterministic Band & Licensing-Philosophy Signal Tagging on substantive FCC
     :Document nodes (`fcc_doc_type IN ['R&O','NPRM','FNPRM','NOI','MO&O / Recon','PN']`)
     scanning BOTH `Document.title` and cached Federal Register `abstract` text:
     - (:Document)-[:TOUCHES_BAND {method, confidence, review_status, evidence_span}]->(:SpectrumBand)
     - (:Document)-[:SIGNALS_PHILOSOPHY {method, confidence, review_status, evidence_span}]->(:LicensingPhilosophy)

Idempotent: clears prior `review_status='heuristic'` TOUCHES_BAND / SIGNALS_PHILOSOPHY
edges before recomputing (never touches human-certified edges). Every derived edge
carries explicit `confidence`, `method`, `review_status`, and verbatim `evidence_span`.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver, run
from lib.taxonomy import band_overlaps_slice, load_all_facets, term_levels
from tools.parse_allocation_docs import to_mhz

SUBSTANTIVE_FCC_TYPES = ("R&O", "NPRM", "FNPRM", "NOI", "MO&O / Recon", "PN")

FREQ_RANGE_TEXT_RE = re.compile(
    r"\b(?P<lo>\d+(?:\.\d+)?)\s*(?:[-–]|to)\s*(?P<hi>\d+(?:\.\d+)?)\s*(?P<unit>kHz|MHz|GHz)\b",
    re.I,
)

# High-precision named band phrases -> Level-2 SpectrumBand band_id
NAMED_BAND_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("uhf-tv-470-608", re.compile(r"\b(?:470[-–]608\s*MHz|470[-–]512\s*MHz|512[-–]608\s*MHz|UHF\s+television|T-Band|TV\s+channels?\s+14[-–]36)\b", re.I)),
    ("ch37-608-614", re.compile(r"\b(?:608[-–]614\s*MHz|Channel\s+37|wireless\s+medical\s+telemetry|WMTS)\b", re.I)),
    ("band-600mhz", re.compile(r"\b(?:600\s*MHz|614[-–]698\s*MHz|broadcast\s+incentive\s+auction)\b", re.I)),
    ("band-700mhz", re.compile(r"\b(?:700\s*MHz|698[-–]806\s*MHz|FirstNet)\b", re.I)),
    ("band-800-850mhz", re.compile(r"\b(?:800\s*MHz|850\s*MHz|806[-–]894\s*MHz)\b", re.I)),
    ("band-900mhz", re.compile(r"\b(?:900\s*MHz|902[-–]928\s*MHz|896[-–]901|935[-–]940\s*MHz)\b", re.I)),
    ("band-cbrs-3500mhz", re.compile(r"\b(?:3\.5\s*GHz|3550[-–]3700\s*MHz|Citizens\s+Broadband\s+Radio\s+Service|CBRS)\b", re.I)),
    ("band-3450mhz", re.compile(r"\b(?:3\.45\s*GHz|3450[-–]3550\s*MHz|Auction\s+110)\b", re.I)),
    ("band-lower-3ghz-ntia", re.compile(r"\b(?:3\.1[-–]3\.45\s*GHz|3100[-–]3450\s*MHz|Lower\s+3\s*GHz)\b", re.I)),
    ("band-lower-cband", re.compile(r"\b(?:3\.7[-–]3\.98\s*GHz|Lower\s+C-Band|(?<!Upper\s)C-Band)\b", re.I)),
    ("band-upper-cband", re.compile(r"\b(?:Upper\s+C-Band|3\.98[-–]4\.2\s*GHz)\b", re.I)),
    ("band-49ghz-public-safety", re.compile(r"\b(?:4\.9\s*GHz|4940[-–]4990\s*MHz)\b", re.I)),
    ("band-59ghz-its", re.compile(r"\b(?:5\.9\s*GHz|5850[-–]5925\s*MHz|C-V2X|DSRC)\b", re.I)),
    ("band-5-6ghz-unlicensed", re.compile(r"\b(?:6\s*GHz\s+(?:band|unlicensed)|5925[-–]7125\s*MHz|5\s*GHz\s+UNII|U-NII)\b", re.I)),
    ("band-7125-7400-ntia", re.compile(r"\b(?:7\.125[-–]7\.4\s*GHz|7125[-–]7400\s*MHz|7/8\s*GHz)\b", re.I)),
    ("band-127ghz-6g", re.compile(r"\b(?:12\.7[-–]13\.25\s*GHz|12\.7\s*GHz)\b", re.I)),
    ("band-lower-37ghz", re.compile(r"\b(?:Lower\s+37\s*GHz|37[-–]37\.6\s*GHz)\b", re.I)),
    ("band-42ghz", re.compile(r"\b(?:42[-–]42\.5\s*GHz|42\s*GHz\s+band)\b", re.I)),
    ("band-aws", re.compile(r"\b(?:AWS-1|AWS-3|1695[-–]1780\s*MHz|1710[-–]1755\s*MHz)\b", re.I)),
    ("band-2ghz-mss-aws4", re.compile(r"\b(?:AWS-4|2\s*GHz\s+MSS|2000[-–]2020\s*MHz)\b", re.I)),
    ("band-pcs", re.compile(r"\b(?:1850[-–]1995\s*MHz|H-Block|Broadband\s+PCS)\b", re.I)),
    ("band-2500mhz", re.compile(r"\b(?:2\.5\s*GHz|2496[-–]2690\s*MHz|2500[-–]2690\s*MHz|EBS/BRS)\b", re.I)),
]

UNLICENSED_GUARD_RE = re.compile(r"\bunlicensed\b|part\s+15", re.I)
SCS_EXACT_RE = re.compile(
    r"\b(?:Supplemental\s+Coverage\s+from\s+Space|Ancillary\s+Terrestrial\s+Component|"
    r"spectrum\s+leasing|lease\s+access\s+to\s+their\s+spectrum)\b",
    re.I,
)
D2D_RE = re.compile(r"\b(?:Direct-to-Device|Direct-to-Cell)\b", re.I)

# High-precision Licensing Philosophy signal patterns -> philosophy_id (all 11 pillars)
PHILOSOPHY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "exclusive-private-license",
        re.compile(
            r"\b(?:exclusive[- ]use\s+(?:licens|spectrum|wireless|mobile|5G)|"
            r"geographic[- ]area\s+licens(?:e|es|ing)|"
            r"auction\s+of\s+(?:[A-Za-z0-9\-\s]{0,35})?licenses|"
            r"competitive\s+bidding\s+(?:for|procedures))\b",
            re.I,
        ),
    ),
    (
        "flexible-use-reallocation",
        re.compile(
            r"\b(?:expanding\s+flexible\s+use|flexible[- ]use\s+(?:service|spectrum|mobile|reallocation|wireless)|"
            r"accelerated\s+relocation|broadcast\s+incentive\s+auction)\b",
            re.I,
        ),
    ),
    (
        "dynamic-spectrum-sharing",
        re.compile(
            r"\b(?:Spectrum\s+Access\s+System|Automated\s+Frequency\s+Coordination|"
            r"dynamic\s+spectrum\s+sharing|Citizens\s+Broadband\s+Radio\s+Service|white\s+space\s+database)\b",
            re.I,
        ),
    ),
    (
        "shared-use-coordinated",
        re.compile(
            r"\b(?:facilitating\s+shared\s+use|shared\s+use\s+in\s+the|co-primary\s+sharing|"
            r"cooperative\s+planning\s+area|spectrum\s+sharing)\b",
            re.I,
        ),
    ),
    (
        "unlicensed-part15",
        re.compile(
            r"\b(?:unlicensed\s+(?:spectrum|white\s+space|devices?|operations?|national\s+information|6\s*GHz|5\s*GHz)|"
            r"TV\s+white\s+spaces?|Part\s+15\s+(?:rules|unlicensed))\b",
            re.I,
        ),
    ),
    (
        "primary-allocation",
        re.compile(
            r"\b(?:primary\s+(?:allocation|basis|service|status)|"
            r"co-primary\s+(?:allocation|basis|status)|upgrade\s+to\s+primary)\b",
            re.I,
        ),
    ),
    (
        "secondary-allocation",
        re.compile(
            r"\b(?:secondary\s+(?:allocation|basis|mobile-satellite|status)|"
            r"non-interference\s+secondary)\b",
            re.I,
        ),
    ),
    (
        "federal-to-commercial-migration",
        re.compile(
            r"\b(?:federal\s+(?:relocation|spectrum\s+clearing|compression|incumbents?)|"
            r"Spectrum\s+Relocation\s+Fund|Commercial\s+Spectrum\s+Enhancement\s+Act|"
            r"relocat(?:e|ing|ion)\s+of\s+federal|NTIA\s+(?:[A-Za-z\s]{0,30})?(?:relocat|reallocat|clear|spectrum))\b",
            re.I,
        ),
    ),
    (
        "interference-protection-standard",
        re.compile(
            r"\b(?:harmful\s+interference|interference\s+protection|out-of-band\s+emissions?|"
            r"receiver\s+performance|adjacent[- ]band\s+(?:interference|coexistence))\b",
            re.I,
        ),
    ),
    (
        "broadcast-incumbent-transition",
        re.compile(
            r"\b(?:Next\s+Generation\s+.*Television|ATSC\s+3\.0|incentive\s+auction|"
            r"channel\s+sharing|post-incentive\s+auction\s+transition|television\s+repack(?:ing)?|"
            r"digital\s+television\s+transition)\b",
            re.I,
        ),
    ),
]


def _load_fr_abstracts() -> dict[str, str]:
    """Load cached Federal Register abstracts keyed by document_key ('fr:<num>')."""
    fr_root = config.RAW_ROOT / "fr"
    if not fr_root.exists():
        return {}
    runs = sorted(d for d in fr_root.iterdir() if d.is_dir() and (d / "COMPLETE").exists())
    if not runs:
        return {}
    out: dict[str, str] = {}
    src = runs[-1] / "fr-docs.jsonl"
    for line in src.open(encoding="utf-8"):
        r = json.loads(line)
        num = r.get("document_number")
        ab = (r.get("abstract") or "").strip()
        if num and ab:
            out[f"fr:{num}"] = ab
    return out


def extract_band_matches(text: str, l2_bands: list[dict], source_tag: str = "title") -> list[dict]:
    """Return deterministic {band_id, evidence_span, method, confidence} matches from text."""
    if not text:
        return []
    found: dict[str, dict] = {}
    base_conf = 0.9 if source_tag == "title" else 0.82

    # 1. Explicit MHz/GHz range mentions -> map via certified sub_ranges-aware band_overlaps_slice
    for m in FREQ_RANGE_TEXT_RE.finditer(text):
        lo = to_mhz(float(m.group("lo")), m.group("unit"))
        hi = to_mhz(float(m.group("hi")), m.group("unit"))
        if hi <= lo:
            continue
        span = m.group(0)
        for b in l2_bands:
            if band_overlaps_slice(b, lo, hi):
                bid = b["id"]
                if bid not in found:
                    found[bid] = {
                        "band_id": bid,
                        "evidence_span": span,
                        "method": f"{source_tag}_freq_range_match",
                        "confidence": base_conf,
                    }

    # 2. High-precision named band phrases
    valid_ids = {b["id"] for b in l2_bands}
    for bid, rx in NAMED_BAND_PATTERNS:
        if bid not in valid_ids or bid in found:
            continue
        m = rx.search(text)
        if m:
            found[bid] = {
                "band_id": bid,
                "evidence_span": m.group(0),
                "method": f"{source_tag}_named_band_match",
                "confidence": round(base_conf - 0.05, 2),
            }

    return list(found.values())


def extract_philosophy_signals(text: str, source_tag: str = "title") -> list[dict]:
    """Return deterministic {philosophy_id, evidence_span, method, confidence} signals from text."""
    if not text:
        return []
    conf = 0.82 if source_tag == "title" else 0.78
    out: list[dict] = []

    # Guarded secondary-overlay-leasing: SCS/ATC/leasing always fires; bare D2D only
    # fires when the text is NOT an unlicensed Part 15 D2D proceeding.
    m_scs = SCS_EXACT_RE.search(text)
    if m_scs:
        out.append({
            "philosophy_id": "secondary-overlay-leasing",
            "evidence_span": m_scs.group(0),
            "method": f"{source_tag}_policy_signal",
            "confidence": conf,
        })
    else:
        m_d2d = D2D_RE.search(text)
        if m_d2d and not UNLICENSED_GUARD_RE.search(text):
            out.append({
                "philosophy_id": "secondary-overlay-leasing",
                "evidence_span": m_d2d.group(0),
                "method": f"{source_tag}_policy_signal",
                "confidence": conf,
            })

    for pid, rx in PHILOSOPHY_PATTERNS:
        m = rx.search(text)
        if m:
            out.append({
                "philosophy_id": pid,
                "evidence_span": m.group(0),
                "method": f"{source_tag}_policy_signal",
                "confidence": conf,
            })
    return out


def clear_heuristic_signals() -> tuple[int, int]:
    """Delete stale FR heuristic TOUCHES_BAND / SIGNALS_PHILOSOPHY edges before clean recompute.

    Scoped strictly to `doc_source='fr'` (and non-`edocs_*` methods) so `load_edocs.py`
    EDOCS `TOUCHES_BAND` edges are never wiped when FR agency signals refresh.
    """
    with driver().session() as s:
        r1 = s.execute_write(
            lambda tx: tx.run(
                "MATCH (d:Document {doc_source:'fr'})-[r:TOUCHES_BAND {review_status:'heuristic'}]->() "
                "WHERE NOT coalesce(r.method, '') STARTS WITH 'edocs_' "
                "DELETE r RETURN count(r) AS c"
            ).single()
        )
        r2 = s.execute_write(
            lambda tx: tx.run(
                "MATCH (d:Document {doc_source:'fr'})-[r:SIGNALS_PHILOSOPHY {review_status:'heuristic'}]->() "
                "DELETE r RETURN count(r) AS c"
            ).single()
        )
    return (r1 or {}).get("c", 0), (r2 or {}).get("c", 0)


def load_fahf_links(fahf_path: Path, l2_bands: list[dict], abstracts: dict[str, str]) -> int:
    """Join parsed fahf.docx amendment records to live FR Document nodes + bridge footnotes->bands."""
    if not fahf_path.exists():
        print(f"WARN: {fahf_path} not found, skipping FAHF link pass")
        return 0

    recs = [json.loads(l) for l in fahf_path.open(encoding="utf-8")]
    doc_rows = run(
        "MATCH (d:Document {doc_source:'fr'}) "
        "RETURN d.document_key AS k, d.fr_document_number AS num, d.citation AS cite"
    )
    by_num = {r["num"]: r["k"] for r in doc_rows if r["num"]}
    by_cite = {r["cite"]: r["k"] for r in doc_rows if r["cite"]}

    doc_updates = []
    fn_edges = []
    band_edges = []
    phil_edges = []

    for rec in recs:
        dk = None
        if rec.get("fr_document_number") and rec["fr_document_number"] in by_num:
            dk = by_num[rec["fr_document_number"]]
        elif rec.get("fr_citation") and rec["fr_citation"] in by_cite:
            dk = by_cite[rec["fr_citation"]]
        if not dk:
            continue

        doc_updates.append({
            "k": dk,
            "fahf_title": (rec.get("full_title") or "")[:300] or None,
            "fahf_edition": rec.get("edition"),
        })
        fns = list(rec.get("footnotes_mentioned") or [])
        blob = f"{rec.get('full_title') or ''} {rec.get('summary') or ''} {abstracts.get(dk, '')}"
        # Bridge SCS R&O (23-65 / 22-271) to § 2.106 footnote NG33A (which defines the SCS bands)
        if re.search(r"supplemental\s+coverage\s+from\s+space", blob, re.I) and "NG33A" not in fns:
            fns.append("NG33A")

        for fn in fns:
            fn_edges.append({"k": dk, "code": fn})

        for bm in extract_band_matches(blob, l2_bands, source_tag="fahf"):
            band_edges.append({
                "k": dk,
                "band_id": bm["band_id"],
                "evidence_span": bm["evidence_span"],
                "method": bm["method"],
                "confidence": 0.92,
                "review_status": "heuristic",
            })
        for ps in extract_philosophy_signals(blob, source_tag="fahf"):
            phil_edges.append({
                "k": dk,
                "philosophy_id": ps["philosophy_id"],
                "evidence_span": ps["evidence_span"],
                "method": ps["method"],
                "confidence": 0.85,
                "review_status": "heuristic",
            })

    with driver().session() as s:
        if doc_updates:
            s.execute_write(
                lambda tx: tx.run(
                    """
                    UNWIND $rows AS row
                    MATCH (d:Document {document_key: row.k})
                    SET d.amends_allocation_table = true,
                        d.fahf_title = row.fahf_title,
                        d.fahf_edition = row.fahf_edition
                    """,
                    rows=doc_updates,
                )
            )
        if fn_edges:
            s.execute_write(
                lambda tx: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (d:Document {document_key: e.k}), (fn:AllocationFootnote {code: e.code})
                    MERGE (d)-[r:AMENDS_ALLOCATION_FOOTNOTE]->(fn)
                    SET r.method = 'fahf_docx',
                        r.confidence = 0.95,
                        r.review_status = coalesce(r.review_status, 'certified')
                    """,
                    edges=fn_edges,
                )
            )
        # Bridge AMENDS_ALLOCATION_FOOTNOTE -> AllocationFootnote <- HAS_FOOTNOTE - AllocationSlice <- HAS_SLICE - SpectrumBand
        # Skip overly broad omnibus WRC orders (>15 footnotes) so single-band precision stays sharp.
        s.execute_write(
            lambda tx: tx.run(
                """
                MATCH (d:Document)-[:AMENDS_ALLOCATION_FOOTNOTE]->(fn:AllocationFootnote)
                WITH d, collect(DISTINCT fn) AS fns
                WHERE size(fns) <= 15
                UNWIND fns AS fn
                MATCH (b:SpectrumBand {level: 2})-[:HAS_SLICE]->(:AllocationSlice)-[:HAS_FOOTNOTE]->(fn)
                WITH d, b, collect(DISTINCT fn.code) AS codes
                MERGE (d)-[r:TOUCHES_BAND]->(b)
                ON CREATE SET r.method = 'fahf_footnote_slice_bridge',
                              r.confidence = 0.88,
                              r.evidence_span = '47 CFR 2.106 footnote ' + codes[0],
                              r.review_status = 'heuristic'
                """
            )
        )
        if band_edges:
            s.execute_write(
                lambda tx: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (d:Document {document_key: e.k}), (b:SpectrumBand {band_id: e.band_id})
                    MERGE (d)-[r:TOUCHES_BAND]->(b)
                    ON CREATE SET r.method = e.method,
                                  r.confidence = e.confidence,
                                  r.evidence_span = e.evidence_span,
                                  r.review_status = e.review_status
                    """,
                    edges=band_edges,
                )
            )
        if phil_edges:
            s.execute_write(
                lambda tx: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (d:Document {document_key: e.k}), (lp:LicensingPhilosophy {philosophy_id: e.philosophy_id})
                    MERGE (d)-[r:SIGNALS_PHILOSOPHY]->(lp)
                    ON CREATE SET r.method = e.method,
                                  r.confidence = e.confidence,
                                  r.evidence_span = e.evidence_span,
                                  r.review_status = e.review_status
                    """,
                    edges=phil_edges,
                )
            )

    return len(doc_updates)


def load_fr_document_signals(l2_bands: list[dict], abstracts: dict[str, str]) -> None:
    """Tag substantive FR Documents (title + cached FR abstract) with TOUCHES_BAND & SIGNALS_PHILOSOPHY."""
    docs = run(
        "MATCH (d:Document {doc_source:'fr'}) "
        "WHERE d.fcc_doc_type IN $types AND d.title IS NOT NULL "
        "RETURN d.document_key AS k, d.title AS ttl",
        types=list(SUBSTANTIVE_FCC_TYPES),
    )

    band_edges = []
    phil_edges = []
    for d in docs:
        k = d["k"]
        ttl = d["ttl"] or ""
        ab = abstracts.get(k, "")

        # Title matches take precedence (higher confidence); abstract fills in gaps
        seen_bands: set[str] = set()
        title_bands = extract_band_matches(ttl, l2_bands, source_tag="title")
        for bm in title_bands:
            seen_bands.add(bm["band_id"])
            band_edges.append({
                "k": k,
                "band_id": bm["band_id"],
                "evidence_span": bm["evidence_span"],
                "method": bm["method"],
                "confidence": bm["confidence"],
                "review_status": "heuristic",
            })
        for bm in extract_band_matches(ab, l2_bands, source_tag="abstract"):
            if bm["band_id"] in seen_bands:
                continue
            # Do not let abstract background mentions of 3.7-4.2 GHz/C-band double-tag
            # pure Upper C-Band notices as Lower C-Band.
            if bm["band_id"] == "band-lower-cband" and "band-upper-cband" in seen_bands:
                continue
            seen_bands.add(bm["band_id"])
            band_edges.append({
                "k": k,
                "band_id": bm["band_id"],
                "evidence_span": bm["evidence_span"],
                "method": bm["method"],
                "confidence": bm["confidence"],
                "review_status": "heuristic",
            })

        seen_phils: set[str] = set()
        for src_tag, txt in (("title", ttl), ("abstract", ab)):
            for ps in extract_philosophy_signals(txt, source_tag=src_tag):
                if ps["philosophy_id"] in seen_phils:
                    continue
                seen_phils.add(ps["philosophy_id"])
                phil_edges.append({
                    "k": k,
                    "philosophy_id": ps["philosophy_id"],
                    "evidence_span": ps["evidence_span"],
                    "method": ps["method"],
                    "confidence": ps["confidence"],
                    "review_status": "heuristic",
                })

    with driver().session() as s:
        for i in range(0, len(band_edges), 500):
            batch = band_edges[i : i + 500]
            s.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (d:Document {document_key: e.k}), (b:SpectrumBand {band_id: e.band_id})
                    MERGE (d)-[r:TOUCHES_BAND]->(b)
                    ON CREATE SET r.method = e.method,
                                  r.confidence = e.confidence,
                                  r.evidence_span = e.evidence_span,
                                  r.review_status = e.review_status
                    """,
                    edges=b,
                )
            )
        for i in range(0, len(phil_edges), 500):
            batch = phil_edges[i : i + 500]
            s.execute_write(
                lambda tx, b=batch: tx.run(
                    """
                    UNWIND $edges AS e
                    MATCH (d:Document {document_key: e.k}), (lp:LicensingPhilosophy {philosophy_id: e.philosophy_id})
                    MERGE (d)-[r:SIGNALS_PHILOSOPHY]->(lp)
                    ON CREATE SET r.method = e.method,
                                  r.confidence = e.confidence,
                                  r.evidence_span = e.evidence_span,
                                  r.review_status = e.review_status
                    """,
                    edges=b,
                )
            )


def main() -> int:
    facets = load_all_facets()
    terms = facets["spectrum_bands"]["terms"]
    levels = term_levels(terms)
    l2_bands = [t for t in terms if levels.get(t.get("id")) == 2]
    fahf_path = config.RAW_ROOT / "allocations" / "parsed" / "allocation_history.jsonl"
    abstracts = _load_fr_abstracts()

    cleared_b, cleared_p = clear_heuristic_signals()
    load_fahf_links(fahf_path, l2_bands, abstracts)
    load_fr_document_signals(l2_bands, abstracts)

    # Report exact live Neo4j counts (never pre-dedup batch lengths)
    c_fahf = run("MATCH (d:Document {amends_allocation_table:true}) RETURN count(d) AS c")[0]["c"]
    c_fn = run("MATCH ()-[r:AMENDS_ALLOCATION_FOOTNOTE]->() RETURN count(r) AS c")[0]["c"]
    c_tb = run("MATCH ()-[r:TOUCHES_BAND]->() RETURN count(r) AS c")[0]["c"]
    c_sp = run("MATCH ()-[r:SIGNALS_PHILOSOPHY]->() RETURN count(r) AS c")[0]["c"]
    print(
        f"Agency policy & allocation signals refreshed (cleared {cleared_b} heuristic TOUCHES_BAND, "
        f"{cleared_p} heuristic SIGNALS_PHILOSOPHY; loaded {len(abstracts)} FR abstracts):\n"
        f"  FAHF matched FR Docs       : {c_fahf}\n"
        f"  AMENDS_ALLOCATION_FOOTNOTE : {c_fn}\n"
        f"  TOUCHES_BAND (live)        : {c_tb}\n"
        f"  SIGNALS_PHILOSOPHY (live)  : {c_sp}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
