"""Move 3 — mention-level provenance.

Every FDG3Mention must carry the raw ECFS filer string (`filer_name_raw`), the
filing's stable handle (`id_submission`), and the filing date (`as_of`). The raw
string is evidence: it must survive byte-for-byte, never normalized.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

V3 = Path("/mnt/data/_ECFS_/gold_v3")
BUNDLE = V3 / "filings" / "1042817716000.filing.json"
DOCUMENT = V3 / "document" / "noi-25-110.document.json"

pytestmark = pytest.mark.skipif(
    not (BUNDLE.exists() and DOCUMENT.exists()),
    reason="gold_v3 bundle or document missing",
)


def _capture_mention_rows(monkeypatch, bundle):
    from load import load_v3_graph as loader

    captured = {}

    def fake_bnode(label, key, rows, extra=""):
        if label == "FDG3Mention":
            captured["rows"] = rows

    monkeypatch.setattr(loader, "bnode", fake_bnode)
    monkeypatch.setattr(loader, "run_write", lambda *a, **k: [])
    monkeypatch.setattr(loader, "bedge", lambda *a, **k: None)

    loader.load_filing(bundle)
    return captured["rows"]


def test_every_mention_carries_raw_provenance(monkeypatch):
    bundle = json.loads(BUNDLE.read_text())

    rows = _capture_mention_rows(monkeypatch, bundle)

    assert rows, "loader produced no FDG3Mention rows"
    raw = bundle["document"]["filer"]
    sid = bundle["submission_id"]
    as_of = bundle["document"]["date"]
    assert raw == "Wi-Fi Alliance"
    for row in rows:
        assert row["filer_name_raw"] == raw
        assert row["id_submission"] == sid
        assert row["as_of"] == as_of


def test_raw_filer_string_is_not_normalized(monkeypatch):
    """filer_name_raw is the ECFS string verbatim, not lowercased or stripped."""
    bundle = json.loads(BUNDLE.read_text())
    raw = bundle["document"]["filer"]
    rows = _capture_mention_rows(monkeypatch, bundle)
    assert {row["filer_name_raw"] for row in rows} == {raw}
