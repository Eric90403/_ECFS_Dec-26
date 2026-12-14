import json
from types import SimpleNamespace

from tools import eval_samples


def test_format_hits_preserves_provenance_and_scores():
    hits = [SimpleNamespace(
        score=0.75,
        payload={"text": "A  snippet\n with whitespace.", "filer": "Filer A",
                 "doc_id": "S1", "page": 4, "type": "COMMENT",
                 "date_received": "2026-01-01", "class": "prose",
                 "salvage": None})]
    report = eval_samples.format_hits(
        "query", hits, [{"index": 0, "relevance_score": 0.9}])
    row = report["results"][0]
    assert report["query"] == "query"
    assert row["rank"] == 1 and row["rerank_score"] == 0.9
    assert row["dense_score"] == 0.75 and row["page"] == 4
    assert row["snippet"] == "A snippet with whitespace."


def test_run_queries_uses_injected_client(monkeypatch):
    hits = [SimpleNamespace(score=0.5, payload={"text": "evidence"})]

    class FakeClient:
        def query_points(self, collection, query, limit, with_payload):
            assert collection == "fcc_test"
            assert limit == 7 and with_payload is True
            return SimpleNamespace(points=hits)

    monkeypatch.setattr(eval_samples, "embed", lambda texts: [[0.1, 0.2]])
    monkeypatch.setattr(eval_samples, "rerank",
                        lambda query, docs, top_n: [{"index": 0, "score": 0.8}])
    report = eval_samples.run_queries(
        FakeClient(), "fcc_test", ["q"], top_k=7, top_n=1)
    assert report[0]["results"][0]["rerank_score"] == 0.8
    assert json.loads(json.dumps(report)) == report


def test_probe_embed_loads_real_chunk_texts(tmp_path):
    from tools.probe_embed import load_probe_texts
    path = tmp_path / "chunks.jsonl"
    path.write_text('{"text":"one"}\n{"text":"two words"}\n{"text":"three words here"}\n')
    assert load_probe_texts(path, count=2, min_words=2) == [
        "two words", "three words here"]


def test_resolve_queries_reads_issues_json_and_spaces_evenly(tmp_path):
    issues_path = tmp_path / "issues.json"
    issues_path.write_text(json.dumps([
        {"issue_id": f"26-263:I{i:02d}", "name": f"5G Broadcast Issue {i}",
         "description": f"Description {i} for LPTV authorization."}
        for i in range(1, 13)
    ]))
    qs = eval_samples.resolve_queries(None, issues_path, max_queries=4)
    assert len(qs) == 4
    assert "5G Broadcast Issue 1" in qs[0]
    assert eval_samples.resolve_queries(["custom"], issues_path) == ["custom"]
    assert eval_samples.resolve_queries(None, tmp_path / "missing.json") == eval_samples.QUERIES
