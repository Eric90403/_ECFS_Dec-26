"""Service smoke tests: research API endpoints (read-only, live)."""
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE = "http://127.0.0.1:8005"

def get(path):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.loads(r.read().decode())

def test_health():
    h = get("/health")
    assert h["ok"] and h["nodes"] > 0

def test_docket_dossier():
    d = get("/docket/22-459/dossier")
    assert d["docket"] == "22-459"
    assert any(x["kind"] == "standard" for x in d["filing_counts"])
    assert d["proceeding"] is not None
    assert len(d["top_standard_filers"]) > 0

def test_rulemaking_dossier():
    d = get("/rulemaking/fronly:2025-20001/dossier")
    assert d["rulemaking"]["key"] == "fronly:2025-20001"
    assert any(x["bureau_id"] == "22-459" for x in d["dockets"])
    assert d["sibling_rulemakings"] is not None

def test_filer_profile():
    d = get("/filer/National%20Association%20of%20Broadcasters/profile")
    assert "NATIONAL ASSOCIATION OF BROADCASTERS" in [f["norm_key"] for f in d["filers"]]
    assert d["docket_participation"]
    assert "joint_participation" in d

def test_rule_history():
    d = get("/rule/73.3572/history")
    assert d["section"] == "47 CFR 73.3572"
    assert any("82 FR 18240" == x["citation"] for x in d["amendment_chain"]), "FCC-17-29 R&O missing"

def test_coalition():
    d = get("/coalition/Microsoft?community_size=10")
    assert d["seed"] == "MICROSOFT"
    assert any("GOOGLE" in str(m) for m in d["community"] + [str(x) for x in d.get("pagerank", [])]) or d["community"]

def test_topic_positions():
    d = get("/topic/affiliate-network-relationship/positions")
    assert d["topic"]["topic_id"] == "affiliate-network-relationship"
    issue_ids = {i["issue_id"] for i in d["issues"]}
    assert {"25-322:I02", "25-322:I04", "25-322:I11"} <= issue_ids
    assert d["summary"]["issues"] == 3

def test_spectrum_term_filings():
    d = get("/spectrum/term/band-sdars-2320-2345/filings?since=2025-12-19")
    assert d["term"]["term_id"] == "band-sdars-2320-2345"
    assert d["filters"]["since"] == "2025-12-19"
    assert d["summary"]["filings"] > 0
    assert any(g["docket"] == "26-54" for g in d["dockets"])
    sample = next(f for g in d["dockets"] for f in g["filings"])
    ev = sample["evidence"][0]
    assert ev["evidence_span"] and ev["matched_text"]
    assert ev["method"] in ("numeric_range", "channel_alias", "synonym_alias")
    d_parent = get("/spectrum/term/uhf-tv-470-608/filings?since=2025-12-19")
    assert "uhf-tv-tband-470-512" in d_parent["resolved_term_ids"]
    assert "uhf-tv-broadcast-512-608" in d_parent["resolved_term_ids"]

def test_docket_topic_census_and_anchor():
    payload = json.dumps({
        "terms": ["BPS", "ATSC 3.0", "470-608"],
        "literal_checks": ["570-608", "470-608"],
        "max_filings": 60,
    }).encode()
    req = urllib.request.Request(
        BASE + "/docket/25-110/topic-census",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode())
    assert d["docket"] == "25-110"
    assert d["corpus_stats"]["total_chunks"] == 7875
    lit = {x["literal"]: x for x in d["literal_checks"]}
    assert lit["570-608"]["qdrant_chunks"] == 0
    assert lit["570-608"]["anchor_hits"] == 0
    assert lit["470-608"]["qdrant_docs"] >= 2
    assert d["v2_positions"]["matched_positions"] > 100
    assert d["anchor_document"]["file"] == "noi.txt"
    anc = get("/docket/25-110/anchor?query=BPS|73.624")
    assert anc["anchor_file"] == "noi.txt"
    assert len(anc["query_hits"]) >= 1


def test_edocs_documents_live():
    d = get("/documents/edocs?file_number=0011022019&include_excerpt=true")
    assert d["count"] >= 1
    by_num = {doc["doc_number"]: doc for doc in d["documents"]}
    assert "DA-25-535" in by_num
    da = by_num["DA-25-535"]
    assert d["documents"][0]["doc_number"] == "DA-25-535"
    assert da["doc_source"] == "edocs"
    assert da["doc_type"] == "MO&O"
    assert da["fcc_doc_type"] == "MO&O / Recon"
    assert da["bureaus"] == ["WTB"]
    assert da["adopted_date"] == "2025-06-20"
    assert da["released_date"] == "2025-06-20"
    assert da["digest_date"] == "2025-06-23"
    assert "0011022019" in da["file_numbers"]
    assert da["dockets"] == []
    assert da["attachment_sha256"] and len(da["attachment_sha256"]) == 64
    assert "IT IS ORDERED" in (da["excerpt"] or "")

    # Weekly WTB Transaction Actions PN Report No. 19674
    if "DOC-412634" in by_num:
        assert by_num["DOC-412634"]["report_number"] == "19674"
        assert "0011022019" in (by_num["DOC-412634"]["excerpt"] or "")

    # Single-doc endpoint + enriched docketed ECFS uploads (zero duplicates)
    s_da = get("/documents/edocs/DA-25-535")
    assert s_da["document_key"] == "fcc:DA-25-535"
    assert "IT IS ORDERED" in (s_da["excerpt"] or "")

    s_776 = get("/documents/edocs/DA-24-776?include_excerpt=false")
    assert s_776["document_key"] == "edocs:404505"
    assert s_776["doc_source"] == "ecfs"
    assert "24-240" in s_776["dockets"]
    assert "WTB" in s_776["bureaus"]

    s_20 = get("/documents/edocs/FCC-25-20?include_excerpt=false")
    assert s_20["document_key"] == "edocs:410458"
    assert s_20["doc_source"] == "ecfs"
    assert "25-110" in s_20["dockets"]


def test_404s():
    for path in [
        "/docket/99-999/dossier", "/filer/ZZZZNOPE/profile",
        "/rule/99.9999/history", "/spectrum/term/no-such-term/filings",
        "/documents/edocs/DA-99-99999",
    ]:
        try:
            get(path)
            raise AssertionError(f"{path} should 404")
        except urllib.error.HTTPError as e:
            assert e.code == 404
