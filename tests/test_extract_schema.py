from lib.extract_schema import (quote_in_source, validate_position,
                                validate_extraction, STANCES, ARG_TYPES)

SRC = "The swap would cause harmful interference to incumbent tolling operations."


def _p(**over):
    position = {"issue_id": "25-110:I01", "stance": "oppose",
                "recommendation": "Reject the swap.",
                "arguments": [{"arg_type": "interference",
                               "claim": "It interferes.",
                               "quote": "harmful interference", "page": 7,
                               "chunk_id": 3}],
                "quotes": [{"quote": "harmful interference", "page": 7,
                            "chunk_id": 3}],
                "confidence": 0.9}
    position.update(over)
    return position


def test_quote_normalization():
    assert quote_in_source("  harmful   interference ", SRC)
    assert not quote_in_source("no such text", SRC)
    assert not quote_in_source("", SRC)


def test_taxonomies_have_expected_labels():
    assert "conditional" in STANCES and "unclear" in STANCES
    assert "interference" in ARG_TYPES and "public_safety" in ARG_TYPES


def test_valid_position():
    assert validate_position(_p(), {"25-110:I01"}, SRC) == []


def test_bad_stance_and_issue():
    errors = validate_position(
        _p(stance="maybe", issue_id="X"), {"25-110:I01"}, SRC)
    assert any("stance" in error for error in errors)
    assert any("issue_id" in error for error in errors)


def test_quote_must_be_verbatim():
    position = _p(arguments=[{"arg_type": "interference", "claim": "c",
                              "quote": "paraphrased claim", "page": 1,
                              "chunk_id": 3}])
    errors = validate_position(position, {"25-110:I01"}, SRC)
    assert any("not in source" in error for error in errors)


def test_chunk_citation_must_match_quote_and_page():
    chunks = [{"id": 3, "page": 7, "text": SRC}]
    assert validate_position(_p(), {"25-110:I01"}, SRC, chunks) == []
    bad = _p(arguments=[{"arg_type": "interference", "claim": "c",
                         "quote": "harmful interference", "page": 8,
                         "chunk_id": 3}])
    errors = validate_position(bad, {"25-110:I01"}, SRC, chunks)
    assert any("page does not match" in error for error in errors)


def test_extraction_shape():
    obj = {"submission_id": "S1", "positions": [_p()]}
    assert validate_extraction(obj, {"25-110:I01"}, SRC) == []
    assert validate_extraction({"positions": {}}, {"25-110:I01"}, SRC)