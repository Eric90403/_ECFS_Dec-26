import concurrent.futures
import io
import json
import threading
import pytest

from lib import llm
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


def test_startup_ramp_staggers_first_8_concurrent_calls_without_network(monkeypatch):
    llm.reset_startup_ramp()
    monkeypatch.delenv("ECFS_LLM_RAMP_CALLS", raising=False)
    monkeypatch.delenv("ECFS_LLM_RAMP_INTERVAL", raising=False)
    monkeypatch.setattr(llm.config, "LLM_PROVIDER", "openai")

    now = [100.0]
    sleeps = []
    sleeps_lock = threading.Lock()
    urlopen_calls = []

    def fake_monotonic():
        return now[0]

    def fake_sleep(secs):
        with sleeps_lock:
            sleeps.append(round(secs, 6))

    def fake_urlopen(req, timeout=None):
        with sleeps_lock:
            urlopen_calls.append(req.full_url)
        payload = {"choices": [{"message": {"content": "ok", "reasoning": ""}}], "usage": {}}
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(llm.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(llm.time, "sleep", fake_sleep)
    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futs = [
            pool.submit(llm.chat, [{"role": "user", "content": f"msg-{i}"}])
            for i in range(12)
        ]
        results = [f.result() for f in futs]

    assert len(results) == 12
    assert len(urlopen_calls) == 12
    # Call #1 sleeps 0 (not recorded); calls #2..#8 sleep 1..7s; calls #9..#12 wait until 8s
    assert sorted(sleeps) == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 8.0, 8.0, 8.0]

    # Once past the ramp window, subsequent calls incur zero delay
    sleeps.clear()
    now[0] = 120.0
    llm.chat([{"role": "user", "content": "after-ramp"}])
    assert sleeps == []
    llm.reset_startup_ramp()


def test_startup_ramp_skips_sleep_for_naturally_spaced_calls(monkeypatch):
    llm.reset_startup_ramp()
    monkeypatch.delenv("ECFS_LLM_RAMP_CALLS", raising=False)
    monkeypatch.delenv("ECFS_LLM_RAMP_INTERVAL", raising=False)

    now = [0.0]
    sleeps = []
    monkeypatch.setattr(llm.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps.append(s))

    for step in range(10):
        now[0] = step * 5.0
        assert llm._wait_startup_ramp() == 0.0
    assert sleeps == []
    llm.reset_startup_ramp()


def test_startup_ramp_disabled_via_env(monkeypatch):
    llm.reset_startup_ramp()
    monkeypatch.setenv("ECFS_LLM_RAMP_CALLS", "0")
    sleeps = []
    monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps.append(s))
    for _ in range(5):
        assert llm._wait_startup_ramp() == 0.0
    assert sleeps == []
    llm.reset_startup_ramp()
