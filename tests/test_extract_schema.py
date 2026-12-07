from lib.extract_schema import (quote_in_source, validate_position,
                                validate_extraction, normalize_extraction_spans, snap_span_to_boundary,
                                STANCES, ARG_TYPES)

SRC = "The swap would cause harmful interference to incumbent tolling operations."


def _p(**over):
    position = {"issue_id": "25-110:I01", "stance": "oppose",
                "recommendation": {"quote": SRC, "page": 7, "chunk_id": 3},
                "arguments": [{"arg_type": "interference",
                               "claim_span": {"quote": SRC, "page": 7,
                                              "chunk_id": 3},
                               "evidence_spans": []}]}
    position.update(over)
    return position


def test_quote_normalization():
    assert quote_in_source("  harmful   interference ", SRC)
    assert not quote_in_source("no such text", SRC)
    assert not quote_in_source("", SRC)


def test_taxonomies_have_expected_labels():
    assert "conditional" in STANCES and "unclear" in STANCES
    assert "interference" in ARG_TYPES and "public_safety" in ARG_TYPES
    assert "assumption_challenged" in ARG_TYPES  # D60 taxonomy amendment
    assert "recommendation" in ARG_TYPES  # D61 proposal-type arguments


def test_valid_position():
    assert validate_position(_p(), {"25-110:I01"}, SRC) == []


def test_bad_stance_and_issue():
    errors = validate_position(
        _p(stance="maybe", issue_id="X"), {"25-110:I01"}, SRC)
    assert any("stance" in error for error in errors)
    assert any("issue_id" in error for error in errors)


def test_quote_must_be_verbatim():
    position = _p(arguments=[{"arg_type": "interference",
                              "claim_span": {"quote": "paraphrased claim",
                                             "page": 1, "chunk_id": 3},
                              "evidence_spans": []}])
    errors = validate_position(position, {"25-110:I01"}, SRC)
    assert any("not in source" in error for error in errors)


def test_claim_span_required():
    # D63 strict-with-flagging: an argument without a claim_span is an error
    bad = _p(arguments=[{"arg_type": "interference",
                         "evidence_spans": [{"quote": SRC, "page": 7,
                                             "chunk_id": 3}]}])
    errors = validate_position(bad, {"25-110:I01"}, SRC)
    assert any("missing claim_span" in error for error in errors)


def test_evidence_spans_validated():
    chunks = [{"id": 3, "page": 7, "text": SRC}]
    bad = _p(arguments=[{"arg_type": "interference",
                         "claim_span": {"quote": SRC, "page": 7, "chunk_id": 3},
                         "evidence_spans": [{"quote": "invented", "page": 7,
                                             "chunk_id": 3}]}])
    errors = validate_position(bad, {"25-110:I01"}, SRC, chunks)
    assert any("evidence_spans[0]" in error for error in errors)


def test_span_must_be_sentence_or_line_bounded():
    # mid-sentence fragment inside an otherwise valid chunk fails (D62)
    chunks = [{"id": 3, "page": 7, "text": SRC}]
    bad = _p(arguments=[{"arg_type": "interference",
                         "claim_span": {"quote": "harmful interference to incumbent tolling",
                                        "page": 7, "chunk_id": 3},
                         "evidence_spans": []}])
    errors = validate_position(bad, {"25-110:I01"}, SRC, chunks)
    assert any("sentence/line boundary" in error for error in errors)
    # bullet/line boundary counts as a sentence boundary (slide decks)
    bullet_chunks = [{"id": 9, "page": 2,
                      "text": "GPS is vulnerable\nL5 is resilient\nThank you"}]
    bullet = {"issue_id": "25-110:I01", "stance": "oppose",
              "recommendation": None,
              "arguments": [{"arg_type": "resilience",
                             "claim_span": {"quote": "GPS is vulnerable",
                                            "page": 2, "chunk_id": 9},
                             "evidence_spans": []}]}
    assert validate_position(bullet, {"25-110:I01"},
                             "GPS is vulnerable\nL5 is resilient",
                             bullet_chunks) == []


def test_chunk_citation_must_match_quote_and_page():
    chunks = [{"id": 3, "page": 7, "text": SRC}]
    assert validate_position(_p(), {"25-110:I01"}, SRC, chunks) == []
    bad = _p(arguments=[{"arg_type": "interference",
                          "claim_span": {"quote": SRC, "page": 8,
                                         "chunk_id": 3},
                          "evidence_spans": []}])
    errors = validate_position(bad, {"25-110:I01"}, SRC, chunks)
    assert any("page does not match" in error for error in errors)


def test_normalize_extraction_spans_hydrates_strings():
    chunks = [{"id": 3, "page": 7, "text": SRC}]
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": SRC,
                          "arguments": [{"arg_type": "interference",
                                         "claim_span": SRC,
                                         "evidence_spans": [SRC]}]}]}
    normalized = normalize_extraction_spans(obj, chunks)
    position = normalized["positions"][0]
    assert position["recommendation"] == {"quote": SRC, "page": 7, "chunk_id": 3}
    argument = position["arguments"][0]
    assert argument["claim_span"]["chunk_id"] == 3
    assert argument["evidence_spans"][0]["page"] == 7
    assert validate_extraction(
        {"submission_id": "S1", "positions": normalized["positions"]},
        {"25-110:I01"}, SRC, chunks) == []


def test_snap_span_to_boundary_expands_and_preserves():
    text = "Intro sentence. The swap causes harmful interference today. Next one."
    assert snap_span_to_boundary("harmful interference", text) == \
        "The swap causes harmful interference today."
    assert snap_span_to_boundary("The swap causes harmful interference today.",
                                 text) == "The swap causes harmful interference today."
    assert snap_span_to_boundary("not present", text) == "not present"


def test_extraction_shape():
    obj = {"submission_id": "S1", "positions": [_p()]}
    assert validate_extraction(obj, {"25-110:I01"}, SRC) == []
    assert validate_extraction({"positions": {}}, {"25-110:I01"}, SRC)