import json

from tools.extract_positions import (build_prompt, build_extraction,
                                     load_state, save_state, select_candidates)

ISSUES = [{"issue_id": "25-110:I01", "name": "Lower 900 MHz",
           "description": "band plan"}]
CANDS = [{"id": 7, "page": 3, "text": "The swap causes harmful interference."}]


def test_build_prompt_contains_issue_and_chunk():
    prompt = build_prompt(ISSUES, CANDS)
    assert "25-110:I01" in prompt and "chunk_id=7 page=3" in prompt


def test_build_extraction_validates_quotes():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": None,
                          "arguments": [{"arg_type": "interference",
                                         "claim_span": {"quote": "The swap causes harmful interference.",
                                                        "page": 3, "chunk_id": 7},
                                         "evidence_spans": []}]}]}
    extraction, errors = build_extraction(
        obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert errors == []
    assert extraction["submission_id"] == "S1"
    assert extraction["extractor_version"] == "extract-v4"  # D63 bump
    assert extraction["valid_position_indices"] == [0]


def test_build_extraction_flags_hallucinated_quote():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": None,
                          "arguments": [{"arg_type": "interference",
                                         "claim_span": {"quote": "invented text",
                                                        "page": 3, "chunk_id": 7},
                                         "evidence_spans": []}]}]}
    _, errors = build_extraction(obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert any("not in source" in error for error in errors)


def test_build_extraction_checks_cited_chunk_and_page():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "arguments": [{"arg_type": "interference",
                                         "claim_span": {"quote": "The swap causes harmful interference.",
                                                        "page": 4, "chunk_id": 7},
                                         "evidence_spans": []}]}]}
    _, errors = build_extraction(obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert any("page does not match" in error for error in errors)


def test_repair_prompt_contains_errors_and_original_json():
    from tools.extract_positions import repair_prompt
    prompt = repair_prompt("BASE", {"positions": []}, ["bad quote"])
    assert "BASE" in prompt and "bad quote" in prompt
    assert "corrected JSON only" in prompt


def test_bare_single_position_is_wrapped():
    from tools.extract_positions import normalize_extraction_obj
    bare = {"issue_id": "25-110:I01", "stance": "support"}
    assert normalize_extraction_obj(bare) == {"positions": [bare]}
    assert normalize_extraction_obj([bare]) == {"positions": [bare]}


def test_state_roundtrip(tmp_path):
    path = tmp_path / "state.json"
    assert load_state(path) == {"done": []}
    save_state(path, {"done": ["S1"]})
    assert load_state(path) == {"done": ["S1"]}


def test_candidate_cap_covers_later_issues():
    chunks = [{"id": 1, "vector": [1, 0], "page": 1, "text": "a"},
              {"id": 2, "vector": [0, 1], "page": 1, "text": "b"}]
    issue_vectors = {"25-110:I01": [1, 0], "25-110:I02": [0, 1]}
    issues = [{"issue_id": "25-110:I01"}, {"issue_id": "25-110:I02"}]
    _, candidates = select_candidates(issues, issue_vectors, chunks, 1, 2)
    assert [chunk["id"] for chunk in candidates] == [1, 2]


def test_candidates_full_coverage_under_cap():
    # D64: short filings pass every chunk, regardless of vector rank or k
    chunks = [{"id": i, "vector": [1, 0], "page": 1, "text": str(i)}
              for i in range(1, 6)]
    issues = [{"issue_id": "25-110:I01"}]
    _, candidates = select_candidates(issues, {"25-110:I01": [1, 0]}, chunks, 1, 100)
    assert [chunk["id"] for chunk in candidates] == [1, 2, 3, 4, 5]
    # over the cap: per-issue top-k round-robin applies
    _, capped = select_candidates(issues, {"25-110:I01": [1, 0]}, chunks, 2, 2)
    assert len(capped) == 2


def test_workers_and_max_inflight_bound_concurrency_and_resume(tmp_path, monkeypatch):
    import sys
    import threading
    import time
    import types
    from tools import extract_positions as ep

    # Stub qdrant_client so this runs in the offline repo venv
    fake_qc = types.ModuleType("qdrant_client")
    fake_qc.QdrantClient = lambda url=None, timeout=120: object()
    monkeypatch.setitem(sys.modules, "qdrant_client", fake_qc)

    enrich_root = tmp_path / "enrichment"
    docket_dir = enrich_root / "25-110"
    docket_dir.mkdir(parents=True)
    (docket_dir / "issues.json").write_text(json.dumps(ISSUES))
    (docket_dir / "issue_vectors.json").write_text(json.dumps({"25-110:I01": [1.0, 0.0]}))
    sids_file = tmp_path / "sids.txt"
    sids_file.write_text("S1\nS2\nS3\nS4\nS5\n")
    out_dir = tmp_path / "run_out"
    out_dir.mkdir()
    # Pre-mark S1 done to verify resume under --workers
    save_state(out_dir / ".extract_state.json", {"done": ["S1"], "windows_done": []})

    monkeypatch.setattr(ep.config, "ENRICH_ROOT", enrich_root)
    monkeypatch.setattr(ep.config, "RAW_ROOT", tmp_path / "raw")

    def _fake_scroll(client, collection, sid):
        # S2 has 4 chunks (> window_threshold=2 -> windowed across 2 windows); others have 1 chunk
        if sid == "S2":
            return [
                {"id": i, "vector": [1.0, 0.0], "page": i, "text": f"Window text {i} for {sid}."}
                for i in range(1, 5)
            ]
        return [{"id": 7, "vector": [1.0, 0.0], "page": 3, "text": "The swap causes harmful interference."}]

    monkeypatch.setattr(ep, "scroll_filing_vectors", _fake_scroll)

    active = {"cur": 0, "peak": 0}
    lock = threading.Lock()
    seen_calls = {"n": 0}

    def _fake_extract_json(prompt, max_tokens, *, system=None, reasoning_effort=None):
        with lock:
            active["cur"] += 1
            active["peak"] = max(active["peak"], active["cur"])
            seen_calls["n"] += 1
        time.sleep(0.03)
        with lock:
            active["cur"] -= 1
        return ({"positions": []}, False)

    monkeypatch.setattr(ep, "extract_json", _fake_extract_json)

    rc = ep.main([
        "25-110",
        "--out-dir", str(out_dir),
        "--sids-file", str(sids_file),
        "--cached-vectors-only",
        "--workers", "4",
        "--max-inflight", "2",
        "--window-threshold", "2",
        "--window-chars", "40",
        "--window-overlap", "0",
        "--window-concurrency", "2",
    ])
    assert rc == 0
    assert active["peak"] == 2  # actually concurrent (>1) and strictly bounded (<=2)
    assert seen_calls["n"] >= 5  # S3, S4, S5 + multiple windows of S2 (S1 skipped)
    state = load_state(out_dir / ".extract_state.json")
    assert set(state["done"]) == {"S1", "S2", "S3", "S4", "S5"}
    assert not (out_dir / "extractions" / "S1.json").exists()
    for sid in ("S2", "S3", "S4", "S5"):
        assert (out_dir / "extractions" / f"{sid}.json").exists()
    assert list(out_dir.glob("*.tmp")) == []
    assert list((out_dir / "extractions").glob("*.tmp")) == []


def test_extract_chunks_repair_never_drops_already_valid_positions(monkeypatch):
    from types import SimpleNamespace
    from tools import extract_positions as ep

    issues = [
        {"issue_id": "26-263:I01", "name": "Issue 1"},
        {"issue_id": "26-263:I02", "name": "Issue 2"},
        {"issue_id": "26-263:I03", "name": "Issue 3"},
    ]
    ivecs = {i["issue_id"]: [1.0, 0.0] for i in issues}
    chunks = [
        {"id": 1, "vector": [1.0, 0.0], "page": 1, "text": "Sentence one supports I01. Sentence two supports I02."},
    ]
    calls = []

    def fake_extract_json(prompt, max_tokens, *, system=None, reasoning_effort=None):
        calls.append(prompt)
        if len(calls) == 1:
            # Initial call: 2 valid positions (I01, I02) + 1 invalid position (I03 hallucinated quote)
            return ({
                "positions": [
                    {
                        "issue_id": "26-263:I01",
                        "stance": "support",
                        "recommendation": None,
                        "arguments": [{"arg_type": "other", "claim_span": {"quote": "Sentence one supports I01.", "page": 1, "chunk_id": 1}, "evidence_spans": []}],
                    },
                    {
                        "issue_id": "26-263:I02",
                        "stance": "support",
                        "recommendation": None,
                        "arguments": [{"arg_type": "other", "claim_span": {"quote": "Sentence two supports I02.", "page": 1, "chunk_id": 1}, "evidence_spans": []}],
                    },
                    {
                        "issue_id": "26-263:I03",
                        "stance": "oppose",
                        "recommendation": None,
                        "arguments": [{"arg_type": "other", "claim_span": {"quote": "Hallucinated sentence.", "page": 1, "chunk_id": 1}, "evidence_spans": []}],
                    },
                ]
            }, False)
        # Lazy repair call: drops I02 and I03, returning only I01 with 0 errors
        return ({
            "positions": [
                {
                    "issue_id": "26-263:I01",
                    "stance": "support",
                    "recommendation": None,
                    "arguments": [{"arg_type": "other", "claim_span": {"quote": "Sentence one supports I01.", "page": 1, "chunk_id": 1}, "evidence_spans": []}],
                }
            ]
        }, False)

    monkeypatch.setattr(ep, "extract_json", fake_extract_json)
    args = SimpleNamespace(k=8, cap=100, max_tokens=4096, reasoning_effort="xhigh")
    result = ep.extract_chunks("S_PET", "26-263", issues, ivecs, chunks, args)
    valid_issues = {
        result["positions"][idx]["issue_id"]
        for idx in result["valid_position_indices"]
    }
    assert valid_issues == {"26-263:I01", "26-263:I02"}
    assert result["validation_errors"] == []


def test_extract_json_rejects_length_truncation_and_escalates_budget(monkeypatch):
    from tools import extract_positions as ep

    calls = []

    def fake_chat(messages, *, max_tokens=8192, temperature=0.0, thinking=True,
                  reasoning_effort=None, thinking_token_budget=None, timeout=600, attempts=4):
        calls.append({"max_tokens": max_tokens, "reasoning_effort": reasoning_effort})
        if len(calls) == 1:
            # Even if content contains a partial inner object, finish_reason='length' must be rejected
            return {
                "content": '{"positions": [{"issue_id": "24-99:I01", "stance": "support"}, {"issue_id": "24-99:I02"',
                "reasoning": "...",
                "finish_reason": "length",
                "usage": {},
            }
        return {
            "content": '{"positions": [{"issue_id": "24-99:I01", "stance": "support"}, {"issue_id": "24-99:I02", "stance": "oppose"}]}',
            "reasoning": "...",
            "finish_reason": "stop",
            "usage": {},
        }

    monkeypatch.setattr(ep, "chat", fake_chat)
    obj, fell_back = ep.extract_json("prompt", 32768, reasoning_effort="high")
    assert fell_back is False
    assert len(obj["positions"]) == 2
    assert calls == [
        {"max_tokens": 32768, "reasoning_effort": "high"},
        {"max_tokens": 65536, "reasoning_effort": "high"},
    ]


def test_extract_json_falls_back_to_low_after_double_length_truncation(monkeypatch):
    from tools import extract_positions as ep

    calls = []

    def fake_chat(messages, *, max_tokens=8192, temperature=0.0, thinking=True,
                  reasoning_effort=None, thinking_token_budget=None, timeout=600, attempts=4):
        calls.append({"max_tokens": max_tokens, "reasoning_effort": reasoning_effort})
        if len(calls) <= 2:
            return {"content": "", "reasoning": "...", "finish_reason": "length", "usage": {}}
        return {"content": '{"positions": []}', "reasoning": "...", "finish_reason": "stop", "usage": {}}

    monkeypatch.setattr(ep, "chat", fake_chat)
    obj, fell_back = ep.extract_json("prompt", 65536, reasoning_effort="high")
    assert fell_back is True
    assert obj == {"positions": []}
    assert calls == [
        {"max_tokens": 65536, "reasoning_effort": "high"},
        {"max_tokens": 131072, "reasoning_effort": "high"},
        {"max_tokens": 131072, "reasoning_effort": "low"},
    ]


def test_extract_json_raises_when_fallback_also_truncated(monkeypatch):
    import pytest
    from tools import extract_positions as ep

    monkeypatch.setattr(
        ep, "chat",
        lambda *a, **kw: {"content": '{"positions": []}', "reasoning": "", "finish_reason": "length", "usage": {}},
    )
    with pytest.raises(ValueError, match="truncated completion"):
        ep.extract_json("prompt", 65536, reasoning_effort="high")
