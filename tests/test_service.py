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

def test_404s():
    for path in ["/docket/99-999/dossier", "/filer/ZZZZNOPE/profile", "/rule/99.9999/history"]:
        try:
            get(path)
            raise AssertionError(f"{path} should 404")
        except urllib.error.HTTPError as e:
            assert e.code == 404
