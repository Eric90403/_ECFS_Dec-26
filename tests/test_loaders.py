"""Loader idempotency + mutation tests (graph, offline — no API calls)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.graph import run

def snapshot():
    rows = run("""
        MATCH (n) WITH count(n) AS nodes
        MATCH ()-[r]->() RETURN nodes, count(r) AS edges
    """)
    return (rows[0]["nodes"], rows[0]["edges"])

def test_loader_rerun_is_noop():
    """Re-running load_filings must not change node/edge counts.
    Uses the loader's own code path via subprocess to mirror ETL exactly."""
    import subprocess
    before = snapshot()
    res = subprocess.run(
        [sys.executable, str(Path(__file__).parent.parent / "load" / "load_filings.py")],
        capture_output=True, text=True, timeout=1200)
    assert res.returncode == 0, res.stderr[-400:]
    after = snapshot()
    assert before == after, f"loader mutated the graph: {before} -> {after}"

def test_no_staff_filed_by():
    n = run("MATCH (:Filing {is_staff_upload:1})-[r:FILED_BY]->() RETURN count(r) AS c")[0]["c"]
    assert n == 0

def test_express_text_hashes_conform_d48():
    """Any surviving express text_hash must re-derive under the D48 spec
    (control chars folded, not stripped)."""
    import json
    from lib.text_hash import text_hash
    from lib import config
    src = config.RAW_ROOT / "ecfs-filing-text"
    rows = []
    if src.exists():
        for f in sorted(src.glob("*.jsonl")):
            for line in f.open():
                d = json.loads(line)
                if "error" not in d and d.get("text_data") is not None:
                    rows.append(d)
    if not rows:
        return  # D38: cache purged; vacuous pass
    checked = 0
    for d in rows[:100]:
        g = run("MATCH (f:Filing {submission_id:$s}) RETURN f.text_hash AS h",
                s=d["id_submission"])
        if g and g[0]["h"]:
            assert g[0]["h"] == text_hash(d["text_data"]), f"stale hash {d['id_submission']}"
            checked += 1
    assert checked > 0


def test_edocs_loader_rerun_is_noop_and_zero_duplicates():
    """Re-running load_edocs must not change node/edge counts, and DA-24-776/FCC-25-20/DA-25-535 have 1 node each."""
    import subprocess
    before = snapshot()
    res = subprocess.run(
        [sys.executable, str(Path(__file__).parent.parent / "load" / "load_edocs.py")],
        capture_output=True, text=True, timeout=300)
    assert res.returncode == 0, res.stderr[-400:]
    after = snapshot()
    assert before == after, f"load_edocs mutated the graph: {before} -> {after}"

    for dn in ("DA-25-535", "DOC-412634", "DA-24-776", "FCC-25-20"):
        c = run(
            "MATCH (d:Document {doc_number:$dn}) WHERE d.doc_source IN ['ecfs','edocs'] RETURN count(d) AS c",
            dn=dn,
        )[0]["c"]
        assert c == 1, f"expected exactly 1 Document for {dn}, got {c}"
