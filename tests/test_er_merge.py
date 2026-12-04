"""Unit tests for the ER alias/merge machinery (pure functions, no graph).

Covers the D51 fixes: alias-side selection (the silent no-op that stranded
CHIDLREN NOW), add_alias conflict handling (was a silent skip), alias_target
(loader durability), and plan_merges cycle safety / shell pruning / W2
cleanliness (old per-row MERGE oscillated cycles and spawned shells).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import er
from lib.er import (add_alias, alias_side, alias_target, normalize_alias_rows,
                    plan_merges)


# --- alias_side: which side of an owner 'same' decision gets the alias row ---

def test_alias_side_canonical_normalizes_to_b():
    # the CHIDLREN NOW case: canonical 'Children Now' normalizes to nk_b, so
    # nk_a (the typo) is the alias side — old code aliased nk_b and no-oped
    assert alias_side("CHIDLREN NOW", "CHILDREN NOW", "Children Now") == ["CHIDLREN NOW"]


def test_alias_side_canonical_normalizes_to_a():
    assert alias_side("ANTENNA MAN", "ANTENNA MAN LCC", "Antenna Man LLC") == ["ANTENNA MAN LCC"]


def test_alias_side_canonical_normalizes_to_neither():
    # canonical is a third spelling: both sides merge into it
    assert alias_side("A KEY", "B KEY", "Some Other Name") == ["A KEY", "B KEY"]


# --- alias_target: loader durability (future loads merge into canonical) ---

def test_alias_target_real_alias():
    assert alias_target("ANTENNA MAN LCC",
                        {"ANTENNA MAN LCC": "Antenna Man LLC"}) == "ANTENNA MAN"


def test_alias_target_self_referential_is_identity():
    assert alias_target("ENTERTAINMENT SOFTWARE ASSOCIATION",
                        {"ENTERTAINMENT SOFTWARE ASSOCIATION":
                         "Entertainment Software Association"}) == \
        "ENTERTAINMENT SOFTWARE ASSOCIATION"


def test_alias_target_no_alias_or_empty():
    assert alias_target("NO ALIAS", {}) == "NO ALIAS"
    assert alias_target("X", {"X": ""}) == "X"
    assert alias_target("X", {"X": "   "}) == "X"


# --- add_alias: added / kept / conflict (curated table wins, loudly) ---

def test_add_alias_lifecycle(tmp_path, monkeypatch):
    csv = tmp_path / "aliases.csv"
    monkeypatch.setattr(er, "ALIAS_CSV", csv)
    assert add_alias("TYPO KEY", "Typo Key Inc.") == "added"
    assert add_alias("TYPO KEY", "Typo Key Inc.") == "kept"
    assert add_alias("TYPO KEY", "Different Name") == "conflict"
    lines = csv.read_text().strip().splitlines()
    assert lines == ["norm_key,canonical", "TYPO KEY,Typo Key Inc."]


def test_add_alias_writes_header_on_fresh_file(tmp_path, monkeypatch):
    csv = tmp_path / "aliases.csv"
    monkeypatch.setattr(er, "ALIAS_CSV", csv)
    add_alias("A B", "A B Inc.")
    assert csv.read_text().splitlines()[0] == "norm_key,canonical"


# --- plan_merges: cycle safety, survivor choice, shell pruning ---

def test_plan_merges_simple():
    plan = plan_merges({"ANTENNA MAN LCC": "Antenna Man LLC"},
                       {"ANTENNA MAN": 6, "ANTENNA MAN LCC": 1})
    assert plan["merges"] == [{"survivor": "ANTENNA MAN",
                               "members": [{"nk": "ANTENNA MAN LCC", "edges": 1}]}]
    assert plan["shell_prunes"] == [] and plan["display_only"] == []


def test_plan_merges_cycle_collapses_to_one_survivor():
    # A->B, B->C, C->A: the old per-row design oscillated (delete/recreate);
    # union-find collapses it, survivor = most evidence, ties lexicographic
    plan = plan_merges({"A": "B Corp", "B": "C Corp", "C": "A Corp"},
                       {"A": 1, "B": 5, "C": 1})
    assert len(plan["merges"]) == 1
    m = plan["merges"][0]
    assert m["survivor"] == "B"  # most evidence wins over lexicographic
    assert {x["nk"] for x in m["members"]} == {"A", "C"}


def test_plan_merges_tie_breaks_lexicographic():
    plan = plan_merges({"A": "B Corp", "B": "C Corp", "C": "A Corp"},
                       {"A": 1, "B": 1, "C": 1})
    assert plan["merges"][0]["survivor"] == "A"


def test_plan_merges_self_ref_is_display_only():
    plan = plan_merges({"ENTERTAINMENT SOFTWARE ASSOCIATION":
                        "Entertainment Software Association"},
                       {"ENTERTAINMENT SOFTWARE ASSOCIATION": 4})
    assert plan["merges"] == []
    assert plan["display_only"] == ["ENTERTAINMENT SOFTWARE ASSOCIATION"]
    assert plan["shell_prunes"] == []  # has evidence: not a shell


def test_plan_merges_zero_evidence_prunes_shells():
    plan = plan_merges({"SHELL A": "Real Name"}, {"SHELL A": 0, "REAL NAME": 0})
    assert plan["merges"] == []
    assert plan["shell_prunes"] == ["REAL NAME", "SHELL A"]


def test_plan_merges_display_only_zero_evidence_is_shell():
    # ESA zombie: self-referential row on an evidence-less node -> prune,
    # never merge-spawn (W2)
    plan = plan_merges({"ENTERTAINMENT SOFTWARE ASSOCIATION":
                        "Entertainment Software Association"},
                       {"ENTERTAINMENT SOFTWARE ASSOCIATION": 0})
    assert plan["shell_prunes"] == ["ENTERTAINMENT SOFTWARE ASSOCIATION"]


def test_plan_merges_absent_canonical_never_spawns_node():
    # alias target has no node: survivor must be an existing member, and a
    # lone existing member is a no-op — the plan never creates Filers
    plan = plan_merges({"TYPO KEY": "Correct Name"}, {"TYPO KEY": 3})
    assert plan["merges"] == []
    assert plan["noops"] == 1


def test_plan_merges_deterministic_order():
    aliases = {"Z Z": "A A Corp", "M M": "A A Corp", "B B": "A A Corp"}
    counts = {"Z Z": 2, "M M": 2, "B B": 2, "A A": 0}
    p1 = plan_merges(aliases, counts)
    p2 = plan_merges(aliases, counts)
    assert p1 == p2
    # all three alias sources exist with equal evidence -> lexicographic
    # survivor ('A A' has 0 edges but exists, so it joins as a member)
    assert p1["merges"][0]["survivor"] == "B B"


# --- resolution + table normalization (loader durability, D51) ---

def test_plan_merges_resolution_follows_component_not_one_hop():
    # 'CPB APTS AND PBS' row targets 'APTS PBS CPB' — a DEAD intermediate
    # (already merged away). Resolution must land on the component's living
    # survivor, not the dead one-hop target.
    aliases = {"CPB APTS AND PBS": "APTS/PBS/CPB",
               "APTS PBS CPB": "APTS, CPB, and PBS",
               "ANTENNA MAN LCC": "Antenna Man LLC"}
    counts = {"APTS CPB AND PBS": 36, "CPB APTS AND PBS": 2, "ANTENNA MAN": 6}
    plan = plan_merges(aliases, counts)
    assert plan["resolution"]["CPB APTS AND PBS"] == "APTS CPB AND PBS"
    assert plan["resolution"]["ANTENNA MAN LCC"] == "ANTENNA MAN"
    # 'APTS PBS CPB' has no node, but its row's target coincides with the
    # component survivor -> resolution equals the original target (row kept)
    assert plan["resolution"]["APTS PBS CPB"] == "APTS CPB AND PBS"


def test_normalize_alias_rows_repoints_and_keeps():
    aliases = {"TYPO X": "Dead Intermediate",  # dead target -> re-point
               "ENTERTAINMENT SOFTWARE ASSOCIATION":
                   "Entertainment Software Association"}
    resolution = {"TYPO X": "REAL NAME",
                  "ENTERTAINMENT SOFTWARE ASSOCIATION":
                      "ENTERTAINMENT SOFTWARE ASSOCIATION"}
    displays = {"REAL NAME": "Real Name, Inc."}
    changed = normalize_alias_rows(aliases, resolution, displays)
    assert changed["TYPO X"] == "Real Name, Inc."  # re-pointed to survivor
    # display-only row (target == own key) untouched
    assert changed["ENTERTAINMENT SOFTWARE ASSOCIATION"] == \
        "Entertainment Software Association"


def test_normalize_alias_rows_guarded_display():
    # survivor's display does not normalize back to the survivor key ->
    # fall back to the key string so the row still resolves correctly
    aliases = {"OTHER": "Dead Target"}
    resolution = {"OTHER": "SOMETHING"}
    displays = {"SOMETHING": "Typo'd Display"}  # normalizes to TYPOD DISPLAY
    changed = normalize_alias_rows(aliases, resolution, displays)
    assert changed["OTHER"] == "SOMETHING"


def test_normalize_alias_rows_preserves_row_order():
    # genuinely self-referential rows: canonical normalizes to the key itself
    aliases = {"ZED": "Zed Corp", "MID": "Mid Corp", "AIN": "Ain Corp"}
    resolution = {"ZED": "ZED", "MID": "MID", "AIN": "AIN"}  # display-only
    changed = normalize_alias_rows(aliases, resolution, {})
    assert list(changed) == ["ZED", "MID", "AIN"]
    assert changed == aliases  # nothing to change
