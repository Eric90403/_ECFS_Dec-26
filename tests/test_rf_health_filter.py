import json
import sys
from pathlib import Path

from fetch import fetch_filing_texts as fft
from lib import rf_health_filter as rfh


def _write_collection(path: Path) -> None:
    path.write_text(
        "version: 1\n"
        "clusters:\n"
        "  - id: test-dumper\n"
        "    canonical_name: Kevin Mottus\n"
        "    status: confirmed\n"
        "    normalized_keys:\n"
        "      - KEVIN MOTTUS\n"
        "      - KEIVN MOTTUS\n"
        "    raw_variants:\n"
        "      - KEVIN MOTTUS\n"
        "      - KEIVN MOTTUS\n"
        "      - KEVIN MOTTUS .\n"
        "      - Kevin Mottus\n"
    )


def test_collection_matches_spelling_variants_only_for_confirmed(tmp_path):
    path = tmp_path / "rf_health_nuts.yaml"
    _write_collection(path)
    collection = rfh.load_filter(path)
    for name in ["KEVIN MOTTUS", "Kevin Mottus", "KEVIN MOTTUS .", "keivn mottus"]:
        assert collection.match_name(name) is not None, name
    assert collection.match_name("National Association of Broadcasters") is None
    assert collection.match_name("") is None

    path.write_text(path.read_text().replace("status: confirmed", "status: possible"))
    assert rfh.load_filter(path).match_name("KEVIN MOTTUS") is None


def test_record_matching_uses_all_filers(tmp_path):
    path = tmp_path / "rf_health_nuts.yaml"
    _write_collection(path)
    collection = rfh.load_filter(path)
    record = {"filers": [{"name": "Someone Else"}, {"name": "Kevin Mottus"}]}
    assert rfh.match_record(record, collection).id == "test-dumper"
    assert rfh.match_record({"filers": [{"name": "NAB"}]}, collection) is None


def test_excluded_sids_latest_first_dedup_and_standard_only(tmp_path):
    raw = tmp_path / "raw"
    d = raw / "ecfs-filings" / "99-999"
    d.mkdir(parents=True)
    rows = [
        {"id_submission": "S1", "express_comment": 0,
         "filers": [{"name": "Kevin Mottus"}], "documents": []},
        {"id_submission": "S2", "express_comment": 0,
         "filers": [{"name": "Legit Filer"}], "documents": []},
        {"id_submission": "S3", "express_comment": 1,
         "filers": [{"name": "KEVIN MOTTUS"}], "documents": []},
    ]
    (d / "2026-12-01.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    # older snapshot duplicate must not double count
    (d / "2026-11-30.jsonl").write_text(json.dumps(rows[0]) + "\n")

    path = tmp_path / "rf_health_nuts.yaml"
    _write_collection(path)
    got = rfh.excluded_sids_for_docket(
        "99-999", rfh.load_filter(path), raw_root=raw)
    assert got == ["S1"]


def test_write_excluded_audit_merges_and_dedupes(tmp_path):
    path = tmp_path / "manifest_excluded.jsonl"
    rfh.write_excluded_audit(path, [
        {"sid": "S2", "cluster": "x"},
        {"sid": "S1", "cluster": "x"},
    ])
    rfh.write_excluded_audit(path, [{"sid": "S2", "cluster": "y", "reason": "rescan"}])
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert rows == [
        {"sid": "S1", "cluster": "x"},
        {"sid": "S2", "cluster": "y", "reason": "rescan"},
    ]


def test_fetch_filing_texts_skips_excluded_before_any_conversion(tmp_path, monkeypatch):
    docket = "99-999"
    raw = tmp_path / "raw"
    d = raw / "ecfs-filings" / docket
    d.mkdir(parents=True)
    rows = [
        {"id_submission": "S_RF", "express_comment": 0,
         "submissiontype": {"short": "NOTICE"},
         "filers": [{"name": "KEVIN MOTTUS"}],
         "documents": [{"filename": "EMF Radiation Health.pdf"}]},
        {"id_submission": "S_OK", "express_comment": 0,
         "submissiontype": {"short": "COMMENT"},
         "filers": [{"name": "Legit Filer"}],
         "documents": [{"filename": "ATSC 3.0 comments.pdf"}]},
    ]
    (d / "2026-12-16.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")
    collection_path = tmp_path / "rf_health_nuts.yaml"
    _write_collection(collection_path)
    text_root = raw / "ecfs-filing-text"
    monkeypatch.setattr(fft.config, "RAW_ROOT", raw)
    monkeypatch.setattr(fft.config, "RF_HEALTH_EXCLUSIONS_PATH", collection_path)
    monkeypatch.setattr(fft, "TEXT_ROOT", text_root)

    fetched = []

    def fake_fetch_json(url):
        fetched.append(url.rsplit("=", 1)[-1])
        sid = url.rsplit("=", 1)[-1]
        return [{"file_name": "att.pdf",
                 "location": "https://www.fcc.gov/ecfs/document/12345/1"}]

    def fake_save(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF-1.4")

    def fake_pdftotext(pdf, txt):
        txt.write_text("valid attachment prose " * 20)
        return 1, None

    monkeypatch.setattr(fft, "fetch_json", fake_fetch_json)
    monkeypatch.setattr(fft, "save", fake_save)
    monkeypatch.setattr(fft, "pdftotext", fake_pdftotext)
    monkeypatch.setattr(sys, "argv", ["fetch_filing_texts.py", docket])
    assert fft.main() == 0
    assert fetched == ["S_OK"]
    assert not (text_root / docket / "S_RF").exists()
    audit = [json.loads(line) for line in
             (text_root / docket / "manifest_excluded.jsonl").read_text().splitlines()]
    assert [r["sid"] for r in audit] == ["S_RF"]
    assert audit[0]["cluster_id"] == "test-dumper"
    manifest = [json.loads(line) for line in
                (text_root / docket / "manifest.jsonl").read_text().splitlines()]
    assert [r["sid"] for r in manifest] == ["S_OK"]


def test_contains_norms_catches_cofiler_and_role_variants(tmp_path):
    path = tmp_path / "rf.yaml"
    path.write_text(
        "version: 1\n"
        "clusters:\n"
        "  - id: kevin-mottus\n"
        "    canonical_name: KEVIN MOTTUS\n"
        "    status: confirmed\n"
        "    normalized_keys:\n"
        "      - KEVIN MOTTUS\n"
        "      - OUTREACH DIRECTOR AT CA BRAIN TUMOR ASSOCIATION\n"
        "    raw_variants: [KEVIN MOTTUS]\n"
        "    contains_norms: [KEVIN MOTTUS]\n"
        "  - id: theodora-scarato\n"
        "    canonical_name: Theodora Scarato\n"
        "    status: confirmed\n"
        "    contains_norms: [SCARATO]\n"
    )
    c = rfh.load_filter(path)
    assert c.match_name("Kevin Mottus, Outreach Director CA Brain Tumor Assn.")
    assert c.match_name("Outreach Director at CA Brain Tumor Assn.")
    assert c.match_name("Theodora Scarato, Environmental Health Trust")
    assert c.match_name("Coalition for Safe Tech") is None
