"""Regression tests for V2 Qdrant indexing (offline; no qdrant import)."""
import json
from types import SimpleNamespace

from tools import index_chunks_qdrant as indexer


def test_no_state_starts_at_zero_and_first_batch_is_nonempty():
    assert indexer.load_state(
        indexer.Path("/tmp/definitely-no-ecfs-index-state.json"),
        "fcc_25_110", 100) == -1
    start = indexer.resolve_start(fresh=False, last_i=-1)
    assert start == 0
    assert list(range(100))[start:start + indexer.BATCH]


def test_resume_starts_after_last_completed_position():
    assert indexer.resolve_start(False, 15) == 16
    assert indexer.resolve_start(False, 99) == 100
    assert indexer.resolve_start(True, 15) == 0


def test_prepare_chunks_applies_noise_filter_and_metadata():
    chunks = [{"id": 1, "doc_id": "S1", "text": "one"},
              {"id": 2, "doc_id": "S1", "text": "two words"}]
    meta = {"S1": {"n_footnotes": 3}}
    rows = indexer.prepare_chunks(chunks, meta)
    assert [row["id"] for row in rows] == [2]
    assert rows[0]["n_footnotes"] == 3


def test_reuse_vectors_scrolls_old_and_embeds_only_new(tmp_path, monkeypatch):
    class FakeClient:
        def collection_exists(self, collection):
            return True

        def scroll(self, collection, limit, offset, with_payload, with_vectors):
            if offset is not None:
                return [], None
            points = [SimpleNamespace(payload={"text": "old text"}, vector=[1.0, 0.0])]
            return points, None

    monkeypatch.setattr(indexer, "embed", lambda texts: [[0.0, 1.0] for _ in texts])
    cache = tmp_path / "reuse.json"
    vectors = indexer.build_reuse_vectors(
        FakeClient(), "fcc_test", ["old text", "new text"], cache, batch=16)
    assert vectors == {"old text": [1.0, 0.0], "new text": [0.0, 1.0]}
    assert json.loads(cache.read_text()) == {"old text": [1.0, 0.0]}
    assert json.loads((tmp_path / "reuse_new.json").read_text()) == {"new text": [0.0, 1.0]}