import pytest

from lib.llm import parse_json


def test_plain():
    assert parse_json('{"a": 1}') == {"a": 1}


def test_fenced():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}


def test_prose_wrapped():
    assert parse_json('Here you go:\n{"a": [1,2]}\nDone.') == {"a": [1, 2]}


def test_array():
    assert parse_json('[1,2,3]') == [1, 2, 3]


def test_braces_inside_strings_do_not_break_scan():
    assert parse_json('prefix {"quote": "a } brace", "n": 1} suffix') == {
        "quote": "a } brace", "n": 1}


def test_garbage_raises():
    with pytest.raises(ValueError):
        parse_json('no json at all')