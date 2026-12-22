import json

from lib import rf_health_filter as rfh
from tools import scan_rf_health_nuts as scan_mod


def _write_raw(tmp_path, docket="99-999"):
    raw_dir = tmp_path / "ecfs-filings" / docket
    raw_dir.mkdir(parents=True)
    rows = []

    # Serial RF-health dumper: 6 filings, 150 pages each, 2 RF-health attachments.
    for i in range(6):
        rows.append({
            "id_submission": f"RF{i}",
            "express_comment": 0,
            "submissiontype": {"short": "NOTICE"},
            "filers": [{"name": "KEVIN MOTTUS"}],
            "date_received": f"2020-01-0{i + 1}",
            "total_page_count": 150,
            "documents": [
                {"filename": "FCC Comment7-KevinCABTA-Kevin Mottus.pdf"},
                {"filename": "EMF Health Effects and Cell Tower Cancer.pdf"},
            ],
        })
    # Typo spelling with RF evidence should fold into the confirmed cluster.
    rows.append({
        "id_submission": "RF_TYPO",
        "express_comment": 0,
        "submissiontype": {"short": "COMMENT"},
        "filers": [{"name": "KEIVN MOTTUS"}],
        "date_received": "2020-02-01",
        "total_page_count": 150,
        "documents": [
            {"filename": "FCC Comment7-KevinCABTA-Kevin Mottus.pdf"},
            {"filename": "RF Radiation DNA Damage.pdf"},
        ],
    })
    # Legitimate frequent commenter: many short on-topic filings, no dump.
    for i in range(25):
        rows.append({
            "id_submission": f"NAB{i}",
            "express_comment": 0,
            "submissiontype": {"short": "COMMENT"},
            "filers": [{"name": "National Association of Broadcasters"}],
            "date_received": "2020-03-01",
            "total_page_count": 5,
            "documents": [{"filename": f"ATSC 3.0 Next Gen TV comments {i}.pdf"}],
        })
    (raw_dir / "2026-12-16.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")


def test_scan_finds_serial_rf_dumper_and_merges_typo_variant(tmp_path):
    _write_raw(tmp_path)
    result = scan_mod.scan(
        ["99-999"], raw_root=tmp_path, text_root=tmp_path / "ecfs-filing-text",
        chunks_root=tmp_path / "chunks", enrich_root=tmp_path / "enrichment")
    assert result["counts"]["candidates"] == 1
    c = result["candidates"][0]
    assert c["bucket"] == "rf_health_nut_candidate"
    assert c["canonical_name"] == "KEVIN MOTTUS"
    assert set(c["raw_variants"]) == {"KEVIN MOTTUS", "KEIVN MOTTUS"}
    assert c["filings"] == 7
    assert c["rf_filename_docs"] == 7
    assert c["near_variant_merges"][0]["absorbed_key"] == "KEIVN MOTTUS"


def test_llm_adjudication_is_cached_and_can_confirm_collection(tmp_path, monkeypatch):
    _write_raw(tmp_path)
    result = scan_mod.scan(
        ["99-999"], raw_root=tmp_path, text_root=tmp_path / "ecfs-filing-text",
        chunks_root=tmp_path / "chunks", enrich_root=tmp_path / "enrichment")
    out = tmp_path / "out"
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(kwargs)
        return {"content": json.dumps({
            "label": "rf_health_nut",
            "confidence": 0.96,
            "evidence": ["serial huge RF-health dumps"],
            "rationale": "Repeated off-topic RF-health document dumps.",
        })}

    monkeypatch.setattr(scan_mod, "chat", fake_chat)
    scan_mod.run_llm_adjudication(result, out, max_inflight=2)
    assert len(calls) == 1
    cluster = result["candidates"][0]
    assert cluster["llm"]["label"] == "rf_health_nut"
    assert cluster["llm"]["cached"] is False
    scan_mod.write_collection(tmp_path / "rf.yaml", result)
    collection = rfh.load_filter(tmp_path / "rf.yaml")
    assert collection.match_name("Kevin Mottus") is not None
    assert collection.match_name("NAB") is None

    # Re-run uses cache, no extra LLM call.
    scan_mod.run_llm_adjudication(result, out, max_inflight=2)
    assert len(calls) == 1
    assert result["candidates"][0]["llm"]["cached"] is True


def test_write_collection_defaults_to_proposed_without_llm(tmp_path):
    _write_raw(tmp_path)
    result = scan_mod.scan(
        ["99-999"], raw_root=tmp_path, text_root=tmp_path / "ecfs-filing-text",
        chunks_root=tmp_path / "chunks", enrich_root=tmp_path / "enrichment")
    path = tmp_path / "rf.yaml"
    scan_mod.write_collection(path, result)
    assert "status: proposed" in path.read_text()
    # Proposed clusters are inactive until approved.
    assert rfh.load_filter(path).match_name("KEVIN MOTTUS") is None


def test_attachment_heavy_zero_page_dumper_caught_but_generic_5g_ignored(tmp_path):
    raw_dir = tmp_path / "ecfs-filings" / "98-888"
    raw_dir.mkdir(parents=True)
    rows = []
    for i in range(2):
        rows.append({
            "id_submission": f"SCAR{i}",
            "express_comment": 0,
            "submissiontype": {"short": "COMMENT"},
            "filers": [{"name": "Theodora Scarato"}],
            "total_page_count": 0,
            "documents": [
                {"filename": "Electromagnetic Fields and Cancer Study.pdf"}
                for _ in range(15)
            ],
        })
    for i in range(2):
        rows.append({
            "id_submission": f"G5{i}",
            "express_comment": 0,
            "submissiontype": {"short": "COMMENT"},
            "filers": [{"name": "5G Broadcast Vendor"}],
            "total_page_count": 0,
            "documents": [
                {"filename": "5G Broadcast technical comments.pdf"}
                for _ in range(15)
            ],
        })
    (raw_dir / "2026-12-16.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")
    result = scan_mod.scan(
        ["98-888"], raw_root=tmp_path, text_root=tmp_path / "ecfs-filing-text",
        chunks_root=tmp_path / "chunks", enrich_root=tmp_path / "enrichment")
    rf = [c for c in result["candidates"]
          if c["bucket"] == "rf_health_nut_candidate"]
    assert [c["canonical_name"] for c in rf] == ["Theodora Scarato"]
