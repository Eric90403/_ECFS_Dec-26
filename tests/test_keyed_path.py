"""Keyed-path regression tests (D59): ecfs_url selection + api_key redaction."""
from lib import config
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
