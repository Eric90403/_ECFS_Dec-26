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


def test_404s():
    for path in [
        "/docket/99-999/dossier", "/filer/ZZZZNOPE/profile",
        "/rule/99.9999/history", "/spectrum/term/no-such-term/filings",
    ]:
        try:
            get(path)
            raise AssertionError(f"{path} should 404")
        except urllib.error.HTTPError as e:
            assert e.code == 404
