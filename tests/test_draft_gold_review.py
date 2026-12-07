from tools.draft_gold_review import (chunks_for_prompt, valid_positions,
                                     apply_draft)


def test_chunks_for_prompt_preserves_ids_and_pages():
    chunks = chunks_for_prompt({"10": {"page": 2, "text": "b"},
                                "3": {"page": 1, "text": "a"}})
    assert [chunk["id"] for chunk in chunks] == [3, 10]
    assert chunks[0]["text"] == "a"


def test_valid_positions_filters_bad_quote():
    source = {"3": {"page": 1, "text": "Exact source words here."}}
    obj = {"positions": [
        {"issue_id": "I1", "stance": "support",
         "arguments": [{"arg_type": "other",
                        "claim_span": {"quote": "Exact source words here.",
                                       "page": 1, "chunk_id": 3},
                        "evidence_spans": []}]},
        {"issue_id": "I1", "stance": "support",
         "arguments": [{"arg_type": "other",
                        "claim_span": {"quote": "invented", "page": 1,
                                       "chunk_id": 3},
                        "evidence_spans": []}]},
    ]}
    valid, errors = valid_positions(obj, source, {"I1"})
    assert len(valid) == 1 and errors


def test_apply_draft_never_claims_owner_review():
    worksheet = {"review_status": "prefill_unreviewed", "gold_positions": []}
    reviewed = apply_draft(worksheet, [{"issue_id": "I1"}], ["added"], [])
    assert reviewed["review_status"] == "draft_agent_review"
    assert "owner approval pending" in reviewed["reviewer"]
    assert reviewed["gold_positions"] == [{"issue_id": "I1"}]