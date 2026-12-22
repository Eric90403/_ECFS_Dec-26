"""Keyed-path regression tests (D59): ecfs_url selection + api_key redaction."""
from lib import config
from lib import fetch as fetch_mod
from lib.fetch import FetchError


def test_ecfs_url_keyed(monkeypatch):
    monkeypatch.setenv("ECFS_API_KEY", "TESTKEY123")
    monkeypatch.setenv("ECFS_USE_KEYED", "1")
    assert config.ecfs_url("/filings?limit=1") == (
        "https://publicapi.fcc.gov/ecfs/filings?limit=1&api_key=TESTKEY123")
    assert config.ecfs_url("/proceedings?limit=1") == (
        "https://publicapi.fcc.gov/ecfs/proceedings?limit=1&api_key=TESTKEY123")


def test_ecfs_url_keyless_override(monkeypatch):
    monkeypatch.setenv("ECFS_API_KEY", "TESTKEY123")
    monkeypatch.setenv("ECFS_USE_KEYED", "0")
    assert config.ecfs_url("/filings?limit=1") == (
        "https://ecfsapi.fcc.gov/filings?limit=1")


def test_ecfs_url_keyless_when_no_key(monkeypatch):
    monkeypatch.setenv("ECFS_USE_KEYED", "1")
    monkeypatch.setattr(config, "_key_cache", [""])
    monkeypatch.delenv("ECFS_API_KEY", raising=False)
    assert config.ecfs_url("/filings?limit=1") == (
        "https://ecfsapi.fcc.gov/filings?limit=1")


def test_fetch_error_redacts_api_key():
    err = FetchError("denied: https://x/y?api_key=SECRET&limit=1",
                     url="https://x/y?api_key=SECRET&limit=1")
    assert "SECRET" not in str(err)
    assert "SECRET" not in err.url
    assert "REDACTED" in err.url


def test_fetch_passes_url_and_headers_via_stdin_config(monkeypatch):
    captured = {}

    class _Proc:
        stdout = b'{"ok": true}\n200'

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return _Proc()

    monkeypatch.setattr(fetch_mod.subprocess, "run", fake_run)
    monkeypatch.setattr(fetch_mod, "_pace", lambda: None)
    url = "https://publicapi.fcc.gov/ecfs/filings?limit=1&api_key=SECRET"
    out = fetch_mod.fetch(url)

    assert out == '{"ok": true}'
    assert not any("SECRET" in arg or "api_key" in arg for arg in captured["cmd"])
    assert "-K" in captured["cmd"] and captured["cmd"][captured["cmd"].index("-K") + 1] == "-"
    stdin_config = captured["kwargs"]["input"].decode("utf-8")
    assert url in stdin_config
    assert 'url = "' in stdin_config
    assert 'header = "User-Agent: ' in stdin_config


def test_curl_config_escapes_quotes_and_backslashes():
    cfg = fetch_mod._curl_config('https://x/y?a="b"\\c', {"X-Test": 'a"b\\c'}).decode()
    assert 'url = "https://x/y?a=\\"b\\"\\\\c"' in cfg
    assert 'header = "X-Test: a\\"b\\\\c"' in cfg
