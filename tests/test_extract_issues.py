import json
from tools import extract_issues
from tools.extract_issues import build_issues

SRC = "12. We seek comment on the Lower 900 MHz band plan. Should we reconfigure it?"


def test_build_issues_assigns_ids_and_validates_quotes():
    raw = {"issues": [{"name": "Lower 900 MHz band plan", "category": "spectrum",
                       "noi_para": 12, "description": "band plan",
                       "quote": "We seek comment on the Lower 900 MHz band plan."}]}
    issues, errors = build_issues(raw, SRC, "25-110")
    assert issues[0]["issue_id"] == "25-110:I01"
    assert issues[0]["source"] == "noi_question"
    assert errors == []


def test_build_issues_flags_bad_quote_and_category():
    raw = {"issues": [{"name": "X", "category": "nope", "noi_para": 1,
                       "quote": "not in source"}]}
    _, errors = build_issues(raw, SRC, "25-110")
    assert any("category" in error for error in errors)
    assert any("quote" in error for error in errors)


def test_build_issues_rejects_non_list():
    issues, errors = build_issues({"issues": {}}, SRC, "25-110")
    assert issues == [] and "list" in errors[0]


def test_build_issues_supports_petition_plus_public_notice_unnumbered():
    pn_text = "The Media Bureau seeks comment on whether LPTV stations may voluntarily use 5G Broadcast."
    pet_text = "XGN proposes that adopting LPTV stations offer a free-to-air linear stream and reserve public safety bandwidth."
    raw = {"issues": [
        {"name": "Voluntary LPTV 5G Broadcast authorization", "category": "broadcast",
         "noi_para": None, "anchor_ref": "DA-26-1000 p. 1", "source_role": "public_notice",
         "source_doc": "DA-26-1000", "description": "Allow LPTV stations to adopt 5G Broadcast.",
         "quote": "The Media Bureau seeks comment on whether LPTV stations may voluntarily use 5G Broadcast."},
        {"name": "Mandatory free-to-air stream and public safety reserve", "category": "public_safety",
         "noi_para": None, "anchor_ref": "Petition p. 2", "source_role": "petition",
         "source_doc": "sid:26110070329", "description": "Require free-to-air stream + public safety capacity.",
         "quote": "XGN proposes that adopting LPTV stations offer a free-to-air linear stream and reserve public safety bandwidth."},
    ]}
    issues, errors = build_issues(raw, pn_text + "\n" + pet_text, "26-263", mode="petition_public_notice")
    assert errors == []
    assert [i["issue_id"] for i in issues] == ["26-263:I01", "26-263:I02"]
    assert [i["source"] for i in issues] == ["pn_question", "petition_proposal"]
    assert issues[0]["source_doc"] == "DA-26-1000"
    assert issues[1]["anchor_ref"] == "Petition p. 2"


def test_main_reads_anchor_manifest_and_retries_parse_failure(tmp_path, monkeypatch):
    pn_txt = tmp_path / "01_pn.txt"
    pet_txt = tmp_path / "02_pet.txt"
    pn_txt.write_text("The Media Bureau seeks comment on 5G Broadcast rules.")
    pet_txt.write_text("XGN requests voluntary 3GPP Release 16 authorization for LPTV.")
    manifest = tmp_path / "anchor_manifest.json"
    manifest.write_text(json.dumps({
        "docket": "26-263",
        "mode": "petition_public_notice",
        "documents": [
            {"role": "public_notice", "label": "DA-26-1000", "doc_number": "DA-26-1000", "text_path": str(pn_txt)},
            {"role": "petition", "label": "Petition (XGN)", "doc_number": "sid:26110070329", "text_path": str(pet_txt)},
        ],
    }))

    monkeypatch.setattr(extract_issues.config, "ENRICH_ROOT", tmp_path / "enrichment")
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return {"content": "not valid json at all", "reasoning": ""}
        return {"content": json.dumps({"issues": [{
            "name": "3GPP Release 16 LPTV authorization",
            "category": "standards",
            "noi_para": None,
            "anchor_ref": "Petition p. 1",
            "source_role": "petition",
            "source_doc": "sid:26110070329",
            "description": "Authorize 3GPP Release 16 for LPTV.",
            "quote": "XGN requests voluntary 3GPP Release 16 authorization for LPTV.",
        }]}), "reasoning": ""}

    monkeypatch.setattr(extract_issues, "chat", fake_chat)
    rc = extract_issues.main(["26-263", "--anchor-manifest", str(manifest)])
    assert rc == 0
    assert len(calls) == 2
    saved = json.loads((tmp_path / "enrichment" / "26-263" / "issues.json").read_text())
    assert saved[0]["source"] == "petition_proposal"
    assert saved[0]["source_doc"] == "sid:26110070329"
    spans = [
        json.loads(l)
        for l in (tmp_path / "enrichment" / "26-263" / "issue_spans.jsonl").read_text().splitlines()
    ]
    assert spans[0]["anchor_ref"] == "Petition p. 1"
    assert spans[0]["source_doc"] == "sid:26110070329"
