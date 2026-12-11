from lib.extract_schema import (quote_in_source, validate_position,
                                validate_extraction, normalize_extraction_spans, snap_span_to_boundary,
                                normalize_position_spans, snap_span_to_document,
                                STANCES, ARG_TYPES)

SRC = "The swap would cause harmful interference to incumbent tolling operations."
SRC2 = SRC + " A second complete sentence."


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


def test_evidence_duplicates_claim_span():
    chunks = [{"id": 3, "page": 7, "text": SRC}]
    bad = _p(arguments=[{"arg_type": "interference",
                         "claim_span": {"quote": SRC, "page": 7,
                                        "chunk_id": 3},
                         "evidence_spans": [{"quote": SRC, "page": 7,
                                             "chunk_id": 3}]}])
    errors = validate_position(bad, {"25-110:I01"}, SRC, chunks)
    assert any("duplicates claim_span" in error for error in errors)


def test_evidence_duplicates_recommendation():
    chunks = [{"id": 3, "page": 7, "text": SRC2}]
    position = _p(
        recommendation={"quote": "A second complete sentence.",
                        "page": 7, "chunk_id": 3},
        arguments=[{"arg_type": "interference",
                    "claim_span": {"quote": SRC, "page": 7, "chunk_id": 3},
                    "evidence_spans": [{"quote": "A second complete sentence.",
                                        "page": 7, "chunk_id": 3}]}])
    errors = validate_position(position, {"25-110:I01"}, SRC2, chunks)
    assert any("duplicates recommendation" in error for error in errors)


def test_duplicate_evidence_span_within_argument():
    chunks = [{"id": 3, "page": 7, "text": SRC2}]
    position = _p(
        recommendation=None,
        arguments=[{"arg_type": "interference",
                    "claim_span": {"quote": "A second complete sentence.",
                                   "page": 7, "chunk_id": 3},
                    "evidence_spans": [
                        {"quote": SRC, "page": 7, "chunk_id": 3},
                        {"quote": SRC, "page": 7, "chunk_id": 3}]}])
    errors = validate_position(position, {"25-110:I01"}, SRC2, chunks)
    assert any("duplicate evidence span" in error for error in errors)


def test_distinct_evidence_is_not_flagged():
    chunks = [{"id": 3, "page": 7, "text": SRC2}]
    position = _p(
        recommendation=None,
        arguments=[{"arg_type": "interference",
                    "claim_span": {"quote": SRC, "page": 7, "chunk_id": 3},
                    "evidence_spans": [{"quote": "A second complete sentence.",
                                        "page": 7, "chunk_id": 3}]}])
    assert validate_position(position, {"25-110:I01"}, SRC2, chunks) == []


def test_empty_quotes_not_flagged_as_duplicates():
    chunks = [{"id": 3, "page": 7, "text": SRC}]
    position = _p(
        recommendation=None,
        arguments=[{"arg_type": "interference",
                    "claim_span": {"quote": SRC, "page": 7, "chunk_id": 3},
                    "evidence_spans": [{"quote": "", "page": 7, "chunk_id": 3},
                                       {"quote": "", "page": 7, "chunk_id": 3}]}])
    errors = validate_position(position, {"25-110:I01"}, SRC, chunks)
    assert not any("duplicate" in error for error in errors)


def test_whitespace_variant_duplicate_is_flagged():
    chunks = [{"id": 3, "page": 7, "text": SRC}]
    variant = SRC.replace("The swap would", "The  swap   would")
    position = _p(
        recommendation=None,
        arguments=[{"arg_type": "interference",
                    "claim_span": {"quote": SRC, "page": 7, "chunk_id": 3},
                    "evidence_spans": [{"quote": variant, "page": 7,
                                        "chunk_id": 3}]}])
    errors = validate_position(position, {"25-110:I01"}, SRC, chunks)
    assert any("duplicates claim_span" in error for error in errors)


def test_normalize_extraction_spans_hydrates_strings():
    chunks = [{"id": 3, "page": 7, "text": SRC2}]
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": SRC,
                          "arguments": [{"arg_type": "interference",
                                         "claim_span": SRC,
                                         "evidence_spans": [
                                             "A second complete sentence."]}]}]}
    normalized = normalize_extraction_spans(obj, chunks)
    position = normalized["positions"][0]
    assert position["recommendation"] == {"quote": SRC, "page": 7, "chunk_id": 3}
    argument = position["arguments"][0]
    assert argument["claim_span"]["chunk_id"] == 3
    assert argument["evidence_spans"][0]["page"] == 7
    assert validate_extraction(
        {"submission_id": "S1", "positions": normalized["positions"]},
        {"25-110:I01"}, SRC2, chunks) == []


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


def _chunks(*texts):
    return [{"id": index + 1, "page": index + 1, "text": text}
            for index, text in enumerate(texts)]


def test_snap_expands_across_chunk_boundary():
    chunks = _chunks("Intro sentence. The swap would be",
                     "worse for the public.")
    span = {"quote": "worse for the public.", "page": 2, "chunk_id": 2}
    out = snap_span_to_document(span, chunks)
    assert out["quote"] == "The swap would be worse for the public."
    assert out["chunk_ids"] == [1, 2]
    assert out["chunk_id"] == 1
    assert out["page"] == 1
    assert out["page_end"] == 2


def test_snap_skips_interleaved_citation_chunk():
    chunks = _chunks(
        "Intro. It would be hard to imagine a backup that would be worse",
        "See available at https://www.fcc.gov/ecfs/document/123 "
        "(filed Apr. 1, 2025).",
        "for the public and more costly than NextNav.")
    span = {"quote": "for the public and more costly than NextNav.",
            "page": 3, "chunk_id": 3}
    out = snap_span_to_document(span, chunks)
    assert out["quote"].startswith("It would be hard")
    assert out["chunk_ids"] == [1, 3]
    assert out["page"] == 1 and out["page_end"] == 3


def test_validate_cross_chunk_span():
    chunks = _chunks("Intro. The swap would be", "worse for the public.")
    position = {"issue_id": "25-110:I01", "stance": "oppose",
                "recommendation": None,
                "arguments": [{"arg_type": "other",
                               "claim_span": {
                                   "quote": "The swap would be worse for the public.",
                                   "page": 1, "chunk_id": 1,
                                   "chunk_ids": [1, 2], "page_end": 2},
                               "evidence_spans": []}]}
    source = "Intro. The swap would be worse for the public."
    assert validate_position(position, {"25-110:I01"}, source, chunks) == []


def test_normalize_position_snaps_across_chunks():
    chunks = _chunks("Intro sentence. The swap would be",
                     "worse for the public.")
    position = {"issue_id": "25-110:I01", "stance": "oppose",
                "recommendation": None,
                "arguments": [{"arg_type": "other",
                               "claim_span": {"quote": "worse for the public.",
                                              "page": 2, "chunk_id": 2},
                               "evidence_spans": []}]}
    normalize_position_spans(position, chunks)
    claim = position["arguments"][0]["claim_span"]
    assert claim["quote"] == "The swap would be worse for the public."
    assert claim["chunk_ids"] == [1, 2]


def test_snap_joins_proper_noun_continuation():
    chunks = _chunks(
        "According to the",
        "Department of Transportation, the solution needs 100 towers.")
    span = {"quote": "Department of Transportation, the solution needs 100 towers.",
            "page": 2, "chunk_id": 2}
    out = snap_span_to_document(span, chunks)
    assert out["quote"] == (
        "According to the Department of Transportation, the solution "
        "needs 100 towers.")
    assert out["chunk_ids"] == [1, 2]


def test_snap_does_not_cross_signature_or_heading():
    chunks = _chunks(
        "Intro sentence. The swap causes interference.",
        "Sincerely, J. Doe Counsel to Filer",
        "The Plum Report evaluates the assumptions in the study.")
    span = {"quote": "The Plum Report evaluates the assumptions in the study.",
            "page": 3, "chunk_id": 3}
    assert snap_span_to_document(span, chunks) == span


def test_snap_skips_line_structured_chunk():
    chunks = _chunks(
        "Intro. \u2022 GPS is vulnerable \u2022 L5 is resilient")
    span = {"quote": "GPS is vulnerable", "page": 1, "chunk_id": 1}
    assert snap_span_to_document(span, chunks) == span