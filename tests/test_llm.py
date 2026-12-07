import pytest

from lib.llm import bedrock_payload, parse_json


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

def test_bedrock_payload_system_and_messages():
    body = bedrock_payload([
        {"role": "system", "content": "You extract."},
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": [{"text": "Hi"}]},
    ], 1024, 0.0)
    assert body["system"] == [{"text": "You extract."}]
    assert body["messages"] == [
        {"role": "user", "content": [{"text": "Hello"}]},
        {"role": "assistant", "content": [{"text": "Hi"}]}]
    assert body["inferenceConfig"] == {"maxTokens": 1024}
