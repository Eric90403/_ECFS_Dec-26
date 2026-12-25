import json
from tools import extract_issues
from tools.extract_issues import build_issues

SRC = "12. We seek comment on the Lower 900 MHz band plan. Should we reconfigure it?"


def test_build_issues_assigns_ids_and_validates_quotes():
    raw = {"issues": [{"name": "Lower 900 MHz band plan", "category": "spectrum",
                       "noi_para": 12, "description": "band plan",
                       "quote": "We seek comment on the Lower 900 MHz band plan."}]}
    issues, errors = build_issues(raw, SRC, "25-110")
    assert issues[0]["issue_id"] == "25-110:I01"
    assert issues[0]["source"] == "noi_question"
    assert errors == []


def test_build_issues_flags_bad_quote_and_category():
    raw = {"issues": [{"name": "X", "category": "nope", "noi_para": 1,
                       "quote": "not in source"}]}
    _, errors = build_issues(raw, SRC, "25-110")
    assert any("category" in error for error in errors)
    assert any("quote" in error for error in errors)


def test_build_issues_rejects_non_list():
    issues, errors = build_issues({"issues": {}}, SRC, "25-110")
    assert issues == [] and "list" in errors[0]


def test_build_issues_supports_petition_plus_public_notice_unnumbered():
    pn_text = "The Media Bureau seeks comment on whether LPTV stations may voluntarily use 5G Broadcast."
    pet_text = "XGN proposes that adopting LPTV stations offer a free-to-air linear stream and reserve public safety bandwidth."
    raw = {"issues": [
        {"name": "Voluntary LPTV 5G Broadcast authorization", "category": "broadcast",
         "noi_para": None, "anchor_ref": "DA-26-1000 p. 1", "source_role": "public_notice",
         "source_doc": "DA-26-1000", "description": "Allow LPTV stations to adopt 5G Broadcast.",
         "quote": "The Media Bureau seeks comment on whether LPTV stations may voluntarily use 5G Broadcast."},
        {"name": "Mandatory free-to-air stream and public safety reserve", "category": "public_safety",
         "noi_para": None, "anchor_ref": "Petition p. 2", "source_role": "petition",
         "source_doc": "sid:26110070329", "description": "Require free-to-air stream + public safety capacity.",
         "quote": "XGN proposes that adopting LPTV stations offer a free-to-air linear stream and reserve public safety bandwidth."},
    ]}
    issues, errors = build_issues(raw, pn_text + "\n" + pet_text, "26-263", mode="petition_public_notice")
    assert errors == []
    assert [i["issue_id"] for i in issues] == ["26-263:I01", "26-263:I02"]
    assert [i["source"] for i in issues] == ["pn_question", "petition_proposal"]
    assert issues[0]["source_doc"] == "DA-26-1000"
    assert issues[1]["anchor_ref"] == "Petition p. 2"


def test_main_reads_anchor_manifest_and_retries_parse_failure(tmp_path, monkeypatch):
    pn_txt = tmp_path / "01_pn.txt"
    pet_txt = tmp_path / "02_pet.txt"
    pn_txt.write_text("The Media Bureau seeks comment on 5G Broadcast rules.")
    pet_txt.write_text("XGN requests voluntary 3GPP Release 16 authorization for LPTV.")
    manifest = tmp_path / "anchor_manifest.json"
    manifest.write_text(json.dumps({
        "docket": "26-263",
        "mode": "petition_public_notice",
        "documents": [
            {"role": "public_notice", "label": "DA-26-1000", "doc_number": "DA-26-1000", "text_path": str(pn_txt)},
            {"role": "petition", "label": "Petition (XGN)", "doc_number": "sid:26110070329", "text_path": str(pet_txt)},
        ],
    }))

    monkeypatch.setattr(extract_issues.config, "ENRICH_ROOT", tmp_path / "enrichment")
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return {"content": "not valid json at all", "reasoning": ""}
        return {"content": json.dumps({"issues": [{
            "name": "3GPP Release 16 LPTV authorization",
            "category": "standards",
            "noi_para": None,
            "anchor_ref": "Petition p. 1",
            "source_role": "petition",
            "source_doc": "sid:26110070329",
            "description": "Authorize 3GPP Release 16 for LPTV.",
            "quote": "XGN requests voluntary 3GPP Release 16 authorization for LPTV.",
        }]}), "reasoning": ""}

    monkeypatch.setattr(extract_issues, "chat", fake_chat)
    rc = extract_issues.main(["26-263", "--anchor-manifest", str(manifest)])
    assert rc == 0
    assert len(calls) == 2
    saved = json.loads((tmp_path / "enrichment" / "26-263" / "issues.json").read_text())
    assert saved[0]["source"] == "petition_proposal"
    assert saved[0]["source_doc"] == "sid:26110070329"
    spans = [
        json.loads(l)
        for l in (tmp_path / "enrichment" / "26-263" / "issue_spans.jsonl").read_text().splitlines()
    ]
    assert spans[0]["anchor_ref"] == "Petition p. 1"
    assert spans[0]["source_doc"] == "sid:26110070329"
    meta = json.loads((tmp_path / "enrichment" / "26-263" / "issues_meta.json").read_text())
    assert meta["strategy"] == "single_pass"
    assert meta["truncated"] is False
    assert meta["coverage_ratio"] == 1.0


def test_split_text_ranges_covers_100_percent_and_prefers_headings():
    sec1 = "I. INTRODUCTION\n" + ("Alpha sentence. " * 20) + "\n\n"
    sec2 = "II. DISCUSSION\n" + ("Beta sentence. " * 20) + "\n\n"
    sec3 = "APPENDIX A\n" + ("Gamma rule text. " * 20)
    text = sec1 + sec2 + sec3
    ranges = extract_issues.split_text_ranges(text, chunk_chars=len(sec1) + 80, overlap_chars=40)
    assert ranges[0][0] == 0
    assert ranges[-1][1] == len(text)
    for (s1, e1), (s2, e2) in zip(ranges, ranges[1:]):
        assert s1 < s2 <= e1
        assert s2 < e2
    # Heading boundary should start cleanly at II. DISCUSSION
    assert any(text[s:].startswith("II. DISCUSSION") for s, _ in ranges)


def test_map_reduce_covers_oversized_anchor_without_truncation(tmp_path, monkeypatch):
    part1 = "I. INTRODUCTION\n1. We propose creating a new Part 100 licensing assembly line for space stations.\n" + ("x " * 120)
    part2 = "\n\nII. DISCUSSION\n150. We propose a deescalating surety bond formula tied to satellite deployment.\n" + ("y " * 120)
    part3 = "\n\nAPPENDIX A\n§ 100.1 Administrative rule text.\n" + ("z " * 120)
    nprm = tmp_path / "01_nprm.txt"
    nprm.write_text(part1 + part2 + part3)
    manifest = tmp_path / "anchor_manifest.json"
    manifest.write_text(json.dumps({
        "docket": "25-306",
        "mode": "fcc_rulemaking",
        "documents": [
            {"role": "nprm", "label": "FCC-25-69", "doc_number": "FCC-25-69", "text_path": str(nprm)},
        ],
    }))

    monkeypatch.setattr(extract_issues.config, "ENRICH_ROOT", tmp_path / "enrichment")
    prompts_seen = []

    def fake_chat(messages, **kwargs):
        user_msg = messages[-1]["content"]
        prompts_seen.append(user_msg)
        if "consolidating section-level candidate issues" in user_msg:
            return {"content": json.dumps({"issues": [
                {
                    "primary_candidate_id": "C001",
                    "merged_candidate_ids": ["C001"],
                    "name": "New Part 100 Licensing Assembly Line",
                    "category": "licensing",
                    "description": "Create a Part 100 licensing assembly line.",
                },
                {
                    "primary_candidate_id": "C002",
                    "merged_candidate_ids": ["C002"],
                    "name": "Deescalating Surety Bond Formula",
                    "category": "economic",
                    "description": "Tie surety bond reduction to satellite deployment.",
                },
            ]}), "reasoning": ""}
        if "new Part 100 licensing assembly line" in user_msg:
            return {"content": json.dumps({"issues": [
                {
                    "name": "Part 100 Licensing",
                    "category": "licensing",
                    "source_role": "nprm",
                    "source_doc": "FCC-25-69",
                    "noi_para": 1,
                    "anchor_ref": "¶ 1",
                    "description": "Assembly line.",
                    "quote": "We propose creating a new Part 100 licensing assembly line for space stations.",
                },
                {
                    "name": "Hallucinated Issue Should Be Dropped",
                    "category": "other",
                    "source_role": "nprm",
                    "source_doc": "FCC-25-69",
                    "noi_para": 999,
                    "anchor_ref": "¶ 999",
                    "description": "Fake.",
                    "quote": "This sentence does not exist anywhere in the document.",
                },
            ]}), "reasoning": ""}
        if "deescalating surety bond formula" in user_msg:
            return {"content": json.dumps({"issues": [
                {
                    "name": "Surety Bond Formula",
                    "category": "economic",
                    "source_role": "nprm",
                    "source_doc": "FCC-25-69",
                    "noi_para": 150,
                    "anchor_ref": "¶ 150",
                    "description": "Bonds.",
                    "quote": "We propose a deescalating surety bond formula tied to satellite deployment.",
                },
            ]}), "reasoning": ""}
        return {"content": json.dumps({"issues": []}), "reasoning": ""}

    monkeypatch.setattr(extract_issues, "chat", fake_chat)
    rc = extract_issues.main([
        "25-306",
        "--anchor-manifest", str(manifest),
        "--max-source-chars", "400",
        "--chunk-chars", "380",
        "--overlap-chars", "30",
        "--workers", "2",
    ])
    assert rc == 0
    out = tmp_path / "enrichment" / "25-306"
    saved = json.loads((out / "issues.json").read_text())
    assert len(saved) == 2
    assert [i["noi_para"] for i in saved] == [1, 150]
    assert saved[0]["quote"] == "We propose creating a new Part 100 licensing assembly line for space stations."
    assert saved[1]["quote"] == "We propose a deescalating surety bond formula tied to satellite deployment."

    meta = json.loads((out / "issues_meta.json").read_text())
    assert meta["strategy"] == "map_reduce"
    assert meta["truncated"] is False
    assert meta["coverage_ratio"] == 1.0
    assert meta["chunks_total"] >= 3
    assert meta["chunks_succeeded"] == meta["chunks_total"]
    assert meta["map_candidates_total"] == 3
    assert meta["map_candidates_grounded"] == 2
    assert meta["warnings_count"] == 0


def test_no_chunk_refuses_silent_truncation_without_flag(tmp_path, monkeypatch):
    nprm = tmp_path / "01_nprm.txt"
    nprm.write_text("1. We propose space modernization rules. " * 40)
    manifest = tmp_path / "anchor_manifest.json"
    manifest.write_text(json.dumps({
        "docket": "25-306",
        "mode": "fcc_rulemaking",
        "documents": [
            {"role": "nprm", "label": "FCC-25-69", "doc_number": "FCC-25-69", "text_path": str(nprm)},
        ],
    }))
    monkeypatch.setattr(extract_issues.config, "ENRICH_ROOT", tmp_path / "enrichment")

    # Without --allow-truncation, --no-chunk fails loudly before calling the LLM
    def fail_if_called(*args, **kwargs):
        raise AssertionError("LLM should not be called when refusing silent truncation")

    monkeypatch.setattr(extract_issues, "chat", fail_if_called)
    rc_blocked = extract_issues.main([
        "25-306",
        "--anchor-manifest", str(manifest),
        "--max-source-chars", "200",
        "--no-chunk",
    ])
    assert rc_blocked == 1

    # With explicit --allow-truncation, records truncated=True and coverage_ratio < 1.0
    monkeypatch.setattr(
        extract_issues,
        "chat",
        lambda messages, **kwargs: {
            "content": json.dumps({"issues": [{
                "name": "Space Modernization",
                "category": "licensing",
                "source_role": "nprm",
                "source_doc": "FCC-25-69",
                "noi_para": 1,
                "anchor_ref": "¶ 1",
                "description": "Modernize space licensing.",
                "quote": "We propose space modernization rules.",
            }]}),
            "reasoning": "",
        },
    )
    rc_allowed = extract_issues.main([
        "25-306",
        "--anchor-manifest", str(manifest),
        "--max-source-chars", "200",
        "--no-chunk",
        "--allow-truncation",
    ])
    assert rc_allowed == 0
    meta = json.loads((tmp_path / "enrichment" / "25-306" / "issues_meta.json").read_text())
    assert meta["truncated"] is True
    assert meta["coverage_ratio"] < 1.0


def test_map_chunk_failure_fails_loudly_instead_of_partial_spine(tmp_path, monkeypatch):
    nprm = tmp_path / "01_nprm.txt"
    nprm.write_text(("1. First section proposal.\n" + "a " * 200) + ("\n\n2. Second section proposal.\n" + "b " * 200))
    manifest = tmp_path / "anchor_manifest.json"
    manifest.write_text(json.dumps({
        "docket": "25-306",
        "mode": "fcc_rulemaking",
        "documents": [
            {"role": "nprm", "label": "FCC-25-69", "doc_number": "FCC-25-69", "text_path": str(nprm)},
        ],
    }))
    monkeypatch.setattr(extract_issues.config, "ENRICH_ROOT", tmp_path / "enrichment")

    def boom_on_second(messages, **kwargs):
        if "Second section proposal" in messages[-1]["content"]:
            raise RuntimeError("simulated chunk timeout")
        return {"content": json.dumps({"issues": []}), "reasoning": ""}

    monkeypatch.setattr(extract_issues, "chat", boom_on_second)
    rc = extract_issues.main([
        "25-306",
        "--anchor-manifest", str(manifest),
        "--max-source-chars", "300",
        "--chunk-chars", "300",
        "--workers", "1",
    ])
    assert rc == 1
    assert not (tmp_path / "enrichment" / "25-306" / "issues.json").exists()


def test_prompts_enforce_single_polarity_framing():
    for prompt in (extract_issues.COMPOSITE_PROMPT, extract_issues.REDUCE_PROMPT):
        assert "Single-polarity framing" in prompt
        assert "(support = ...; oppose = ...)" in prompt


def test_truncated_reasoning_retries_with_expanded_budget(monkeypatch):
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return {
                "content": "",
                "reasoning": "long reasoning consumed the entire budget",
                "usage": {"completion_tokens_details": {"reasoning_tokens": 16384}},
                "finish_reason": "length",
            }
        return {
            "content": json.dumps({"issues": []}),
            "reasoning": "done",
            "usage": {},
            "finish_reason": "stop",
        }

    monkeypatch.setattr(extract_issues, "chat", fake_chat)
    parsed, response = extract_issues._call_llm_with_fallback("prompt", 16384, "high")
    assert parsed == {"issues": []}
    assert response["finish_reason"] == "stop"
    assert len(calls) == 2
    assert calls[0]["max_tokens"] == 16384
    assert calls[1]["max_tokens"] == 32768
    assert calls[1]["reasoning_effort"] == "high"
    assert calls[1]["thinking"] is True


def test_truncated_reasoning_failure_reports_diagnostics(monkeypatch):
    def fake_chat(messages, **kwargs):
        return {
            "content": "",
            "reasoning": "still thinking",
            "usage": {"completion_tokens_details": {"reasoning_tokens": 32768}},
            "finish_reason": "length",
        }

    monkeypatch.setattr(extract_issues, "chat", fake_chat)
    try:
        extract_issues._call_llm_with_fallback("prompt", 1000, "high")
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        message = str(exc)
    assert "finish_reason='length'" in message
    assert "reasoning_tokens=32768" in message
    assert "max_tokens=4000" in message
    assert message.count("max_tokens=") == 2
    assert "fallback" in message


def test_issue_extraction_default_max_tokens_covers_reasoning():
    args = extract_issues.parse_args(["25-180"])
    assert args.max_tokens == 32768
