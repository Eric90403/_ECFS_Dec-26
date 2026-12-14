"""Tests for lossless V2 alias merges, worksheet CLI, and docket-scoped ER (D80)."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from lib import er
from load import apply_aliases
from tools import (
    apply_review_decisions,
    synthesize_filers,
    synthesize_lawfirms,
    verify_filers,
    verify_lawfirms,
)


def test_move_member_edges_preserves_takes_position_and_joint_member(monkeypatch):
    executed_queries = []

    class FakeTx:
        def run(self, cypher, **params):
            executed_queries.append((cypher, params))
            m = MagicMock()
            m.single.return_value = {"n": 1}
            return m

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute_write(self, fn):
            return fn(FakeTx())

    fake_driver = MagicMock()
    fake_driver.session.return_value = FakeSession()
    monkeypatch.setattr(apply_aliases, "driver", lambda: fake_driver)

    apply_aliases.move_member_edges("HC2 BROADCAST HOLDINGS", "HC2 BROADCASTING HOLDINGS")
    joined = "\n".join(q for q, _ in executed_queries)
    assert "TAKES_POSITION" in joined
    assert "JOINT_MEMBER" in joined
    assert "SUCCEEDED_BY" in joined
    # DETACH DELETE must execute last, after all edge migrations
    assert "DETACH DELETE m" in executed_queries[-1][0]


def test_apply_review_decisions_accepts_synthesized_worksheet_format(tmp_path, monkeypatch):
    alias_csv = tmp_path / "aliases.csv"
    worksheet = tmp_path / "filer_merge_candidates.csv"
    worksheet.write_text(
        "tier,suggested_action,source_norm_key,source_name,source_edges,"
        "target_norm_key,target_name,target_edges,evidence_url,evidence_note,decision\n"
        "B1_shared_url_high,same_verify,HC2 BROADCAST HOLDINGS,HC2 Broadcast Holdings LLC,1,"
        "HC2 BROADCASTING HOLDINGS,HC2 Broadcasting Holdings LLC,2,https://hc2.example,overlap=0.67,same\n"
    )
    monkeypatch.setattr(er, "ALIAS_CSV", alias_csv)
    monkeypatch.setattr(apply_review_decisions, "ALIAS_CSV", alias_csv)
    monkeypatch.setattr(apply_review_decisions, "run", lambda *a, **kw: [])
    subproc_calls = []
    monkeypatch.setattr(
        apply_review_decisions,
        "_run_apply_aliases",
        lambda: subproc_calls.append(True),
    )

    rc = apply_review_decisions.main(["--worksheet", str(worksheet)])
    assert rc == 0
    assert subproc_calls == [True]
    content = alias_csv.read_text()
    assert "HC2 BROADCAST HOLDINGS,HC2 Broadcasting Holdings LLC" in content


def test_verify_filers_docket_scoping_never_clobbers_global_filers_json(tmp_path, monkeypatch):
    global_sentinel = {"filers": [{"norm_key": "GLOBAL_SENTINEL", "name": "Global Sentinel Inc.", "tier": 1, "filings": 99}]}
    (tmp_path / "filers.json").write_text(json.dumps(global_sentinel))

    queries = []
    monkeypatch.setattr(verify_filers, "OUT", tmp_path)
    monkeypatch.setattr(
        verify_filers,
        "run",
        lambda q, **kw: queries.append((q, kw)) or [
            {"norm_key": "HC2 BROADCASTING HOLDINGS", "name": "HC2 Broadcasting Holdings LLC", "filings": 2, "rep_filings": 1}
        ],
    )
    monkeypatch.setattr(
        verify_filers.brave_search,
        "get_api_key",
        lambda: "fake-key",
    )
    monkeypatch.setattr(
        verify_filers.brave_search,
        "web_search",
        lambda q, count=5: [{"url": "https://hc2.com", "title": "HC2", "description": "Broadcast"}],
    )

    p = verify_filers.build_parser()
    verify_filers.cmd_harvest(p.parse_args(["harvest", "--docket", "26-263"]))
    assert json.loads((tmp_path / "filers.json").read_text()) == global_sentinel
    assert (tmp_path / "filers_26-263.json").exists()
    assert queries and queries[0][1].get("docket") == "26-263"

    verify_filers.cmd_search(p.parse_args(["search", "--docket", "26-263", "--tier", "1", "--provider", "brave", "--workers", "1"]))
    searched = [json.loads(l) for l in (tmp_path / "search.jsonl").read_text().splitlines() if l.strip()]
    assert [r["norm_key"] for r in searched] == ["HC2 BROADCASTING HOLDINGS"]


def test_verify_lawfirms_docket_reads_all_daily_jsonls_without_clobbering_global(tmp_path, monkeypatch):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    global_sentinel = {"firms": [{"name": "Global Firm LLP", "filings": 50}], "junk": []}
    (out_dir / "lawfirms.json").write_text(json.dumps(global_sentinel))

    raw_dir = tmp_path / "raw" / "26-263"
    raw_dir.mkdir(parents=True)
    (raw_dir / "2026-10-01.jsonl").write_text(json.dumps({
        "id_submission": "S1",
        "filers": [{"name": "NAB"}],
        "lawfirms": [{"name": "Wiley Rein LLP"}],
    }) + "\n")
    (raw_dir / "2026-11-01.jsonl").write_text(json.dumps({
        "id_submission": "S2",
        "filers": [{"name": "Sinclair"}],
        "lawfirms": [{"name": "Pillsbury Winthrop Shaw Pittman LLP"}],
    }) + "\n")

    monkeypatch.setattr(verify_lawfirms, "OUT", out_dir)
    monkeypatch.setattr(verify_lawfirms, "RAW", tmp_path / "raw")
    monkeypatch.setattr(verify_lawfirms.brave_search, "get_api_key", lambda: "fake-key")
    monkeypatch.setattr(
        verify_lawfirms.brave_search,
        "web_search",
        lambda q, count=5: [{"url": "https://wiley.law", "title": "Wiley", "description": "Law"}],
    )

    p = verify_lawfirms.build_parser()
    verify_lawfirms.cmd_harvest(p.parse_args(["harvest", "--docket", "26-263"]))
    assert json.loads((out_dir / "lawfirms.json").read_text()) == global_sentinel
    harvested = json.loads((out_dir / "lawfirms_26-263.json").read_text())
    names = {f["name"] for f in harvested["firms"]}
    assert names == {"Wiley Rein LLP", "Pillsbury Winthrop Shaw Pittman LLP"}

    verify_lawfirms.cmd_search(p.parse_args(["search", "--docket", "26-263", "--provider", "brave"]))
    sjson = json.loads((out_dir / "search.json").read_text())
    assert set(sjson) == {"Wiley Rein LLP", "Pillsbury Winthrop Shaw Pittman LLP"}


def test_synthesize_filers_and_lawfirms_docket_scoping_and_search_fallback(tmp_path, monkeypatch):
    f_queries = []
    monkeypatch.setattr(synthesize_filers, "run", lambda q, **kw: f_queries.append((q, kw)) or [])
    synthesize_filers.load_live_filers(docket="26-263")
    assert f_queries and f_queries[0][1].get("docket") == "26-263"

    lf_queries = []
    monkeypatch.setattr(synthesize_lawfirms, "run", lambda q, **kw: lf_queries.append((q, kw)) or [])
    synthesize_lawfirms.load_live_lawfirms(docket="26-263")
    assert lf_queries and lf_queries[0][1].get("docket") == "26-263"

    # Search fallback when pages.json has no scraped page for new Brave-searched firms
    live = {
        "WILEY REIN": {"nk": "WILEY REIN", "name": "Wiley Rein LLP", "edges": 10},
        "WILEY": {"nk": "WILEY", "name": "Wiley", "edges": 2},
    }
    search = {
        "Wiley Rein LLP": {"results": [{"url": "https://www.wiley.law"}]},
        "Wiley": {"results": [{"url": "https://www.wiley.law/"}]},
    }
    rows = synthesize_lawfirms.synthesize(live, pages={}, pages_dir=tmp_path, search=search)
    assert any(r["tier"] == "B_shared_url" and r["source_norm_key"] == "WILEY" for r in rows)
