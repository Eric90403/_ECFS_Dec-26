"""Unit tests: pure functions, no graph, no network (pytest, offline)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.text_hash import normalize_text, text_hash
from lib.normalize import normalize_name
from lib.er import split_coalition, split_coalition_raw, is_junk
from fetch.fetch_filings_docket import to_utc, ts_plus_1ms

def test_normalize_text():
    assert normalize_text("Hello  World") == "hello world"
    assert normalize_text("café\u2019s") == "café's"   # curly quote folds, not strips (D6 spec)
    assert normalize_text("A\t\tB\nC") == "a b c"
    assert normalize_text("") == ""

def test_text_hash_deterministic():
    a = text_hash("THE SAME TEXT")
    b = text_hash("the same  text")
    c = text_hash("different")
    assert a == b and a != c

def test_normalize_name():
    assert normalize_name("AT&T Inc.") == "AT AND T"  # & -> AND is pinned (D24)
    assert normalize_name("National Assn. of Broadcasters") == "NATIONAL ASSOCIATION OF BROADCASTERS"
    assert normalize_name("Wiley Rein LLP") == "WILEY REIN"
    assert normalize_name("") == ""

def test_split_coalition():
    assert split_coalition("A AND B") == ["A", "B"]
    assert split_coalition("A AND B AND C") == ["A", "B", "C"]
    assert split_coalition("AT AND T") == ["AT", "T"]  # raw split; guard is downstream

def test_split_coalition_raw():
    frs = split_coalition_raw("Google Inc., Broadcom Corporation, and Microsoft Corporation")
    assert frs == ["Google Inc.", "Broadcom Corporation", "Microsoft Corporation"]
    assert split_coalition_raw("NTCA and RWA") == ["NTCA", "RWA"]

def test_is_junk():
    assert is_junk("ATTORNEY AT LAW")
    assert is_junk("4685 MUIR") is False  # addresses are filtered by the ER blocker, not is_junk
    assert is_junk("A C")
    assert is_junk("ALISON")
    assert is_junk("ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE TEN")
    assert not is_junk("NATIONAL ASSOCIATION OF BROADCASTERS")
    assert not is_junk("MICROSOFT")

def test_to_utc():
    assert to_utc("2016-05-23T04:00:00.000-04:00") == "2016-05-23T08:00:00.000Z"
    assert to_utc("2018-06-19T22:19:50.443Z") == "2018-06-19T22:19:50.443Z"
    assert to_utc("") == ""

def test_ts_plus_1ms():
    assert ts_plus_1ms("2018-06-19T22:19:50.443Z") == "2018-06-19T22:19:50.444Z"
