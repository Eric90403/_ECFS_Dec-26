"""Comprehensive unit tests for Brave Search adapter, Wikipedia fetch, and Firecrawl guardrails (D78)."""
from __future__ import annotations

import argparse
import gzip
import importlib.util
import io
import json
import os
import urllib.error
from pathlib import Path

import pytest

from lib import brave_search
from tools import synthesize_lawfirms, verify_filers, verify_lawfirms


class _FakeResponse:
    def __init__(self, payload: dict, *, use_gzip: bool = False):
        raw = json.dumps(payload).encode("utf-8")
        self._body = gzip.compress(raw) if use_gzip else raw
        self.headers = {"Content-Encoding": "gzip"} if use_gzip else {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _http_err(code: int, body: str = "err") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://api.search.brave.com/res/v1/web/search",
        code,
        "Error",
        {},
        io.BytesIO(body.encode("utf-8")),
    )


def _load_script_module(path: Path, name: str):
    if not path.exists():
        pytest.skip(f"script not installed: {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- brave_search

def test_brave_web_search_parses_and_cleans_gzip(monkeypatch):
    payload = {
        "web": {
            "results": [
                {
                    "url": "https://www.wiley.law/pressrelease-256",
                    "title": "Wiley Rein &amp; Fielding &rarr; <strong>Wiley</strong>",
                    "description": "Effective today, <strong>Wiley Rein &amp; Fielding LLP</strong> is Wiley Rein LLP.",
                },
                {"title": "no url should be skipped"},
            ]
        }
    }
    monkeypatch.setattr(
        brave_search.urllib.request,
        "urlopen",
        lambda req, timeout=30: _FakeResponse(payload, use_gzip=True),
    )
    res = brave_search.web_search('"Wiley Rein & Fielding LLP" law firm', count=5, api_key="test-key")
    assert len(res) == 1
    assert res[0]["url"] == "https://www.wiley.law/pressrelease-256"
    assert "<strong>" not in res[0]["title"]
    assert "Wiley Rein & Fielding LLP is Wiley Rein LLP." in res[0]["description"]


def test_brave_retries_on_429_and_503_then_succeeds(monkeypatch):
    monkeypatch.setattr(brave_search.time, "sleep", lambda _: None)
    attempts = {"n": 0}

    def _flaky(req, timeout=30):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise _http_err(429, "rate limit")
        if attempts["n"] == 2:
            raise _http_err(503, "unavailable")
        return _FakeResponse({"web": {"results": [{"url": "https://example.org", "title": "OK", "description": "ok"}]}})

    monkeypatch.setattr(brave_search.urllib.request, "urlopen", _flaky)
    res = brave_search.web_search("test", api_key="k")
    assert attempts["n"] == 3
    assert res[0]["url"] == "https://example.org"


def test_brave_does_not_retry_on_401(monkeypatch):
    monkeypatch.setattr(brave_search.time, "sleep", lambda _: None)
    attempts = {"n": 0}

    def _unauth(req, timeout=30):
        attempts["n"] += 1
        raise _http_err(401, "invalid token")

    monkeypatch.setattr(brave_search.urllib.request, "urlopen", _unauth)
    with pytest.raises(RuntimeError, match="HTTP 401"):
        brave_search.web_search("test", api_key="bad-key")
    assert attempts["n"] == 1


def test_brave_get_api_key_env_and_pass_fallback(monkeypatch):
    monkeypatch.setattr(brave_search, "_CACHED_KEY", None)
    monkeypatch.setenv("BRAVE_API_KEY", "env-secret-value")
    assert brave_search.get_api_key() == "env-secret-value"

    monkeypatch.setattr(brave_search, "_CACHED_KEY", None)
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)

    class _FakeProc:
        stdout = "pass-secret-line1\nignored-metadata\n"

    monkeypatch.setattr(brave_search.subprocess, "run", lambda *a, **kw: _FakeProc())
    assert brave_search.get_api_key() == "pass-secret-line1"

    monkeypatch.setattr(brave_search, "_CACHED_KEY", None)
    monkeypatch.setattr(
        brave_search.subprocess,
        "run",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("gpg locked")),
    )
    with pytest.raises(RuntimeError, match="Brave API key unavailable"):
        brave_search.get_api_key()


def test_brave_news_search_parses(monkeypatch):
    payload = {
        "results": [
            {
                "url": "https://example.com/fcc-sub1ghz",
                "title": "FCC <b>Spectrum</b> Order",
                "description": "Sub-1 GHz &amp; LEO MSS update",
                "age": "2 days ago",
                "page_age": "2026-12-11T10:00:00",
            }
        ]
    }
    monkeypatch.setattr(
        brave_search.urllib.request,
        "urlopen",
        lambda req, timeout=30: _FakeResponse(payload),
    )
    res = brave_search.news_search("FCC spectrum", count=3, freshness="pm", api_key="test-key")
    assert len(res) == 1
    assert res[0]["title"] == "FCC Spectrum Order"
    assert res[0]["description"] == "Sub-1 GHz & LEO MSS update"
    assert res[0]["age"] == "2 days ago"


def test_wikipedia_title_extract_missing_and_lineage_compat(tmp_path, monkeypatch):
    assert brave_search.wikipedia_title_from_url("https://en.wikipedia.org/wiki/Dow_Lohnes") == "Dow_Lohnes"
    assert brave_search.wikipedia_title_from_url("https://en.m.wikipedia.org/wiki/T-Mobile_US#History") == "T-Mobile_US"
    assert brave_search.wikipedia_title_from_url("https://en.wikipedia.org/wiki/Covington_%26_Burling") == "Covington_&_Burling"
    assert brave_search.wikipedia_title_from_url("https://en.wikipedia.org/wiki/Category:Law_firms") is None
    assert brave_search.wikipedia_title_from_url("https://en.wikipedia.org/wiki/Special:Search") is None
    assert brave_search.wikipedia_title_from_url("https://www.wiley.law/") is None

    payload = {
        "query": {
            "pages": {
                "12345": {
                    "title": "Dow Lohnes",
                    "extract": "In January 2014, Dow Lohnes merged with Cooley LLP.",
                }
            }
        }
    }
    monkeypatch.setattr(
        brave_search.urllib.request,
        "urlopen",
        lambda req, timeout=20: _FakeResponse(payload),
    )
    txt = brave_search.fetch_wikipedia_text("https://en.wikipedia.org/wiki/Dow_Lohnes")
    assert txt is not None
    assert "# Dow Lohnes" in txt

    # Verify synthesize_lawfirms lineage extractor matches MediaWiki plain-text output
    md = tmp_path / "wiki-en.wikipedia.org_wiki_Dow_Lohnes.md"
    md.write_text(txt)
    snippet = synthesize_lawfirms._extract_lineage(md)
    assert "merged with Cooley LLP" in snippet

    # Missing page (-1) and network errors return None cleanly
    monkeypatch.setattr(
        brave_search.urllib.request,
        "urlopen",
        lambda req, timeout=20: _FakeResponse({"query": {"pages": {"-1": {"missing": ""}}}}),
    )
    assert brave_search.fetch_wikipedia_text("https://en.wikipedia.org/wiki/No_Such_Firm_XYZ") is None

    monkeypatch.setattr(
        brave_search.urllib.request,
        "urlopen",
        lambda req, timeout=20: (_ for _ in ()).throw(OSError("timeout")),
    )
    assert brave_search.fetch_wikipedia_text("https://en.wikipedia.org/wiki/Dow_Lohnes") is None


# ---------------------------------------------------------------- verify_filers

def test_verify_filers_junk_org_and_person_filters():
    assert verify_filers.is_junk_filer("undefined undefined")
    assert verify_filers.is_junk_filer("NUMEROUS")
    assert verify_filers.is_junk_filer("18049")
    assert verify_filers.is_junk_filer("a")
    assert not verify_filers.is_junk_filer("AT&T")
    assert not verify_filers.is_junk_filer("Sennheiser")

    # Known orgs that previously slipped past ORG_RE or into person_like
    for org_name in (
        "AT&T", "T-Mobile USA, Inc.", "Pappas Telecasting Companies",
        "Mobile Future", "Common Frequency", "PACIFIC TELESIS", "DataCom, L.L.C.",
    ):
        assert verify_filers.ORG_RE.search(org_name), f"ORG_RE should match {org_name}"
        assert not verify_filers.is_person_like(org_name)

    assert verify_filers.is_person_like("Lee Kennedy")
    assert verify_filers.is_person_like("William E. Mattis Jr.")
    assert not verify_filers.is_person_like("Lee Kennedy", represented=True)


def test_verify_filers_harvest_tiers_and_represented_promotion(tmp_path, monkeypatch):
    monkeypatch.setattr(verify_filers, "OUT", tmp_path)
    monkeypatch.setattr(
        verify_filers,
        "run",
        lambda cypher: [
            {"norm_key": "UNDEFINED UNDEFINED", "name": "undefined undefined", "filings": 539, "rep_filings": 0},
            {"norm_key": "SENNHEISER", "name": "Sennheiser", "filings": 62, "rep_filings": 12},
            {"norm_key": "ACME WIRELESS", "name": "Acme Wireless Inc.", "filings": 10, "rep_filings": 0},
            {"norm_key": "LEE KENNEDY", "name": "Lee Kennedy", "filings": 3, "rep_filings": 0},
            {"norm_key": "JANE DOE", "name": "Jane Doe", "filings": 1, "rep_filings": 0},
        ],
    )
    verify_filers.cmd_harvest(argparse.Namespace())
    filers = {r["norm_key"]: r for r in json.loads((tmp_path / "filers.json").read_text())["filers"]}
    assert "UNDEFINED UNDEFINED" not in filers
    assert filers["SENNHEISER"]["tier"] == 1
    assert filers["SENNHEISER"]["represented"] is True
    assert filers["SENNHEISER"]["person_like"] is False
    assert filers["ACME WIRELESS"]["tier"] == 1
    assert filers["LEE KENNEDY"]["tier"] == 2
    assert filers["LEE KENNEDY"]["person_like"] is True
    assert filers["JANE DOE"]["tier"] == 3


def test_url_scrape_guards_block_pdfs_demoted_and_generic():
    bad_urls = [
        "https://ww2.arb.ca.gov/sites/default/files/capandtrade10_fsor.pdf",
        "https://docs.fcc.gov/public/attachments/DA-24-100A1.pdf?download=1",
        "https://docs.fcc.gov/public/attachments/DA-24-100A1.PDF",
        "https://www.linkedin.com/in/lee-kennedy-12345",
        "https://www.whitepages.com/name/Lee-Kennedy",
        "https://www.legacy.com/us/obituaries/name/lee-kennedy",
        "https://www.fcc.gov/ecfs/search/docket-detail/25-110",
        "https://archive.org/stream/catholic-directory-1917/Catholic.txt",
        "https://en.wikipedia.org/wiki/List_of_television_stations",
    ]
    for u in bad_urls:
        assert not verify_filers.is_scrapeable_url(u), f"filers should reject {u}"

    good_urls = [
        "https://en.wikipedia.org/wiki/Philips",
        "https://www.tzsawyer.com/",
        "https://www.fcc.gov/engineering-technology",
    ]
    for u in good_urls:
        assert verify_filers.is_scrapeable_url(u), f"filers should allow {u}"

    assert verify_filers._url_rank("https://en.wikipedia.org/wiki/Philips") == 0
    assert verify_filers._url_rank("https://www.tzsawyer.com/") == 1
    assert verify_filers._url_rank("https://www.fcc.gov/engineering-technology") == 2
    assert verify_filers._url_rank("https://www.linkedin.com/company/foo") == 8
    assert verify_filers._url_rank("https://example.org/doc.pdf") == 9

    picked = verify_filers.pick_scrape_url([
        {"url": "https://www.linkedin.com/company/foo"},
        {"url": "https://example.org/report.pdf"},
        {"url": "https://example.org/about"},
    ])
    assert picked == "https://example.org/about"

    assert not verify_lawfirms.is_scrapeable_url("https://example.com/bio.pdf")
    assert not verify_lawfirms.is_scrapeable_url("https://www.yelp.com/biz/smith-law")
    assert verify_lawfirms.is_scrapeable_url("https://en.wikipedia.org/wiki/Dow_Lohnes")
    assert verify_lawfirms.is_scrapeable_url("https://www.wiley.law/about")


def test_verify_filers_search_resume_persons_and_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(verify_filers, "OUT", tmp_path)
    (tmp_path / "filers.json").write_text(json.dumps({
        "filers": [
            {"norm_key": "ALREADY DONE", "name": "Already Done Inc.", "filings": 10, "tier": 1},
            {"norm_key": "ACME WIRELESS", "name": "Acme Wireless Inc.", "filings": 4, "tier": 1},
            {"norm_key": "FAIL CORP", "name": "Fail Corp.", "filings": 3, "tier": 1},
            {"norm_key": "LEE KENNEDY", "name": "Lee Kennedy", "filings": 3, "tier": 2},
            {"norm_key": "UNDEFINED UNDEFINED", "name": "undefined undefined", "filings": 539, "tier": 2},
        ]
    }))
    (tmp_path / "search.jsonl").write_text(json.dumps({"norm_key": "ALREADY DONE", "results": []}) + "\n")

    called = []
    monkeypatch.setattr(brave_search, "get_api_key", lambda: "fake-key")

    def _fake_search(q, count=5):
        called.append(q)
        if "Fail Corp." in q:
            raise RuntimeError("transient error")
        return [{"url": "https://en.wikipedia.org/wiki/Acme", "title": "Acme", "description": ""}]

    monkeypatch.setattr(brave_search, "web_search", _fake_search)

    # Default run skips persons + already-done + junk
    args = argparse.Namespace(tier="all", provider="brave", include_persons=False, limit=0, workers=2)
    verify_filers.cmd_search(args)
    assert set(called) == {'"Acme Wireless Inc."', '"Fail Corp."'}
    done = verify_filers._load_search()
    assert "ACME WIRELESS" in done and done["ACME WIRELESS"]["provider"] == "brave"
    assert "FAIL CORP" not in done
    assert "LEE KENNEDY" not in done

    # Explicit --include-persons searches Lee Kennedy
    called.clear()
    args2 = argparse.Namespace(tier="2", provider="brave", include_persons=True, limit=0, workers=1)
    verify_filers.cmd_search(args2)
    assert called == ['"Lee Kennedy" FCC']


def test_verify_filers_scrape_wiki_guard_confirm_and_402_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(verify_filers, "OUT", tmp_path)
    recs = [
        {"norm_key": "ACME", "name": "Acme Corp", "tier": 1,
         "results": [{"url": "https://en.wikipedia.org/wiki/Acme_Corporation"}]},
        {"norm_key": "BETA", "name": "Beta Wireless LLC", "tier": 1,
         "results": [{"url": "https://betawireless.example.com/about"}]},
        {"norm_key": "DELTA", "name": "Delta Telecom Inc.", "tier": 1,
         "results": [{"url": "https://deltatelecom.example.com/about"}]},
        {"norm_key": "GAMMA", "name": "Gamma PDF Only", "tier": 1,
         "results": [{"url": "https://example.com/big.pdf"}]},
    ]
    (tmp_path / "search.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")

    monkeypatch.setattr(
        brave_search,
        "fetch_wikipedia_text",
        lambda u: "# Acme Corporation\n\nMerged with Example Inc.\n",
    )
    fc_cmds = []

    class _FakeProc:
        def __init__(self, rc=0, stdout="", stderr=""):
            self.returncode = rc
            self.stdout = stdout
            self.stderr = stderr

    # 1. Without --confirm-firecrawl: Wikipedia saved, Firecrawl never called
    monkeypatch.setattr(verify_filers.subprocess, "run", lambda cmd, **kw: (fc_cmds.append(cmd) or _FakeProc()))
    verify_filers.cmd_scrape(argparse.Namespace(
        tier="1", limit=0, batch_size=1, reindex_only=False, confirm_firecrawl=False,
    ))
    assert fc_cmds == []
    pages = json.loads((tmp_path / "pages.json").read_text())
    assert set(pages.keys()) == {"ACME"}

    # 2. With --confirm-firecrawl + batch_size=1: batch 1 runs with --proxy basic, batch 2 hits 402 and stops
    def _fake_fc(cmd, **kw):
        fc_cmds.append(cmd)
        if len(fc_cmds) == 1:
            # simulate fc.py writing 000-<slug>.md
            u = "https://betawireless.example.com/about"
            (tmp_path / "pages" / f"000-{verify_filers._page_slug(u)}.md").write_text("# Beta\n")
            return _FakeProc(0, "1 pages")
        return _FakeProc(1, "", "HTTP 402 on /batch/scrape: insufficient_credits")

    monkeypatch.setattr(verify_filers.subprocess, "run", _fake_fc)
    verify_filers.cmd_scrape(argparse.Namespace(
        tier="1", limit=0, batch_size=1, reindex_only=False, confirm_firecrawl=True,
    ))
    assert len(fc_cmds) == 2
    assert "--proxy" in fc_cmds[0] and fc_cmds[0][fc_cmds[0].index("--proxy") + 1] == "basic"
    assert all(".pdf" not in arg for cmd in fc_cmds for arg in cmd)
    pages2 = json.loads((tmp_path / "pages.json").read_text())
    assert set(pages2.keys()) == {"ACME", "BETA"}


# ---------------------------------------------------------------- verify_lawfirms

def test_verify_lawfirms_search_and_scrape_wiki_only_and_fc_basic(tmp_path, monkeypatch):
    monkeypatch.setattr(verify_lawfirms, "OUT", tmp_path)
    (tmp_path / "lawfirms.json").write_text(json.dumps({
        "firms": [
            {"name": "Dow Lohnes PLLC", "filings": 433, "dockets": ["12-268"], "represents": []},
            {"name": "Wilkinson Barker Knauer, LLP", "filings": 214, "dockets": ["12-268"], "represents": []},
        ],
        "junk": [],
    }))
    monkeypatch.setattr(brave_search, "get_api_key", lambda: "fake-key")
    monkeypatch.setattr(
        brave_search,
        "web_search",
        lambda q, count=5: (
            [{"url": "https://en.wikipedia.org/wiki/Dow_Lohnes", "title": "Dow Lohnes", "description": ""}]
            if "Dow Lohnes" in q
            else [
                {"url": "https://www.yelp.com/biz/wbk", "title": "Yelp", "description": ""},
                {"url": "https://www.wbklaw.com/about", "title": "WBK", "description": ""},
            ]
        ),
    )

    verify_lawfirms.cmd_search(argparse.Namespace(provider="brave", limit=0))
    search = json.loads((tmp_path / "search.json").read_text())
    assert search["Dow Lohnes PLLC"]["provider"] == "brave"
    assert search["Wilkinson Barker Knauer, LLP"]["results"][0]["url"] == "https://www.wbklaw.com/about"

    monkeypatch.setattr(
        brave_search,
        "fetch_wikipedia_text",
        lambda u: "# Dow Lohnes\n\nIn January 2014, Dow Lohnes merged with Cooley LLP.\n",
    )
    fc_cmds = []

    class _FakeProc:
        returncode = 0
        stdout = "1 pages"
        stderr = ""

    monkeypatch.setattr(verify_lawfirms.subprocess, "run", lambda cmd, **kw: (fc_cmds.append(cmd) or _FakeProc()))

    # 1. --wiki-only fetches Dow Lohnes from MediaWiki and skips Firecrawl for WBK
    verify_lawfirms.cmd_scrape(argparse.Namespace(limit=0, batch_size=50, wiki_only=True))
    assert fc_cmds == []
    pages = json.loads((tmp_path / "pages.json").read_text())
    assert set(pages.keys()) == {"Dow Lohnes PLLC"}

    # 2. Full scrape invokes Firecrawl with --proxy basic only for WBK (not Wikipedia, not Yelp)
    def _fake_fc(cmd, **kw):
        fc_cmds.append(cmd)
        u = "https://www.wbklaw.com/about"
        (tmp_path / "pages" / f"000-{verify_lawfirms._page_slug(u)}.md").write_text("# WBK\n")
        return _FakeProc()

    monkeypatch.setattr(verify_lawfirms.subprocess, "run", _fake_fc)
    verify_lawfirms.cmd_scrape(argparse.Namespace(limit=0, batch_size=50, wiki_only=False))
    assert len(fc_cmds) == 1
    assert "--proxy" in fc_cmds[0] and fc_cmds[0][fc_cmds[0].index("--proxy") + 1] == "basic"
    assert "https://www.wbklaw.com/about" in fc_cmds[0]
    assert "https://www.yelp.com/biz/wbk" not in fc_cmds[0]
    pages2 = json.loads((tmp_path / "pages.json").read_text())
    assert set(pages2.keys()) == {"Dow Lohnes PLLC", "Wilkinson Barker Knauer, LLP"}


# ---------------------------------------------------------------- Hermes skill CLIs

def _hermes_script(*parts: str) -> Path:
    root = Path(os.environ.get("ECFS_HERMES_ROOT", Path.home() / ".hermes")).expanduser()
    return root.joinpath(*parts)


def test_fc_batch_guards_and_overrides(tmp_path, monkeypatch, capsys):
    fc_mod = _load_script_module(_hermes_script("skills", "firecrawl", "scripts", "fc.py"), "fc_test_mod")

    # 1. PDF-only batch (including uppercase + query string) makes zero API calls
    api_calls = []
    monkeypatch.setattr(fc_mod, "call", lambda *a, **kw: api_calls.append((a, kw)))
    monkeypatch.setattr(
        "sys.argv",
        ["fc.py", "batch", "https://example.com/big.PDF?dl=1", "--out-dir", str(tmp_path)],
    )
    fc_mod.main()
    assert api_calls == []
    assert "skipped 1 .pdf URL(s)" in capsys.readouterr().err

    # 2. Mixed batch drops PDF and sends proxy="basic"
    captured = {}

    def _fake_call(method, path, body=None, **kw):
        captured["path"] = path
        captured["body"] = body
        return {"id": "job-1"}

    monkeypatch.setattr(fc_mod, "call", _fake_call)
    monkeypatch.setattr(fc_mod, "poll", lambda path, timeout=1800: {"status": "completed", "data": [], "creditsUsed": 1})
    monkeypatch.setattr(
        "sys.argv",
        ["fc.py", "batch", "https://example.com/a.pdf", "https://example.com/about", "--out-dir", str(tmp_path)],
    )
    fc_mod.main()
    assert captured["path"] == "/batch/scrape"
    assert captured["body"]["urls"] == ["https://example.com/about"]
    assert captured["body"]["proxy"] == "basic"

    # 3. Explicit --allow-pdfs and --proxy stealth override defaults
    monkeypatch.setattr(
        "sys.argv",
        ["fc.py", "batch", "https://example.com/a.pdf", "--allow-pdfs", "--proxy", "stealth", "--out-dir", str(tmp_path)],
    )
    fc_mod.main()
    assert captured["body"]["urls"] == ["https://example.com/a.pdf"]
    assert captured["body"]["proxy"] == "stealth"


def test_hermes_brave_cli_web_news_and_wiki(tmp_path, monkeypatch, capsys):
    b_mod = _load_script_module(_hermes_script("skills", "brave-search", "scripts", "brave.py"), "brave_cli_test_mod")

    monkeypatch.setattr(
        b_mod,
        "brave_get",
        lambda ep, params: (
            {"results": [{"url": "https://example.com/n1", "title": "<b>News</b>", "description": "desc", "age": "1d"}]}
            if "news" in ep
            else {"web": {"results": [{"url": "https://example.com/w1", "title": "Web", "description": "d"}]}}
        ),
    )

    out_json = tmp_path / "news.json"
    monkeypatch.setattr("sys.argv", ["brave.py", "news", "FCC spectrum", "--freshness", "pw", "--json-out", str(out_json)])
    assert b_mod.main() == 0
    saved = json.loads(out_json.read_text())
    assert saved["source"] == "brave_news"
    assert saved["results"][0]["title"] == "News"

    monkeypatch.setattr(b_mod, "fetch_wiki", lambda u: "# Dow Lohnes\n\nMerged with Cooley LLP.\n")
    out_md = tmp_path / "dow.md"
    monkeypatch.setattr("sys.argv", ["brave.py", "wiki", "https://en.wikipedia.org/wiki/Dow_Lohnes", "--out", str(out_md)])
    assert b_mod.main() == 0
    assert "Merged with Cooley LLP" in out_md.read_text()
