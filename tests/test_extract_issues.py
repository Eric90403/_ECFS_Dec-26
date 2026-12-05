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